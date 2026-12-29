"""Weekly 9-category matchup model, waiver search and trade search.

Two projections are used and a move must help in both:
  A = Yahoo rest-of-season projection blended with season and last-30-day averages
  B = Basketball-Reference rates with shooting luck and small samples pulled toward prior seasons
"""
import math
import re
import unicodedata
from collections import Counter
from datetime import timedelta
from itertools import combinations

import numpy as np

STATS = ["fgm", "fga", "ftm", "fta", "tpm", "pts", "reb", "ast", "st", "blk", "to"]
CATS = ["FG%", "FT%", "3PM", "PTS", "REB", "AST", "STL", "BLK", "TO"]
COUNT = slice(4, 11)  # tpm..to inside STATS, the same order as CATS[2:]
MODELS = ("A", "B")
SLOTS, GAMES = 13, 3.4  # roster spots, NBA games per player per week
OUT = {"O", "OUT", "INJ", "NA", "SUSP"}


def key(name):
    s = unicodedata.normalize("NFD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(r" (jr|ii|iii|iv)$", "", re.sub(r"[*.']", "", s).strip())
    return {"n alexander-walker": "nickeil alexander-walker"}.get(s, s)  # Yahoo shortens this one


# ---------- projections ----------

def vec(window, div=1):
    return np.array([(window.get(s) or 0) / div for s in STATS], float)


def rates_a(p, max_gp):
    """(per-game stats, share of the remaining games the player should play)"""
    proj, year, l30, last = (p.get(k) or {} for k in ("proj", "year", "last30", "last_year"))
    parts, avail = [], 0.95
    if (proj.get("gp") or 0) > 5:
        parts.append((0.5, vec(proj, proj["gp"])))
        avail = min(1, proj["gp"] / max_gp)
    elif p["status"] in OUT and (last.get("gp") or 0) > 10:
        parts.append((0.5, vec(last)))
        avail = 0.3
    if (year.get("gp") or 0) >= 8 and year.get("fga"):
        parts.append((0.3, vec(year)))
        if (l30.get("gp") or 0) >= 5 and l30.get("fga"):
            parts.append((0.2, vec(l30)))
    if not parts:
        return None, 0
    return sum(w * v for w, v in parts) / sum(w for w, _ in parts), avail


def news_time(when, now):
    """Yahoo says "Today, 9:28 am" or "Tuesday, 10:44 pm". Turn that into a date, so it stays true tomorrow."""
    day, _, clock = when.partition(", ")
    weekdays = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
    if " ago" in when:
        unit = {"minute": 60, "hour": 3600, "second": 1}.get(when.split()[1].rstrip("s"))
        t = now - timedelta(seconds=int(when.split()[0]) * unit) if unit and when.split()[0].isdigit() else now
        return f"{t:%b} {t.day}, {t:%I:%M %p}".replace(", 0", ", ").lower().capitalize()
    back = 0 if day == "Today" else 1 if day == "Yesterday" else (now.weekday() - weekdays.index(day)) % 7 or 7 if day in weekdays else None
    if back is None:
        return when
    t = now - timedelta(days=back)
    return f"{t:%b} {t.day}, {clock}"


def total(row, stat):
    return (row or {}).get(stat, 0) * (row or {}).get("games", 0)


def expected_shooting(now, last, prev):
    """(3P%, 2P%, FT%) to expect from here: this season's shooting pulled toward the player's own history."""
    def blend(make, att, league, weight, prior_weight):
        prior = (total(last, make) + 0.6 * total(prev, make) + league * prior_weight) / (
            total(last, att) + 0.6 * total(prev, att) + prior_weight)
        return (total(now, make) + prior * weight) / (total(now, att) + weight)

    return (blend("fg3_per_g", "fg3a_per_g", 0.355, 250, 100), blend("fg2_per_g", "fg2a_per_g", 0.54, 200, 80),
            blend("ft_per_g", "fta_per_g", 0.775, 50, 30))


def rates_b(now, last, prev):
    """Per-game stats from three Basketball-Reference per-game rows (this season, last, the one before), any of them None."""
    base = next((r for r in (last, prev) if r and r.get("games", 0) >= 15), None)
    if not now and not base:
        return None
    mins, games = total(now, "mp_per_g"), (now or {}).get("games", 0)
    minutes = (mins + 8 * base["mp_per_g"]) / (games + 8) if base else now["mp_per_g"]

    def per_game(stat, weight=250):
        if not base:
            return now.get(stat, 0)
        return (total(now, stat) + base.get(stat, 0) / base["mp_per_g"] * weight) / (mins + weight) * minutes

    a3, a2, fta = per_game("fg3a_per_g"), per_game("fg2a_per_g"), per_game("fta_per_g")
    x3, x2, xft = expected_shooting(now, last, prev)
    tpm = a3 * x3
    fgm, ftm = tpm + a2 * x2, fta * xft
    return np.array([fgm, a3 + a2, ftm, fta, tpm, 2 * fgm + tpm + ftm, per_game("trb_per_g"), per_game("ast_per_g"),
                     per_game("stl_per_g", 600), per_game("blk_per_g", 600), per_game("tov_per_g")])


def zscores(rates):
    """Total 9-category z-score per row, measured against the best 130 players."""
    def impact(r, fg, ft):
        return np.column_stack([r[:, 0] - fg * r[:, 1], r[:, 2] - ft * r[:, 3], r[:, 4:10], -r[:, 10]])

    pool = rates
    for _ in range(6):
        fg, ft = pool[:, 0].sum() / pool[:, 1].sum(), pool[:, 2].sum() / pool[:, 3].sum()
        ref = impact(pool, fg, ft)
        z = ((impact(rates, fg, ft) - ref.mean(0)) / (ref.std(0) + 1e-9)).sum(1)
        pool = rates[np.argsort(-z)[:130]]
    return z


def window_ranks(players, window, min_gp):
    """{player id: rank} on one stats window, for players with enough games in it."""
    have = [p for p in players if ((p.get(window) or {}).get("gp") or 0) >= min_gp and p[window].get("fga")]
    if not have:
        return {}
    order = np.argsort(-zscores(np.array([vec(p[window]) for p in have])))
    return {have[i]["id"]: n + 1 for n, i in enumerate(order)}


def swing(r):
    """Game-to-game variance of threes through turnovers for one player."""
    c = r[COUNT]
    # shortcut: estimated per stat, measure them if close calls start to matter
    return np.array([1.1 * c[0], (1.5 + 0.28 * c[1]) ** 2, 1.3 * c[2], 1.25 * c[3], 1.05 * c[4], 1.2 * c[5], c[6]])


def five_or_more(table):
    """Chance to win at least 5 of 9 categories, per row of win chances."""
    won = np.zeros((len(table), 10))
    won[:, 0] = 1
    for c in table.T:
        won[:, 1:] = won[:, 1:] * (1 - c[:, None]) + won[:, :-1] * c[:, None]
        won[:, 0] *= 1 - c
    return won[:, 5:].sum(1)


# ---------- league ----------

class League:
    def __init__(self, data, cfg):
        if data.get("slots"):  # ESPN says what the lineup looks like; for Yahoo it comes from config.json
            cfg = {**cfg, "slots": data["slots"]}
        self.cfg, self.me = cfg, cfg["team_id"]
        self.draft, self.status = data["draft"], data["status"]
        self.trades = Counter(m["team"] for m in data["moves"] if m["type"] == "trade")
        table = lambda name: {key(n): r for n, r in data["bbref"].get(name, {}).items()}
        self.advanced = [table("advanced_0"), table("advanced_1")]
        self.totals = table("totals_0")
        self.bbref = [table(f"per_game_{i}") for i in range(3)]
        max_gp = max([(p.get("proj") or {}).get("gp") or 0 for p in data["players"]] + [1])
        self.players = []
        for p in data["players"]:
            a, p["avail"] = rates_a(p, max_gp)
            b = rates_b(*(t.get(key(p["name"])) for t in self.bbref))
            if a is None and p["owner_id"] and b is not None:  # rostered, but too new this season for Yahoo to project
                a, p["avail"] = b, 0.95
            if a is None or not a[1]:
                continue
            p["rates"] = {"A": a, "B": a if b is None else b}  # no Basketball-Reference match: reuse A
            self.players.append(p)
        for m in MODELS:
            z = zscores(np.array([p["rates"][m] for p in self.players]))
            for n, i in enumerate(np.argsort(-z)):
                self.players[i].setdefault("z", {})[m] = z[i]
                self.players[i].setdefault("rank", {})[m] = n + 1
        self.teams = {p["owner_id"]: p["owner"] for p in self.players if p["owner_id"]}
        self.rosters = {t: [p for p in self.players if p["owner_id"] == t] for t in self.teams}
        self.free = sorted((p for p in self.players if not p["owner_id"] and p["status"] not in OUT),
                           key=lambda p: -sum(p["z"].values()))
        self.replacement = {m: np.mean([p["rates"][m] for p in self.free[:15]], axis=0) for m in MODELS}
        self.week = {m: {t: self.team_week(r, m, t) for t, r in self.rosters.items()} for m in MODELS}
        self.base = {(m, t): self.evaluate(m, t) for m in MODELS for t in self.teams}
        self.price_players()

    def find(self, name):
        hits = [p for p in self.players if key(p["name"]) == key(name)] or \
               [p for p in self.players if key(name) in key(p["name"])]
        if len(hits) != 1:
            raise SystemExit(f"{name!r} matches {[p['name'] for p in hits] or 'nobody'}; use the full name.")
        return hits[0]

    def team_week(self, roster, m, team):
        """Expected weekly totals and variances, filling 13 spots best player first."""
        left, total, var = SLOTS, np.zeros(11), np.zeros(7)

        def add(r, games):
            nonlocal total, var
            total = total + r * games
            var = var + games * swing(r)

        for p in sorted(roster, key=lambda p: -p["z"][m]):
            spot = min(left, p["avail"])
            if spot <= 0:
                break
            add(p["rates"][m], spot * GAMES)
            left -= spot
        if left > 0:
            add(self.replacement[m], left * GAMES * 0.9)
        if team == self.me:
            for stat, k in self.cfg["calibration"].items():
                total[STATS.index(stat)] *= k
        return total, var

    def evaluate(self, m, team, changed=None):
        """Chance to win each category against the average opponent. changed = {team id: new roster}."""
        weeks = {**self.week[m], **{t: self.team_week(r, m, t) for t, r in (changed or {}).items()}}
        return self.win_table(weeks[team], [w for t, w in weeks.items() if t != team]).mean(0)

    @staticmethod
    def win_table(week, opponents):
        """Chance to win each category against each opponent: one row per opponent, one column per category.

        A week is (totals, variances) or, once it has started, (final totals, variances, the part still to be played)."""
        (T, V, R), (O, OV, OR) = (*week, week[0])[:3], (np.array(x) for x in zip(*((*w, w[0])[:3] for w in opponents)))
        z = np.empty((len(O), 9))
        for j, (mk, at) in enumerate(((0, 1), (2, 3))):
            a, b = T[mk] / T[at], O[:, mk] / O[:, at]
            s, t = R[at] / T[at], OR[:, at] / O[:, at]  # share of the shots still to come
            z[:, j] = (a - b) / np.sqrt(a * (1 - a) * s / T[at] + b * (1 - b) * t / O[:, at] + 0.00006 * (s ** 2 + t ** 2) + 1e-12)
        c, oc = T[COUNT], O[:, COUNT]
        z[:, 2:] = (c - oc) / np.sqrt(V + OV + 0.075 ** 2 * (R[COUNT] ** 2 + OR[:, COUNT] ** 2) + 1e-9)  # 7.5%: swings in games played
        z[:, 8] *= -1
        return np.array([[0.5 * (1 + math.erf(x / math.sqrt(2))) for x in row] for row in z])

    def delta(self, team, changed):
        """Change in one team's category win chances, shape (2 models, 9 categories)."""
        return np.array([self.evaluate(m, team, changed) - self.base[m, team] for m in MODELS])

    def value(self, p):
        """What a player adds over a replacement-level pickup, to your team and to an average team.

        cats     change in the chance to win each category (0.05 = 5 points)
        total    their sum: extra categories won per week
        win      change in the chance to win the whole matchup (5 or more of 9)
        breadth  how many categories the help is spread over: 1 = all in one, 9 = equal in all
        """
        roster = self.rosters[self.me]
        out = {}
        for who in ("mine", "average"):
            cats, win = np.zeros(9), 0.0
            for m in MODELS:
                if who == "mine":
                    out_of = p if p in roster else min(roster, key=lambda q: q["z"][m])
                    core = [q for q in roster if q is not out_of]
                    before, after = self.team_week(core, m, self.me), self.team_week(core + [p], m, self.me)
                    opponents = [w for t, w in self.week[m].items() if t != self.me]
                else:
                    opponents = list(self.week[m].values())
                    T, V = (np.mean([w[i] for w in opponents], axis=0) * (SLOTS - 1) / SLOTS for i in (0, 1))
                    before, after = ((T + self.replacement[m] * GAMES * 0.9, V),
                                     (T + (p["rates"][m] * p["avail"] + self.replacement[m] * (1 - p["avail"]) * 0.9) * GAMES, V))
                a, b = self.win_table(before, opponents), self.win_table(after, opponents)
                cats += (b - a).mean(0) / len(MODELS)
                win += (five_or_more(b) - five_or_more(a)).mean() / len(MODELS)
            out[who] = {"cats": cats, "total": cats.sum(), "win": win}
        good = np.clip(out["mine"]["cats"], 0, None)
        out["breadth"] = good.sum() ** 2 / (good ** 2).sum() if good.any() else 0.0
        return out

    def game_value(self, line):
        """What one real game (11 numbers in STATS order) did for your week over a waiver pickup's game: change in each category's win chance."""
        out = np.zeros(9)
        for m in MODELS:
            (T, V), opponents = self.week[m][self.me], [w for t, w in self.week[m].items() if t != self.me]
            after = (T - self.replacement[m] + np.asarray(line, float), V)
            out += (self.win_table(after, opponents) - self.win_table((T, V), opponents)).mean(0) / len(MODELS)
        return out

    def price_players(self):
        """What other managers think a player is worth, and who they would never sell."""
        year, l30 = window_ranks(self.players, "year", 8), window_ranks(self.players, "last30", 4)
        for p in self.players:
            p["year_rank"], p["l30_rank"] = year.get(p["id"]), l30.get(p["id"])
            pre = min(p["preseason"] or 200, 200)
            now = min(year.get(p["id"], pre), 200)
            p["seen"] = 0.45 * pre + 0.3 * min(l30.get(p["id"], now), 200) + 0.25 * now
            pick = self.draft.get(p["name"])
            if pick and pick["pick"] < pre and (p["status"] in OUT or p["id"] not in year):
                p["seen"] = min(p["seen"], 0.7 * pick["pick"] + 0.3 * pre)  # owners price hurt stars at draft cost
            p["value"] = 100 * math.exp(-p["seen"] / 55)
            p["why"] = []
            if pre <= 120 and now - pre >= 25:
                p["why"].append(f"slumping (ranked {pre:.0f} preseason, playing like {now})")
            if not (pick and pick["team"] == p["owner"]):
                p["why"].append("not drafted by this manager")
            if p["status"] in OUT:
                p["why"].append("injured")
        mine = {key(n) for n in self.cfg["untouchable"]}
        for t, roster in self.rosters.items():
            for i, p in enumerate(sorted(roster, key=lambda p: p["seen"])):
                points = ((p.get("year") or {}).get("pts") or 0) if p["id"] in year else 0  # only with enough games
                pick = self.draft.get(p["name"])
                paid = pick["pick"] if pick and p["status"] in OUT else 999  # what an injured player cost: they have waited this long already
                p["option"] = i + 1  # 1 = the team's best player in other managers' eyes
                p["locked"] = key(p["name"]) in mine if t == self.me else (i < 3 or p["seen"] <= 42 or points >= 22 or paid <= 60)
                if i >= 8:
                    p["why"].append("deep on their bench")
                if t == self.me:
                    p["tier"] = "keep" if p["locked"] else "chip"
                elif i == 0 or p["seen"] <= 25 or points >= 24 or paid <= 12:
                    p["tier"] = "untouchable"
                else:
                    p["tier"] = "strong offer" if p["locked"] or (p["seen"] <= 60 and not p["why"]) else "attainable"
        for p in self.free:
            p["tier"] = "free"

    # ---------- searches ----------

    def waivers(self, limit=8):
        mine, out = self.rosters[self.me], []
        for drop in (p for p in mine if not p["locked"]):
            for add in self.free[:40]:
                d = self.delta(self.me, {self.me: [p for p in mine if p is not drop] + [add]})
                if d.sum(1).min() > 0:
                    out.append({"give": [drop], "get": [add], "gain": d.sum(1).mean(), "cats": d.mean(0)})
        return sorted(out, key=lambda r: -r["gain"])[:limit]

    def deal(self, give, get, team):
        """Both sides of a trade. If you send more than you receive, the best free agent fills the spot."""
        fill = self.free[:max(0, len(give) - len(get))]
        changed = {self.me: [p for p in self.rosters[self.me] if p not in give] + get + fill,
                   team: [p for p in self.rosters[team] if p not in get] + give}
        me = self.delta(self.me, changed)
        return {"give": give, "get": get, "team": team, "fill": fill, "changed": changed, "by_model": me.sum(1),
                "gain": me.sum(1).mean(), "cats": me.mean(0)}

    def package(self, p):
        """The offer for one rival player that helps you most, from your tradeable players. None if nothing fair helps.

        An attainable player needs a fair offer; a better one needs clear value and one good piece, not two spare parts."""
        need, best_piece = (1.0, 0.75) if p["tier"] == "attainable" else (1.15, 0.85)
        chips, best = [q for q in self.rosters[self.me] if not q["locked"]], None
        for n in (1, 2):
            for give in map(list, combinations(chips, n)):
                fair = self.fairness(give, [p])
                if not need <= fair <= 2.2 or max(q["value"] for q in give) < best_piece * p["value"]:
                    continue
                r = self.deal(give, [p], p["owner_id"])
                if r["gain"] > (best["gain"] if best else 0.02) and self.keeps_protected(r["cats"]):
                    r["them"], r["fairness"] = self.delta(p["owner_id"], r["changed"]).sum(1).mean(), fair
                    if r["them"] >= -0.12:
                        best = r
        return best

    def check(self, give, get):
        """Score one trade, or one add/drop when everyone in get is a free agent. Raises ValueError if it isn't possible."""
        if not give or not get or any(p["owner_id"] != self.me for p in give):
            raise ValueError("Pick at least one of your own players to give and one player to get.")
        owners = {p["owner_id"] for p in get}
        if len(owners) != 1 or self.me in owners:
            raise ValueError("Everyone you get must be on one other team, or all free agents.")
        team = owners.pop()
        warnings = [f"{p['name']} is on your untouchable list" for p in give if p["locked"]]
        if team is None:
            if len(get) > len(give):
                raise ValueError("Drop at least as many players as you add.")
            d = self.delta(self.me, {self.me: [p for p in self.rosters[self.me] if p not in give] + get})
            return {"team": None, "fill": [], "by_model": d.sum(1), "gain": d.sum(1).mean(), "cats": d.mean(0), "warnings": warnings}
        r = self.deal(give, get, team)
        theirs = self.delta(team, r.pop("changed"))
        if self.teams[team] in self.cfg["no_trade_teams"]:
            warnings.append(f"{self.teams[team]} is on your no-trade list")
        warnings += [f"{p['name']} is one of their stars, so expect a no" for p in get if p["locked"]]
        return {**r, "them": theirs.sum(1).mean(), "them_cats": theirs.mean(0), "fairness": self.fairness(give, get), "warnings": warnings}

    @staticmethod
    def fairness(give, get):
        return sum(p["value"] for p in give) / sum(p["value"] for p in get)

    def keeps_protected(self, cats):
        """Does a move leave the categories you won't give up at least where they were?"""
        return all(cats[CATS.index(c)] >= 0 for c in self.cfg["protect"])

    def trade_search(self, limit=10, protect=True):
        chips = [p for p in self.rosters[self.me] if not p["locked"]]
        out = []
        for team, name in self.teams.items():
            if team == self.me or name in self.cfg["no_trade_teams"]:
                continue
            theirs = [p for p in self.rosters[team] if not p["locked"]]
            for n, k in ((1, 1), (2, 1), (2, 2)):
                for give in map(list, combinations(chips, n)):
                    for get in map(list, combinations(theirs, k)):
                        fair = self.fairness(give, get)
                        best = max(p["value"] for p in give) / max(p["value"] for p in get)
                        if not 0.95 <= fair <= 2 or best < (0.8 if n > k else 0.7):
                            continue
                        if fair < 1.15 and not all(p["why"] for p in get):
                            continue
                        r = self.deal(give, get, team)
                        if r["by_model"].min() < 0.02 or (protect and not self.keeps_protected(r["cats"])):
                            continue
                        r["them"] = self.delta(team, r["changed"]).sum(1).mean()
                        if r["them"] < -0.08:
                            continue
                        score = (-0.6 + 4 * (min(fair, 1.5) - 1) + 5 * r["them"] + 0.12 * self.trades[team]
                                 + 0.35 * sum(len(p["why"]) for p in get) / k + best - 1)
                        r["fairness"] = fair
                        r["accept"] = 1 / (1 + math.exp(-score))  # a guess used for ranking, not a measured probability
                        out.append(r)
        return sorted(out, key=lambda r: -r["gain"] * r["accept"])[:limit]

"""This week's real matchup: totals so far, games left per player, and the adds that win the most categories this week."""
import re
from datetime import date, datetime, timedelta
from functools import lru_cache

import numpy as np

from model import MODELS, OUT, STATS, five_or_more, key, swing

FITS = {"G": {"PG", "SG"}, "F": {"SF", "PF"}, "SG/SF": {"SG", "SF"}, "G/F": {"PG", "SG", "SF", "PF"}, "PF/C": {"PF", "C"}, "F/C": {"SF", "PF", "C"}, "Util": {"PG", "SG", "SF", "PF", "C"}}
GAME = timedelta(hours=2.5)
MIN_GAIN = 0.05  # categories; smaller gains aren't worth an add
WEEKS_AFTER = 3  # an add is judged on this week plus this many more, so a one-week rental can't cost you a better player


def lineup(players, slots):
    """The players who start, given best first: each one gets a slot if the better ones can shift to make room."""
    taken = {}

    def place(p, tried):
        for i, s in enumerate(slots):
            if i not in tried and set(p["pos"].split(",")) & FITS.get(s, {s}):
                tried.add(i)
                if i not in taken or place(taken[i], tried):
                    taken[i] = p
                    return True
        return False

    for p in players:
        place(p, set())
    return list(taken.values())


class Week:
    def __init__(self, lg, data):
        m = self.m = data["matchup"]
        self.lg, self.slots = lg, lg.cfg["slots"]
        self.opp = next(int(t) for t in m["sides"] if int(t) != lg.me)
        self.now = datetime.fromisoformat(m["read"])
        self.left = {}  # (NBA team, day) -> share of that game still to play
        for g in m["games"]:
            tip = datetime.fromisoformat(g["tip"].replace("Z", "+00:00"))
            # shortcut: a game being played counts by the clock, use live box scores if that gets too rough
            share = min(1.0, max(0.0, (tip + GAME - self.now) / GAME))
            if share:
                for t in g["teams"]:
                    self.left[t, g["day"]] = share
        self.days = sorted({d for _, d in self.left})
        self.back = {key(n): d for n, d in m["returns"].items()}
        self.players = {p["id"]: p for p in lg.players}
        self.day_total = lru_cache(maxsize=None)(self._day_total)
        self.base = {t: {d: frozenset(p["id"] for p in lg.rosters[t]) for d in self.days} for t in (lg.me, self.opp)}
        self.them = [self.week(mod, self.opp, self.base[self.opp]) for mod in MODELS]

    def plays(self, p, day):
        """Chance the player plays on a day his team has a game. The percentages are estimates."""
        back = self.back.get(key(p["name"]), "9999" if p["status"] in OUT else "")
        if p["status"] in OUT:
            return 0.5 if day >= back else 0.0
        if p["status"]:
            return 0.9 if day > back else 0.6
        return 0.95

    def starters(self, mod, ids, day):
        able = [p for p in (self.players[i] for i in ids) if (p["nba"], day) in self.left and self.plays(p, day)]
        return lineup(sorted(able, key=lambda p: (-p["z"][mod] * self.plays(p, day), p["id"])), self.slots)

    def _day_total(self, mod, ids, day):
        total, var = np.zeros(11), np.zeros(7)
        for p in self.starters(mod, ids, day):
            r, share = p["rates"][mod], self.left[p["nba"], day]
            chance = self.plays(p, day)
            total += r * chance * share
            var += chance * share * swing(r) + chance * (1 - chance) * (share * r[4:]) ** 2
        return total, var

    def week(self, mod, team, rosters):
        """(expected final totals, variance, the part still to be played) for win_table."""
        parts = [self.day_total(mod, rosters[d], d) for d in self.days]
        rest, var = np.sum([p[0] for p in parts], axis=0) + np.zeros(11), np.sum([p[1] for p in parts], axis=0) + np.zeros(7)
        if team == self.lg.me:
            for stat, k in self.lg.cfg["calibration"].items():
                rest[STATS.index(stat)] *= k
        return np.array(self.m["sides"][str(team)]["totals"], float) + rest, var, rest

    def chances(self, rosters):
        """Your chance to win each category this week, shape (2 models, 9 categories)."""
        return np.array([self.lg.win_table(self.week(mod, self.lg.me, rosters), [them])[0] for mod, them in zip(MODELS, self.them)])

    def games(self, rosters, team):
        """(games the healthy players have left, the ones that fit in the lineup)"""
        every = sum(self.plays(self.players[i], d) > 0 and (self.players[i]["nba"], d) in self.left for d in self.days for i in rosters[d])
        return every, sum(len(self.starters("A", rosters[d], d)) for d in self.days)

    def plan(self, adds):
        """Up to `adds` pickups and the day each should be in your lineup, picked one at a time for the most categories."""
        lg, rosters = self.lg, dict(self.base[self.lg.me])
        held = {p["id"]: 0 for p in lg.rosters[lg.me] if not p["locked"]}  # droppable player -> first day index he may be dropped
        team, out = list(lg.rosters[lg.me]), []
        before = self.chances(rosters)
        pool = {p["id"]: p for m in MODELS for p in sorted(
            lg.free, key=lambda p: -p["z"][m] - 1.5 * sum((p["nba"], d) in self.left for d in self.days))[:30]}
        while len(out) < adds:
            best, now = None, lg.delta(lg.me, {lg.me: team}).sum(1).mean()
            for q, first in held.items():
                for a, p in pool.items():
                    if a in held or any(a in r for r in rosters.values()):
                        continue
                    swapped = [x for x in team if x["id"] != q] + [p]
                    season = lg.delta(lg.me, {lg.me: swapped}).sum(1).mean() - now
                    for i in range(first, len(self.days)):
                        day = self.days[i]
                        # A pickup only helps from a day he plays, and a player whose game has started is locked.
                        if self.left.get((p["nba"], day)) != 1 or self.left.get((self.players[q]["nba"], day), 1) != 1:
                            continue
                        new = {d: (r - {q}) | {a} if d >= day else r for d, r in rosters.items()}
                        after = self.chances(new)
                        gain = (after - before).sum(1)
                        score = gain.mean() + WEEKS_AFTER * season
                        if gain.min() > 0 and score > (best["score"] if best else MIN_GAIN):
                            best = {"drop": q, "add": a, "day": day, "i": i, "gain": gain.mean(), "season": season, "score": score,
                                    "cats": (after - before).mean(0), "rosters": new, "after": after, "team": swapped}
            if not best:
                break
            rosters, before, team = best.pop("rosters"), best.pop("after"), best.pop("team")
            best["games"] = sum((self.players[best["add"]]["nba"], d) in self.left for d in self.days if d >= best["day"])
            del held[best["drop"]]
            i = best.pop("i") + 1
            if i < len(self.days):
                held[best["add"]] = i
            out.append(best)
        return sorted(out, key=lambda r: r["day"]), before

    def swap_now(self, give, get):
        """Categories gained this week by an add/drop made now."""
        out, new = {p["id"] for p in give}, {p["id"] for p in get}
        return (self.chances({d: (r - out) | new for d, r in self.base[self.lg.me].items()}) - self.chances(self.base[self.lg.me])).sum(1).mean()

    def report(self):
        """Everything the page and the daily report show about this matchup."""
        lg, base, adds = self.lg, self.base, adds_left(self.lg.status)
        now, (plan, after) = self.chances(base[lg.me]), self.plan(adds)
        side = lambda t: {"totals": self.m["sides"][str(t)]["totals"], "score": self.m["sides"][str(t)]["score"], "games": self.games(base[t], t),
                          "final": np.mean([self.week(m, t, base[t])[0] for m in MODELS], axis=0)}
        grid = []
        starts = {d: {p["id"] for p in self.starters("A", base[lg.me][d], d)} for d in self.days}
        for p in sorted(lg.rosters[lg.me], key=lambda p: -sum(p["z"].values())):
            grid.append((p["id"], ["" if (p["nba"], d) not in self.left else "out" if not self.plays(p, d) else "start" if p["id"] in starts[d] else "bench" for d in self.days]))
        return {"week": self.m["week"], "start": self.m["start"], "end": self.m["end"], "read": self.m["read"], "opp": self.opp, "adds": adds, "days": self.days,
                "me": side(lg.me), "them": side(self.opp), "cats": now.mean(0), "win": five_or_more(now).mean(),
                "plan": plan, "cats_after": after.mean(0), "win_after": five_or_more(after).mean(), "grid": grid}


def adds_left(status):
    used = next((re.search(r"used (\d+) of your (\d+) player adds", s) for s in status if "player adds" in s), None)
    return int(used[2]) - int(used[1]) if used else 0


def this_week(lg, data):
    """Week for the current matchup, or None when there isn't one to work with."""
    m = data.get("matchup")
    return Week(lg, data) if m and date.fromisoformat(m["end"]) >= datetime.fromisoformat(data["synced"]).date() else None

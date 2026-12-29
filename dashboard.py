"""Builds the data behind the web page, and serves it. Nothing here talks to Yahoo or ESPN.
The only thing the page can change is your list of untouchable players."""
import json
import math
import os
import threading
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import numpy as np

import browser
import scorecard
from model import CATS, MODELS, OUT, STATS, League, expected_shooting, key
from scout import day, scout
from week import this_week

PAGE = browser.ROOT / "index.html"
DASH = browser.ROOT / "data" / "dashboard.json"
SETTINGS = browser.ROOT / "data" / "settings.json"  # what you picked on the page; wins over config.json
WORDS = dict(zip(CATS, ("field goal %", "free throw %", "threes", "points", "rebounds", "assists", "steals", "blocks", "turnovers")))


def config():
    cfg = json.loads((browser.ROOT / "config.json").read_text("utf-8"))
    return {**cfg, **json.loads(SETTINGS.read_text("utf-8"))} if SETTINGS.exists() else cfg


def write(path, data):
    """Replace the file in one step, so a page loading at the same moment never sees half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)  # a fresh clone has no reports/ yet
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
    tmp.replace(path)


def page(cfg):
    """index.html is written for Yahoo; reword it for an ESPN league."""
    html = PAGE.read_text("utf-8")
    if cfg.get("platform") == "espn":
        for old, new in (
                ("sports.yahoo.com/nba/players/${encodeURIComponent(id)}/news/", "www.espn.com/nba/player/_/id/${encodeURIComponent(id)}"),
                (" The one thing it may press is Yahoo's own Start Active Players button, and only when asked.", ""),
                ("through a signed-in browser (Yahoo no longer gives new apps its API)", "through its unofficial API"),
                (" and player news. Only", ". Only"),
                ("so news is only Yahoo's player notes", "and ESPN leagues get no player news here"),
                ("The models know nothing beyond Yahoo's notes", "The models read no news"),
                ("Yahoo", "ESPN")):
            html = html.replace(old, new)
    return html.encode()


def rnd(xs, n=4):
    return [round(float(x), n) for x in xs]


def shape(v):
    """Does the help come from one category or many?"""
    if v["mine"]["total"] < 0.03:
        return "Replacement level"
    return "Specialist" if v["breadth"] < 2.7 else "Helps a few" if v["breadth"] < 4.3 else "All-rounder"


ADVANCED = (("usage", "usg_pct"), ("ts", "ts_pct"), ("threes", "fg3a_per_fga_pct"), ("fts", "fta_per_fga_pct"), ("ast", "ast_pct"), ("tov", "tov_pct"), ("trb", "trb_pct"),
            ("stl", "stl_pct"), ("blk", "blk_pct"), ("per", "per"), ("bpm", "bpm"), ("obpm", "obpm"), ("dbpm", "dbpm"), ("vorp", "vorp"), ("ws48", "ws_per_48"))


def advanced(lg, p):
    """Role, efficiency and impact, [this year, last year], from Basketball-Reference."""
    k = key(p["name"])
    return [{"gp": b.get("games"), "min": b.get("mp_per_g"), "efg": b.get("efg_pct"), **{n: a.get(s) for n, s in ADVANCED}}
            for a, b in ((lg.advanced[i].get(k, {}), lg.bbref[i].get(k, {})) for i in (0, 1))]


def luck(lg, p):
    """Shooting now against what the player's own history says to expect, and the points a game that gap is worth."""
    now, last, prev = (t.get(key(p["name"])) for t in lg.bbref)
    if not now or not now.get("games"):
        return None
    x3, x2, xft = expected_shooting(now, last, prev)
    gap = lambda made, att, want: now.get(made, 0) - now.get(att, 0) * want
    points = 3 * gap("fg3_per_g", "fg3a_per_g", x3) + 2 * gap("fg2_per_g", "fg2a_per_g", x2) + gap("ft_per_g", "fta_per_g", xft)
    return {"points": round(points, 2), "three": now.get("fg3_pct"), "x3": round(x3, 3), "two": now.get("fg2_pct"), "x2": round(x2, 3), "ft": now.get("ft_pct"), "xft": round(xft, 3)}


def facts(lg, p, v):
    """Plain-language notes worked out from the numbers, most useful first."""
    out, mine = [], v["mine"]["cats"]
    order = mine.argsort()[::-1]
    helps = [WORDS[CATS[i]] for i in order[:3] if mine[i] >= 0.03]
    hurts = [WORDS[CATS[i]] for i in order[::-1][:2] if mine[i] <= -0.05]
    if helps:
        out.append(f"Adds {v['mine']['total']:+.2f} categories a week to your team, mostly through {', '.join(helps)}."
                   + (f" Costs you {' and '.join(hurts)}." if hurts else ""))
    else:
        out.append("No real help in any category over a waiver pickup.")
    fit = v["mine"]["total"] - v["average"]["total"]
    if abs(fit) >= 0.05:
        out.append("Fits your team better than most: worth more to you than to an average team." if fit > 0
                   else "Worth less to you than to an average team, because you are already strong where they help.")
    if p["status"]:
        out.append("Injured." if p["status"] in OUT else "Listed as questionable.")

    now, last, prev = (t.get(key(p["name"])) for t in lg.bbref)
    if now and now.get("games", 0) >= 8:
        (x3, x2, xft), luck = expected_shooting(now, last, prev), []
        for label, pct, att, want, gap, volume in (("threes", "fg3_pct", "fg3a_per_g", x3, 0.025, 3), ("twos", "fg2_pct", "fg2a_per_g", x2, 0.03, 4),
                                                   ("free throws", "ft_pct", "fta_per_g", xft, 0.05, 2)):
            if now.get(att, 0) >= volume and abs(now.get(pct, want) - want) >= gap:
                luck.append((now[pct] - want, f"{100 * now[pct]:.0f}% on {label} (about {100 * want:.0f}% is likely)"))
        hot, cold = [t for d, t in luck if d > 0], [t for d, t in luck if d < 0]
        if hot:
            out.append("Shooting above their usual level: " + ", ".join(hot) + ". Expect a dip.")
        if cold:
            out.append("Shooting below their usual level: " + ", ".join(cold) + ". Should improve.")
        if last and last.get("games", 0) >= 15 and abs(now["mp_per_g"] - last["mp_per_g"]) >= 4:
            out.append(f"Minutes {'up' if now['mp_per_g'] > last['mp_per_g'] else 'down'}: {last['mp_per_g']:.0f} last year, {now['mp_per_g']:.0f} now.")
        a, b = (t.get(key(p["name"]), {}) for t in lg.advanced)
        if a.get("usg_pct") and b.get("usg_pct") and last and last.get("games", 0) >= 15 and abs(a["usg_pct"] - b["usg_pct"]) >= 3:
            out.append(f"{'Bigger' if a['usg_pct'] > b['usg_pct'] else 'Smaller'} role: uses {a['usg_pct']:.0f}% of possessions, {b['usg_pct']:.0f}% last year.")
    if p["year_rank"] and p["l30_rank"] and abs(p["year_rank"] - p["l30_rank"]) >= 25:
        out.append(f"{'Hot' if p['l30_rank'] < p['year_rank'] else 'Cold'}: ranked {p['l30_rank']} over the last 30 days, {p['year_rank']} for the season.")
    rank = sum(p["rank"].values()) / 2
    if p["owner_id"] and min(rank, p["seen"]) <= 130 and abs(p["seen"] - rank) >= 25:
        out.append(f"{'Cheap' if p['seen'] > rank else 'Pricey'}: plays like #{rank:.0f}, but other managers see about #{p['seen']:.0f}."
                   + (" Good one to sell." if p["seen"] < rank and p["owner_id"] == lg.me and not p["locked"] else ""))
    if p["owner_id"] and p["owner_id"] != lg.me:
        out.append("Their manager almost certainly won't sell." if p["tier"] == "untouchable" else
                   f"#{p['option']} on their team, so it would take a strong offer." if p["tier"] == "strong offer" else
                   "Why they might sell: " + ", ".join(p["why"]) + "." if p["why"] else "No obvious reason for them to sell.")
    return out


def percent(x, xs):
    """Where x sits on a bell curve fitted to xs, as 1 to 99: no game is perfect and none is the worst possible. None with too few games."""
    sd = float(np.std(xs))
    if len(xs) < 3 or sd < 1e-9:
        return None
    return round(min(99, max(1, 50 * (1 + math.erf((x - float(np.mean(xs))) / sd / math.sqrt(2))))))


def games(lg, logs):
    """Every game this season for the players in logs, scored against all of them and against the player's own average,
    with how often the player has a game at least this good (or this bad)."""
    have = {p["id"] for p in lg.players}
    logs = {pid: log for pid, log in logs.items() if pid in have and log}
    cats = {pid: [lg.game_value(g["line"]) for g in log] for pid, log in logs.items()}
    values = {pid: np.array([c.sum() for c in cs]) for pid, cs in cats.items()}
    every = np.concatenate(list(values.values())) if values else np.zeros(0)
    out = {}
    for pid, log in logs.items():
        v, mid = values[pid], np.median(values[pid])
        out[pid] = [{**g, "cats": rnd(c, 3), "value": round(float(x), 3), "score": percent(x, every), "usual": percent(x, v),
                     "good": bool(x >= mid), "often": int((v >= x).sum() if x >= mid else (v <= x).sum())}
                    for g, c, x in zip(log, cats[pid], v)]
    return out


def move(r):
    """A waiver move, trade or checked offer with players as ids, ready for JSON."""
    out = {"give": [p["id"] for p in r["give"]], "get": [p["id"] for p in r["get"]]} if "give" in r else {}
    out["gain"], out["cats"] = round(float(r["gain"]), 3), rnd(r["cats"])
    out["fill"] = [p["id"] for p in r.get("fill", [])]
    for k in ("team", "warnings"):
        if k in r:
            out[k] = r[k]
    for k in ("them", "fairness", "accept", "this_week"):
        if k in r:
            out[k] = round(float(r[k]), 3)
    for k in ("by_model", "them_cats"):
        if k in r:
            out[k] = rnd(r[k])
    return out


def matchup(r):
    """week.Week.report() ready for JSON."""
    side = lambda s: {**s, "final": rnd(s["final"], 1)}
    return {**r, "me": side(r["me"]), "them": side(r["them"]), "cats": rnd(r["cats"]), "cats_after": rnd(r["cats_after"]), "win": round(float(r["win"]), 3), "win_after": round(float(r["win_after"]), 3),
            "plan": [{**x, "cats": rnd(x["cats"]), **{k: round(float(x[k]), 3) for k in ("gain", "season", "score")}} for x in r["plan"]]}


def build(lg, data, written):
    """written = {"summary", "takes", "date", "cost"} from the AI, or {}."""
    per_game = lambda w: {k: (round(w[k] / w["gp"], 2) if k != "gp" else w[k]) for k in ("gp", *STATS)} if w and (w.get("gp") or 0) > 0 and w.get("fga") else None
    players = {}
    for p in lg.players:
        v = lg.value(p)
        players[p["id"]] = {
            "name": p["name"], "nba": p["nba"], "pos": p["pos"], "status": p["status"], "owner": p["owner_id"],
            "rank": round(sum(p["rank"].values()) / 2), "seen": round(p["seen"]), "locked": p.get("locked", False), "tier": p.get("tier"), "option": p.get("option"), "why": p.get("why", []),
            "offer": move(o) if p.get("tier") in ("attainable", "strong offer") and v["mine"]["total"] >= 0.08 and p["owner"] not in lg.cfg["no_trade_teams"] and (o := lg.package(p)) else None,
            "value": {"mine": round(float(v["mine"]["total"]), 3), "win": round(float(v["mine"]["win"]), 4), "average": round(float(v["average"]["total"]), 3),
                      "cats": rnd(v["mine"]["cats"]), "breadth": round(float(v["breadth"]), 1), "shape": shape(v)},
            "stats": {"year": p["year"] if (p.get("year") or {}).get("gp") else None, "last30": p["last30"] if (p.get("last30") or {}).get("gp") else None,
                      "proj": per_game(p.get("proj")), "last_year": p["last_year"] if (p.get("last_year") or {}).get("gp") else None},
            "adv": advanced(lg, p), "luck": luck(lg, p),
            "facts": facts(lg, p, v), "news": data.get("news", {}).get(p["id"]), "take": written.get("takes", {}).get(p["id"]),
        }
    scouted = scout(lg, data) if data["weeks"] else {}
    week, waivers = this_week(lg, data), lg.waivers(12)
    for r in waivers if week else []:
        r["this_week"] = week.swap_now(r["give"], r["get"])
    power = {t: sum(lg.base[m, t] for m in MODELS) / len(MODELS) for t in lg.teams}
    return {
        "synced": data["synced"], "cats": CATS, "me": lg.me, "record": data.get("record"), "status": data["status"],
        "teams": {t: {"name": n, "cats": rnd(power[t]), "blocked": n in lg.cfg["no_trade_teams"],
                      "scout": {"season": rnd(s["rates"]), "recent": rnd(s["recent"]), "won": float(s["actual"]), "deserved": round(float(s["deserved"]), 1), "notes": s["notes"],
                                "adds": s["adds"], "trades": s["trades"], "shots": round(float(s["shots"])),
                                "you": s["you"] and {"cats": rnd(s["you"]["cats"]), "win": round(s["you"]["win"], 3)}} if (s := scouted.get(t)) else None}
                  for t, n in lg.teams.items()},
        "history": data["weeks"], "adds_since": min((day(m["when"], lg.cfg["season"]) for m in data["moves"] if m["type"] != "trade"), default=None).strftime("%b %d").replace(" 0", " ")
        if any(m["type"] != "trade" for m in data["moves"]) else None,
        "players": players, "games": games(lg, data.get("games", {})), "lineup": data.get("lineup", []),
        "matchup": matchup(week.report()) if week else None, "waivers": [move(r) for r in waivers], "trades": [move(r) for r in lg.trade_search(20)], "trades_any": [move(r) for r in lg.trade_search(20, protect=False)], "protect": lg.cfg["protect"],
        "scorecard": scorecard.summary(scorecard.load()), "summary": written.get("summary"), "summary_date": written.get("date"), "cost": written.get("cost"),
    }


def last_written():
    """The AI text already on the page, so a refresh without the AI keeps it."""
    old = json.loads(DASH.read_text("utf-8")) if DASH.exists() else {}
    return {"summary": old.get("summary"), "date": old.get("summary_date"), "cost": old.get("cost"),
            "takes": {i: p["take"] for i, p in old.get("players", {}).items() if p.get("take")}}


def save(lg, data, written):
    write(DASH, build(lg, data, written))


@lru_cache(maxsize=1)
def league(_changed, cfg_text):
    return League(json.loads(browser.DATA.read_text("utf-8")), json.loads(cfg_text))


class Handler(BaseHTTPRequestHandler):
    saving = threading.Lock()

    @staticmethod
    def league():
        return league(browser.DATA.stat().st_mtime, json.dumps(config()))

    def reply(self, body, kind="application/json", code=200):
        body = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # only these four addresses exist, so the sign-in session file can never be served
        url = urlparse(self.path)
        if url.path == "/":
            self.reply(page(config()), "text/html")
        elif url.path == "/health":
            self.reply({"ok": True, "data": DASH.exists()})
        elif url.path == "/api/dashboard":
            self.reply(DASH.read_bytes()) if DASH.exists() else self.reply({"error": "No data yet. Run fantasy.py login, then fantasy.py daily."}, code=404)
        elif url.path == "/api/check":
            self.check(parse_qs(url.query))
        else:
            self.reply({"error": "Not found"}, code=404)

    def check(self, query):
        try:
            lg = self.league()
            by_id = {p["id"]: p for p in lg.players}
            give, get = ([by_id[i] for i in query.get(k, [""])[0].split(",") if i] for k in ("give", "get"))
            self.reply(move(lg.check(give, get)))
        except (ValueError, KeyError, FileNotFoundError) as e:
            self.reply({"error": str(e) if isinstance(e, ValueError) else "Those players aren't in the latest data."}, code=400)

    def do_POST(self):
        # Only JSON is accepted: other websites open in your browser can't send that here without permission.
        size = int(self.headers.get("Content-Length") or 0)
        if self.path != "/api/untouchable" or self.headers.get("Content-Type") != "application/json" or size > 10_000:
            return self.reply({"error": "Not allowed"}, code=400)
        try:
            ids = json.loads(self.rfile.read(size))["untouchable"]
            with self.saving:
                lg = self.league()
                mine = {p["id"]: p["name"] for p in lg.rosters[lg.me]}
                names = [mine[i] for i in ids]
                write(SETTINGS, {"untouchable": names})
                data = json.loads(browser.DATA.read_text("utf-8"))
                save(League(data, config()), data, last_written())
            self.reply({"untouchable": names})
        except FileNotFoundError:
            self.reply({"error": "No league data yet."}, code=400)
        except (ValueError, KeyError, TypeError):
            self.reply({"error": "Those players aren't on your team in the latest data. Reload the page."}, code=400)

    def log_message(self, *args):
        pass


def serve(host, port):
    print(f"http://{host}:{port}")
    ThreadingHTTPServer((host, port), Handler).serve_forever()

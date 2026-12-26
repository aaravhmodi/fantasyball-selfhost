"""Keeps every suggestion and weekly forecast, then checks them against what really happened."""
import json
from datetime import date

import numpy as np

import browser
from model import CATS, GAMES, MODELS, key

LOG = browser.ROOT / "data" / "scorecard.json"
TOTALS = ("fg", "fga", "ft", "fta", "fg3", "pts", "trb", "ast", "stl", "blk", "tov")  # Basketball-Reference's names, in STATS order
WAIT, STOP = 7, 28  # days before a suggestion is graded, and after which its grade is final


def load():
    return json.loads(LOG.read_text("utf-8")) if LOG.exists() else {"moves": [], "weeks": {}}


def so_far(lg, p):
    """[games, season totals...], or None before his first game."""
    t = lg.totals.get(key(p["name"]))
    return [t["games"], *(t.get(s, 0) for s in TOTALS)] if t else [0] * 12 if lg.totals else None


def played(p, start, now, weeks):
    """The player as he really was since `start`, or None if he didn't play."""
    d = np.array(now, float) - start
    return {**p, "rates": {m: d[1:] / d[0] for m in MODELS}, "avail": min(1, d[0] / (GAMES * weeks))} if d[0] > 0 else None


def grade(lg, move, days):
    """Categories a week the move was really worth, using what the players in it did since. None if someone is missing."""
    by_id = {p["id"]: p for p in lg.players}
    sides = {}
    for side in ("give", "get"):
        ps = [by_id.get(i) for i in move[side]]
        now = [p and so_far(lg, p) for p in ps]
        if not all(now):
            return None
        sides[side] = [q for p, n in zip(ps, now) if (q := played(p, move["start"][p["id"]], n, days / 7))]
    core = [p for p in lg.rosters[lg.me] if p["id"] not in move["give"] + move["get"]]
    worth = lambda ps: np.mean([lg.evaluate(m, lg.me, {lg.me: core + ps}).sum() for m in MODELS])
    return float(worth(sides["get"]) - worth(sides["give"]))


def update(lg, data, log, week, waivers, trades):
    """Add today's suggestions and this week's forecast, and grade the older ones. Returns the new log."""
    today = date.fromisoformat(data["synced"][:10])
    age = lambda m: (today - date.fromisoformat(m["date"])).days
    for m in log["moves"]:
        if WAIT <= age(m) and not m.get("final"):
            worth = grade(lg, m, age(m))
            m["actual"], m["days"] = (m.get("actual") if worth is None else round(worth, 3)), age(m)
            m["final"] = age(m) >= STOP
    open_now = {(m["kind"], *m["give"], "for", *m["get"]) for m in log["moves"] if not m.get("final")}
    for kind, best in (("add", waivers[:3]), ("trade", trades[:3])):
        for r in best:
            give, get = r["give"], r["get"] + r.get("fill", [])
            start = {p["id"]: so_far(lg, p) for p in give + get}
            if all(start.values()) and (kind, *(p["id"] for p in give), "for", *(p["id"] for p in get)) not in open_now:
                log["moves"].append({"kind": kind, "date": today.isoformat(), "give": [p["id"] for p in give], "get": [p["id"] for p in get],
                                     "names": [[p["name"] for p in give], [p["name"] for p in get]], "gain": round(float(r["gain"]), 3), "start": start})
    if week:
        log["weeks"].setdefault(str(week.m["week"]), {"date": today.isoformat(), "opp": week.opp, "cats": [round(float(x), 3) for x in week.chances(week.base[lg.me]).mean(0)]})
    for n, w in log["weeks"].items():
        if "won" not in w and n in data["weeks"]:
            mine, theirs = (data["weeks"][n][str(t)]["cats"] for t in (lg.me, w["opp"]))
            w["won"] = [0.5 if a == b else float((a > b) != (c == "TO")) for c, a, b in zip(CATS, mine, theirs)]
    return log


def summary(log):
    """The log ready for the page, with the totals that say whether to trust it."""
    graded = [m for m in log["moves"] if m.get("actual") is not None]
    weeks = {n: w for n, w in log["weeks"].items() if "won" in w}
    said, won = (np.array([x for w in weeks.values() for x in w[k]]) for k in ("cats", "won"))
    bands = [(lo, hi, (said >= lo) & (said < hi)) for lo, hi in ((0, 0.2), (0.2, 0.4), (0.4, 0.6), (0.6, 0.8), (0.8, 1.01))]
    return {
        "moves": [{k: v for k, v in m.items() if k != "start"} for m in reversed(log["moves"])], "weeks": log["weeks"], "wait": WAIT,
        "graded": len(graded), "helped": sum(m["actual"] > 0 for m in graded),
        "promised": round(float(np.mean([m["gain"] for m in graded])), 3) if graded else None, "got": round(float(np.mean([m["actual"] for m in graded])), 3) if graded else None,
        "bands": [{"from": lo, "to": min(hi, 1), "n": int(x.sum()), "said": round(float(said[x].mean()), 3), "won": round(float(won[x].mean()), 3)} for lo, hi, x in bands if len(said) and x.any()],
    }

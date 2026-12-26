"""python test_model.py"""
import json
import random
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

import ai
import dashboard
import pregame
import scorecard
import scout
import week
from model import CATS, League, five_or_more, news_time, rates_b

SLOTS = ["PG", "SG", "G", "SF", "PF", "F", "C", "C", "Util", "Util"]
CFG = {"team_id": 1, "slots": SLOTS, "untouchable": ["P1-0", "P1-1"], "no_trade_teams": ["Team 3"], "protect": ["AST"], "calibration": {}}


def fake_data():
    rnd = random.Random(7)

    def player(pid, owner, q):
        s = {"fgm": 4 + 5 * q, "fga": 9 + 10 * q, "ftm": 1 + 5 * q, "fta": 1.5 + 5.5 * q, "tpm": 0.5 + 3 * rnd.random(),
             "pts": 9 + 18 * q, "reb": 3 + 8 * rnd.random(), "ast": 1 + 7 * rnd.random(), "st": 0.4 + 1.3 * rnd.random(),
             "blk": 0.1 + 1.5 * rnd.random(), "to": 1 + 2 * q}
        return {"id": pid, "name": pid, "nba": "X", "pos": "C", "status": "", "owner_id": owner,
                "owner": f"Team {owner}" if owner else "FA", "preseason": int(200 - 190 * q) + rnd.randint(-5, 30),
                "year": {"gp": 20, **s}, "last30": {"gp": 12, **s}, "proj": {"gp": 60, **{k: v * 60 for k, v in s.items()}}}

    ps = [player(f"P{t}-{i}", t, max(0.05, 1 - i / 12)) for t in range(1, 7) for i in range(13)]
    ps += [player(f"F{i}", None, 0.25) for i in range(40)]
    return {"players": ps, "draft": {}, "moves": [], "status": [], "bbref": {}}


lg = League(fake_data(), CFG)
for m in "AB":  # every matchup has one winner per category, so win chances must average to one half
    for c in range(9):
        assert abs(sum(lg.base[m, t][c] for t in lg.teams) / len(lg.teams) - 0.5) < 1e-9, CATS[c]

assert abs(lg.delta(1, {1: lg.rosters[1]})).max() < 1e-12
assert lg.delta(1, {1: lg.rosters[1][:-1] + [lg.rosters[2][0]]}).sum(1).min() > 0, "swapping a scrub for a star must help"

moves, deals = lg.waivers(), lg.trade_search(limit=999)
assert moves and deals
for r in moves + deals:
    assert r["gain"] > 0
    assert not any(p["name"] in CFG["untouchable"] for p in r["give"]), "offered an untouchable"
for r in deals:
    assert lg.teams[r["team"]] != "Team 3", "traded with a blocked team"
    assert not any(p["locked"] for p in r["get"]), "asked for a star"
    assert r["cats"][CATS.index("AST")] >= 0, "lost a protected category"

anything = lg.trade_search(limit=999, protect=False)
assert len(anything) > len(deals) and {(r["give"][0]["id"], r["get"][0]["id"]) for r in deals} <= {(r["give"][0]["id"], r["get"][0]["id"]) for r in anything}, "dropping the rule can only add trades"

tiers = {p["tier"] for t in lg.rosters for p in lg.rosters[t]}
assert tiers == {"keep", "chip", "untouchable", "strong offer", "attainable"}
for p in (p for t in lg.rosters if t != 1 for p in lg.rosters[t] if p["tier"] != "untouchable"):
    r = lg.package(p)
    if r:
        assert r["cats"][CATS.index("AST")] >= 0 and r["gain"] > 0.02 and r["fairness"] >= (1 if p["tier"] == "attainable" else 1.15) and not any(q["locked"] for q in r["give"])

free = lg.free[-1]
star = lg.rosters[2][0]
v = lg.value(star)
assert v["mine"]["total"] > lg.value(free)["mine"]["total"] and v["mine"]["win"] > 0 and v["average"]["total"] > 0
assert abs(v["mine"]["cats"].sum() - v["mine"]["total"]) < 1e-9 and 1 <= v["breadth"] <= 9
blocker = {**free, "id": "blk", "rates": {}}
for m in "AB":  # same player with three more blocks: the help must sit in one category
    blocker["rates"][m] = lg.replacement[m] + [0, 0, 0, 0, 0, 0, 0, 0, 0, 3, 0]
b = lg.value(blocker)
assert CATS[b["mine"]["cats"].argmax()] == "BLK" and b["breadth"] < v["breadth"], "a one-category player must look narrow"
coin = five_or_more(np.full((1, 9), 0.5))[0]
assert abs(coin - 0.5) < 1e-12, "nine coin flips win the week half the time"
try:
    lg.check([star], [free])
    raise AssertionError("gave away a player who is not yours")
except ValueError:
    pass

row = {"games": 70, "mp_per_g": 30, "fg3_per_g": 2, "fg3a_per_g": 5.5, "fg2_per_g": 4, "fg2a_per_g": 8, "ft_per_g": 3,
       "fta_per_g": 4, "trb_per_g": 5, "ast_per_g": 4, "stl_per_g": 1, "blk_per_g": 0.5, "tov_per_g": 2}
hot = {**row, "games": 20, "fg3_per_g": 3}
assert row["fg3_per_g"] < rates_b(hot, row, None)[4] < hot["fg3_per_g"], "a hot shooter must be pulled toward his history"
thu = datetime(2026, 12, 3, 22, 50)
for said, date in (("Today, 9:28 am", "Dec 3, 9:28 am"), ("Yesterday, 4:18 pm", "Dec 2, 4:18 pm"), ("Tuesday, 10:44 pm", "Dec 1, 10:44 pm"),
                   ("Thursday, 1:00 pm", "Nov 26, 1:00 pm"), ("17 minutes ago", "Dec 3, 10:33 pm"), ("Nov 20, 3:00 pm", "Nov 20, 3:00 pm")):
    assert news_time(said, thu) == date, (said, news_time(said, thu))
dashboard.SETTINGS = Path(tempfile.mkdtemp()) / "settings.json"
assert dashboard.config()["untouchable"], "config.json is the starting list"
dashboard.write(dashboard.SETTINGS, {"untouchable": ["P1-5"]})
assert dashboard.config()["untouchable"] == ["P1-5"] and dashboard.config()["team_id"], "the page's list replaces config.json's, nothing else"
relocked = League(fake_data(), {**CFG, "untouchable": ["P1-5"]})
assert [p["name"] for p in relocked.rosters[1] if p["locked"]] == ["P1-5"]
assert not any(p["name"] == "P1-5" for r in relocked.waivers(999) + relocked.trade_search(999) for p in r["give"])

rnd = random.Random(1)
weeks = {str(w): {str(t): {"opp": 1, "score": 4, "cats": [rnd.random() for _ in range(9)], "fga": 500} for t in range(1, 7)} for w in (1, 2, 10)}
play = scout.all_play(weeks)
assert all(p.shape == (3, 9) for p in play.values()) and abs(np.mean(list(play.values())) - 0.5) < 1e-9, "the league as a whole must average one half"
A, B = [{"id": "a", "name": "a"}], [{"id": "b", "name": "b"}]
log = [{"type": "trade", "team": t, "when": w, "players": p} for w, t, p in (("Nov 8, 1:00 pm", 1, A), ("Nov 8, 1:00 pm", 2, B), ("Nov 1, 1:00 pm", 1, B), ("Nov 1, 1:00 pm", 2, A))]
assert scout.undone(scout.deals(log)) == [(1, 2, "Nov 1, 1:00 pm", "Nov 8, 1:00 pm")] and scout.undone(scout.deals(log[:2])) == []
assert scout.day("Jan 2, 3:00 pm", 2026).year == 2027 and scout.day("Nov 2, 3:00 pm", 2026).year == 2026

P = lambda n, pos: {"id": n, "pos": pos}
assert {p["id"] for p in week.lineup([P("a", "PG,C"), P("b", "PG")], ["PG", "C"])} == {"a", "b"}, "a flexible player must move over for one who isn't"
assert {p["id"] for p in week.lineup([P("a", "C"), P("b", "C"), P("c", "C")], ["C", "Util", "PG"])} == {"a", "b"}, "the worst of three centers sits"
assert week.adds_left(["Waiver Priority: 8th", "You have used 1 of your 4 player adds for this week"]) == 3 and week.adds_left([]) == 0

early, late = lg.week["A"][1], lg.week["A"][2]
assert np.allclose(lg.win_table((*early, early[0]), [(*late, late[0])]), lg.win_table(early, [late])), "a week that hasn't started is an ordinary week"


def matchup(read, score=(500, 400)):
    data = fake_data()
    for i, p in enumerate(data["players"]):
        p["nba"], p["pos"] = ("X", "Y")[i % 2], ("PG", "SG", "SF", "PF", "C")[i % 5]
    side = lambda pts: {"score": 0, "totals": [200, 400, 80, 100, 50, pts, 200, 120, 30, 20, 60]}
    data["status"] = ["You have used 2 of your 4 player adds for this week"]
    data["matchup"] = {"week": 1, "start": "2026-12-01", "end": "2026-12-03", "read": read, "returns": {}, "sides": {"1": side(score[0]), "2": side(score[1])},
                       "games": [{"day": f"2026-12-0{d}", "tip": f"2026-12-0{d}T20:00Z", "teams": t} for d, t in ((1, ["X", "Y"]), (2, ["X", "Z"]), (3, ["X", "Z"]))]}
    return week.Week(League(data, CFG), data)


w = matchup("2026-12-01T15:00:00+00:00")
r = w.report()
assert r["opp"] == 2 and r["adds"] == 2 and len(w.days) == 3
assert r["me"]["final"][5] > 500 and r["me"]["games"][1] <= r["me"]["games"][0]
assert 1 <= len(r["plan"]) <= 2 and r["cats_after"].sum() > r["cats"].sum()
for x in r["plan"]:
    assert w.players[x["drop"]]["name"] not in CFG["untouchable"] and x["gain"] > 0 and w.players[x["add"]]["owner_id"] is None
assert (matchup("2026-12-03T21:15:00+00:00").left[("X", "2026-12-03")]) == 0.5, "halfway through a game, half of it is left"
over = matchup("2026-12-04T05:00:00+00:00")
done = over.chances(over.base[1])
assert over.days == [] and done[0][CATS.index("PTS")] > 0.999 and abs(done[0][CATS.index("REB")] - 0.5) < 1e-9, "with no games left, the score decides"
assert not over.report()["plan"]

# scorecard: a pickup who really was better than the player dropped must grade above zero, and the reverse below
data = fake_data()
drop, add = data["players"][12], data["players"][80]
line = lambda games, q: {"games": games, "fg": 8 * q * games, "fga": 16 * q * games, "ft": 4 * q * games, "fta": 5 * q * games, "fg3": 2 * q * games, "pts": 22 * q * games,
                         "trb": 8 * q * games, "ast": 5 * q * games, "stl": q * games, "blk": q * games, "tov": 2 * q * games}
data.update(synced="2026-12-01T10:00-05:00", weeks={}, bbref={"totals_0": {p["name"]: line(20, 0.5) for p in data["players"]}})
first = League(json.loads(json.dumps(data)), CFG)  # League adds arrays to the players it is given
move = {"give": [first.find(drop["name"])], "get": [first.find(add["name"])], "gain": 0.1}
log = scorecard.update(first, data, {"moves": [], "weeks": {}}, None, [move], [])
assert len(scorecard.update(first, data, log, None, [move], [])["moves"]) == 1, "the same suggestion is logged once"
assert scorecard.summary(log)["graded"] == 0, "too early to grade"
for good, bad, sign in ((add, drop, 1), (drop, add, -1)):
    later = json.loads(json.dumps(data)) | {"synced": "2026-12-11T10:00-05:00"}
    later["bbref"]["totals_0"][good["name"]] = {k: v + line(5, 1.2)[k] for k, v in line(20, 0.5).items()}
    later["bbref"]["totals_0"][bad["name"]] = {k: v + line(4, 0.3)[k] for k, v in line(20, 0.5).items()}
    done = scorecard.summary(scorecard.update(League(later, CFG), later, json.loads(json.dumps(log)), None, [], []))
    assert done["graded"] == 1 and done["got"] * sign > 0, (done["got"], sign)
guess = {"moves": [], "weeks": {"1": {"date": "2026-12-01", "opp": 2, "cats": [0.9] * 9}}}
data["weeks"] = {"1": {"1": {"cats": [1] * 8 + [5]}, "2": {"cats": [0] * 8 + [9]}}}
assert scorecard.summary(scorecard.update(first, data, guess, None, [], []))["bands"] == [{"from": 0.8, "to": 1, "n": 9, "said": 0.9, "won": 1.0}], "fewer turnovers wins too"

now = datetime(2026, 12, 4, 18, 30, tzinfo=timezone(timedelta(hours=-5)))
games = [{"day": "2026-12-04", "tip": t, "teams": x} for t, x in (("2026-12-04T22:00Z", ["OLD", "O2"]), ("2026-12-05T00:00Z", ["ATL", "PHI"]), ("2026-12-05T02:30Z", ["DAL", "SAS"]))]
row = lambda slot, name, nba, pos, status="": {"slot": slot, "name": name, "nba": nba, "pos": pos, "status": status, "opp": ""}
rows = [row("PG", "Started", "OLD", "PG"), row("SG", "Out", "ATL", "SG", "O"), row("C", "Idle", "DEN", "C"), row("BN", "Guard", "DAL", "SG"), row("BN", "Point", "SAS", "PG"), row("BN", "Hurt", "ATL", "C", "INJ")]
assert pregame.due(rows, games, now) and not pregame.due(rows, games, now - timedelta(minutes=30)) and not pregame.due(rows, games, now + timedelta(minutes=30))
assert pregame.problems(rows, games, "2026-12-04", now, ["PG", "SG", "C"]) == [
    "Out is out (O) and still in your lineup for 7:00 PM.", "Guard plays at 9:30 PM but is on your bench, and there's a spot open."], "the point guard's only spot is locked"
rows[1:2] = [row("SG", "Fine", "ATL", "SG")]
assert pregame.problems(rows, games, "2026-12-04", now, ["PG", "SG", "C"]) == []

ai.call = lambda *_: (["- draft", "- final"], 0.001)
assert ai.todo("", "", "") == ("- final", 0.001), "a draft before the answer must not be shown"
ai.call = lambda *_: (["1|hold", "2|sell\nnot asked|x"], 0.001)
assert ai.takes(["1 | a", "2 | b"])[0] == {"1": "hold", "2": "sell"}

# game scores: a pickup's own game is worth about nothing, a big night scores high but never 100, a scoreless one low but never 0
assert abs(lg.game_value(lg.replacement["A"]).sum()) < 0.03
big, zero = [14, 24, 8, 9, 4, 40, 12, 10, 2, 2, 2], [0, 6, 0, 0, 0, 0, 1, 0, 0, 0, 3]
g = dashboard.games(lg, {lg.rosters[1][0]["id"]: [{"day": "2026-11-0" + str(i), "opp": "X", "min": 30, "line": x} for i, x in enumerate((big, zero, big))]})
g = next(iter(g.values()))
assert g[0]["score"] > 50 > g[1]["score"] >= 1 and g[0]["score"] <= 99 and g[0]["usual"] > g[1]["usual"] and g[0]["good"] and g[0]["often"] == 2 and not g[1]["good"] and g[1]["often"] == 1
print("ok")

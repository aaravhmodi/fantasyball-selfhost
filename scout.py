"""Scouting report per team, from every finished week, every move and the draft."""
from collections import Counter
from datetime import datetime

import numpy as np

from model import CATS, MODELS, OUT, five_or_more

WORDS = dict(zip(CATS, ("field goal %", "free throw %", "threes", "points", "rebounds", "assists", "steals", "blocks", "turnovers")))


def words(cats, low=False):
    names = [("low " if low and CATS[i] == "TO" else "") + WORDS[CATS[i]] for i in cats]
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


def all_play(weeks):
    """{team: array (weeks, 9)}: the share of the other teams each team would have beaten in each category, each week."""
    order = sorted(weeks, key=int)
    teams = [int(t) for t in weeks[order[0]]] if order else []
    out = {t: [] for t in teams}
    for w in order:
        x = np.array([weeks[w][str(t)]["cats"] for t in teams])
        x[:, 8] *= -1  # fewer turnovers wins
        beat = (x[:, None, :] > x[None, :, :]).sum(1) + 0.5 * ((x[:, None, :] == x[None, :, :]).sum(1) - 1)
        for t, row in zip(teams, beat / (len(teams) - 1)):
            out[t].append(row)
    return {t: np.array(r) for t, r in out.items()}


def day(when, season):
    """Yahoo leaves the year out: "Dec 3, 3:29 pm"."""
    t = datetime.strptime(f"2000 {when}", "%Y %b %d, %I:%M %p")
    return t.replace(year=season + (t.month < 8))


def deals(moves):
    """Trades as pairs of sides, newest first: [(when, team a, what a got, team b, what b got)]."""
    sides = {}
    for m in moves:
        if m["type"] == "trade":
            sides.setdefault(m["when"], []).append(m)
    out = []
    for when, group in sides.items():
        for a, b in zip(group[::2], group[1::2]):  # Yahoo lists the two sides of a trade one after the other
            out.append((when, a["team"], a["players"], b["team"], b["players"]))
    return out


def undone(trades):
    """Trades later reversed: the same two teams hand at least one player back each way."""
    ids = lambda ps: {p["id"] for p in ps}
    pairs = []
    for i, (w1, a, got_a, b, got_b) in enumerate(trades):
        for w2, c, got_c, d, got_d in trades[i + 1:]:
            if {a, b} == {c, d}:
                back_a, back_b = (got_c, got_d) if a == c else (got_d, got_c)
                if ids(got_a) & ids(back_b) and ids(got_b) & ids(back_a):
                    pairs.append((a, b, w2, w1))
    return pairs


def scout(lg, data):
    """{team id: {"rates", "recent", "actual", "deserved", "adds", "trades", "shots", "you", "notes": {heading: [sentences]}}}"""
    weeks, moves, season = data["weeks"], data["moves"], lg.cfg["season"]
    play = all_play(weeks)
    by_id = {p["id"]: p for p in lg.players}
    value = {p["id"]: lg.value(p) for p in lg.players}
    trades, swaps = deals(moves), undone(deals(moves))
    adds = {t: [m for m in moves if m["team"] == t and m["type"] == "add"] for t in lg.teams}
    lean = lambda ps: np.mean([value[p]["average"]["cats"] for p in ps], axis=0) if ps else np.zeros(9)
    usual = lean([m["players"][0]["id"] for ms in adds.values() for m in ms if m["players"][0]["id"] in value])
    fga = {t: np.mean([w[str(t)]["fga"] for w in weeks.values()]) for t in play}
    trade_ideas = lg.trade_search(limit=200)
    out = {}
    for t, name in lg.teams.items():
        x = play[t]
        rates, recent, early = x.mean(0), x[-3:].mean(0), x[:-3].mean(0) if len(x) > 3 else x.mean(0)
        won = sum(w[str(t)]["score"] for w in weeks.values())
        ties = sum(sum(a == b for a, b in zip(w[str(t)]["cats"], w[str(w[str(t)]["opp"])]["cats"])) for w in weeks.values())
        deserved = x.sum()
        notes = {k: [] for k in ("Strengths", "Weaknesses", "Trend", "How they play", "Trades and draft", "Against you")}

        order = rates.argsort()
        strong, weak = [i for i in order[::-1][:4] if rates[i] >= 0.6], [i for i in order[:4] if rates[i] <= 0.4]
        if strong:
            notes["Strengths"].append(", ".join(f"{words([i], low=True)} (beats {100 * rates[i]:.0f}% of the league)" for i in strong).capitalize() + ".")
        if weak:
            notes["Weaknesses"].append(", ".join(f"{words([i], low=True)} (beats {100 * rates[i]:.0f}%)" for i in weak).capitalize() + ".")
        up, down = [i for i in range(9) if recent[i] - early[i] >= 0.25], [i for i in range(9) if recent[i] - early[i] <= -0.25]
        if up:
            notes["Trend"].append(f"Better over the last 3 weeks in {words(up)}.")
        if down:
            notes["Trend"].append(f"Worse over the last 3 weeks in {words(down)}.")
        luck = won + ties / 2 - deserved
        if abs(luck) >= 2.5:
            notes["Trend"].append(f"{'Lucky' if luck > 0 else 'Unlucky'} schedule: {won:.0f} categories won, {deserved:.0f} deserved on their numbers.")

        # how they manage
        n, span = len(adds[t]), None
        dates = [day(m["when"], season) for m in moves if m["type"] != "trade"]
        if dates:  # trades can be known further back than adds and drops
            first = min(dates)
            span = max(1, (max(dates) - first).days / 7)
        quick = 0
        for m in adds[t]:
            gone = [day(d["when"], season) for d in moves if d["type"] == "drop" and d["team"] == t and d["players"][0]["id"] == m["players"][0]["id"]]
            quick += any(0 <= (g - day(m["when"], season)).total_seconds() <= 5 * 86400 for g in gone)
        if span:
            habit = "Very active" if n / span >= 2.5 else "Active" if n / span >= 1.2 else "Quiet" if n / span >= 0.4 else "Barely touches the team"
            notes["How they play"].append(f"{habit}: {n} adds since {first:%b} {first.day}, about {n / span:.1f} a week" + (f", {quick} of them dropped again within 5 days." if quick else "."))
        added = [m["players"][0]["id"] for m in adds[t] if m["players"][0]["id"] in value]
        if len(added) >= 4:
            tilt = lean(added) - usual
            chase = [i for i in tilt.argsort()[::-1][:2] if tilt[i] >= 0.01]
            if chase:
                notes["How they play"].append(f"Pickups lean toward {words(chase, low=True)}.")
        place = sorted(fga, key=fga.get, reverse=True).index(t) + 1
        if place <= 2 or place >= len(fga) - 1:
            notes["How they play"].append(f"{'Uses the most' if place <= 2 else 'Uses the fewest'} games: {fga[t]:.0f} shots a week, #{place} in the league.")
        hurt = [p["name"] for p in lg.rosters[t] if p["status"] in OUT]
        if len(hurt) >= 2:
            notes["How they play"].append(f"{len(hurt)} players out now: {', '.join(hurt[:5])}.")

        # trades and draft
        mine = [d for d in trades if t in (d[1], d[3])]
        partners = Counter(d[3] if d[1] == t else d[1] for d in mine)
        if mine:
            top, times = partners.most_common(1)[0]
            notes["Trades and draft"].append(f"{len(mine)} trade{'s' * (len(mine) > 1)}" + (f", {times} of them with {lg.teams[top]}." if times > 1 else "."))
            got = [p["id"] for d in mine for p in (d[2] if d[1] == t else d[4])]
            gave = [p["id"] for d in mine for p in (d[4] if d[1] == t else d[2])]
            slump = lambda ids: np.mean([min(by_id[i]["year_rank"], 200) - min(by_id[i]["preseason"] or 200, 200) for i in ids if i in by_id and by_id[i]["year_rank"]] or [0])
            if len(mine) >= 2 and abs(slump(got) - slump(gave)) >= 20:
                notes["Trades and draft"].append("Tends to buy big names who are playing below their draft price." if slump(got) > slump(gave) else "Tends to buy players who are outplaying their draft price.")
        else:
            notes["Trades and draft"].append("Has not made a trade.")
        for a, b, w1, w2 in swaps:
            if t in (a, b):
                notes["Trades and draft"].append(f"Swapped players with {lg.teams[b if t == a else a]} on {w1.split(',')[0]} and swapped them back {'the same day' if w1.split(',')[0] == w2.split(',')[0] else 'on ' + w2.split(',')[0]}.")
        picks = {p["name"]: d["pick"] for p in lg.players for d in [lg.draft.get(p["name"])] if d and d["team"] == name}
        kept = [p for p in lg.rosters[t] if p["name"] in picks]
        notes["Trades and draft"].append(f"Still has {len(kept)} of their 13 draft picks.")
        ranked = sorted((p for p in lg.players if p["name"] in picks and p["year_rank"]), key=lambda p: picks[p["name"]] - p["year_rank"])
        if ranked:
            best, worst = ranked[-1], next((p for p in ranked if picks[p["name"]] <= 80), None)
            notes["Trades and draft"].append(f"Best pick: {best['name']} (picked {picks[best['name']]}, playing like {best['year_rank']})."
                                             + (f" Worst: {worst['name']} (picked {picks[worst['name']]}, playing like {worst['year_rank']})." if worst and worst["year_rank"] > picks[worst["name"]] + 20 else ""))
        entry = {"rates": rates, "recent": recent, "actual": won + ties / 2, "deserved": deserved, "adds": n, "trades": len(mine), "shots": fga[t], "you": None}

        if t != lg.me:
            rows = [lg.win_table(lg.week[m][lg.me], [lg.week[m][t]]) for m in MODELS]
            cats, win = np.mean(rows, axis=0)[0], float(np.mean([five_or_more(r)[0] for r in rows]))
            entry["you"] = {"cats": cats, "win": win}
            good, bad = [i for i in cats.argsort()[::-1] if cats[i] >= 0.6], [i for i in cats.argsort() if cats[i] <= 0.4]
            notes["Against you"].append(f"You win the week about {100 * win:.0f}% of the time, with both teams at full strength.")
            if good:
                notes["Against you"].append(f"Lean on {words(good[:4])}.")
            if bad:
                notes["Against you"].append(f"You usually lose {words(bad[:4])}.")
            close = sorted((i for i in range(9) if 0.4 < cats[i] < 0.6), key=lambda i: abs(cats[i] - 0.5))[:4]
            if close:
                notes["Against you"].append(f"Closest toss-ups: {words(close)}. Aim your adds here.")
            for w in sorted(weeks, key=int):
                if weeks[w][str(lg.me)]["opp"] == t:
                    a, b = weeks[w][str(lg.me)]["score"], weeks[w][str(t)]["score"]
                    notes["Against you"].append(f"Week {w}: you {'won' if a > b else 'lost' if a < b else 'tied'} {a:.0f}-{b:.0f}.")
            ideas = [r for r in trade_ideas if r["team"] == t]
            if name in lg.cfg["no_trade_teams"]:
                notes["Against you"].append("On your no-trade list.")
            elif ideas:
                r = max(ideas, key=lambda r: r["gain"] * r["accept"])
                notes["Against you"].append(f"Best trade to offer: {' + '.join(p['name'] for p in r['give'])} for {' + '.join(p['name'] for p in r['get'])} ({r['gain']:+.2f}"
                                            + (f" including adding {r['fill'][0]['name']}" if r["fill"] else "") + ").")
            else:
                notes["Against you"].append("No realistic trade with them helps you right now.")
        entry["notes"] = {k: v for k, v in notes.items() if v}
        out[t] = entry
    return out

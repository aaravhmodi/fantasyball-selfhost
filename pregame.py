"""Shortly before your players' games: is anyone out, or sitting on the bench with a free spot?"""
from datetime import datetime, timedelta

from model import OUT
from week import lineup

SOON = (timedelta(minutes=5), timedelta(minutes=35))  # the timer runs every 30 minutes, so each tip-off is caught once


def tips(games, now):
    """{NBA team: tip-off} for games that haven't started and are less than a day away."""
    out = {}
    for g in games:
        tip = datetime.fromisoformat(g["tip"].replace("Z", "+00:00"))
        if now < tip < now + timedelta(hours=18):
            out.update(dict.fromkeys(g["teams"], tip))
    return out


def due(rows, games, now):
    """Does one of your players tip off soon?"""
    t = tips(games, now)
    return any(p["nba"] in t and SOON[0] < t[p["nba"]] - now <= SOON[1] for p in rows)


def problems(rows, games, today, now, slots):
    """Sentences to send to the phone. rows is your Yahoo lineup; players whose game has started can't be moved."""
    ahead = tips([g for g in games if g["day"] == today], now)
    playing = {t for g in games if g["day"] == today for t in g["teams"]}
    starting = [p for p in rows if p["slot"] in slots]
    started = [p for p in starting if p["nba"] in playing and p["nba"] not in ahead]
    useful = [p for p in starting if p["nba"] in ahead and p["status"] not in OUT]
    bench = [p for p in rows if p["slot"] == "BN" and p["nba"] in ahead and p["status"] not in OUT]
    free = list(slots)
    for p in started:
        free.remove(p["slot"])
    best = lineup([{**p, "id": p["name"]} for p in useful + bench], free)
    add = [p for p in bench if p["name"] in {q["name"] for q in best}]
    hour = lambda p: f"{ahead[p['nba']].astimezone(now.tzinfo):%I:%M %p}".lstrip("0")
    out = [f"{p['name']} is out ({p['status']}) and still in your lineup for {hour(p)}." for p in starting if p["nba"] in ahead and p["status"] in OUT]
    out += [f"{p['name']} plays at {hour(p)} but is on your bench, and there's a spot open." for p in add]
    out += [f"{p['name']} is questionable for {hour(p)}. Check before tip-off." for p in useful if p["status"] and SOON[0] < ahead[p["nba"]] - now <= SOON[1]]
    return out

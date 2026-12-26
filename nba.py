"""NBA schedule and injury return dates from ESPN's public pages. Yahoo isn't asked for either."""
import gzip
import json
import urllib.request
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/"
YAHOO_NAME = {"GS": "GSW", "NO": "NOP", "NY": "NYK", "SA": "SAS", "UTAH": "UTA", "WSH": "WAS"}


def get(path):
    with urllib.request.urlopen(path if path.startswith("https:") else URL + path, timeout=30) as res:
        body = res.read()
    return json.loads(gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body)  # ESPN compresses without being asked


def games(start, end):
    """[{"day", "tip" (UTC), "teams"}] from start to end. ESPN answers one day at a time. Cup games without teams yet are left out."""
    out, day = [], date.fromisoformat(start)
    while day <= date.fromisoformat(end):
        for e in get(f"scoreboard?dates={day:%Y%m%d}")["events"]:
            teams = [c["team"]["abbreviation"] for c in e["competitions"][0]["competitors"]]
            if "TBD" not in teams and e["status"]["type"]["name"] not in ("STATUS_POSTPONED", "STATUS_CANCELED"):
                out.append({"day": day.isoformat(), "tip": e["date"], "teams": [YAHOO_NAME.get(t, t) for t in teams]})
        day += timedelta(days=1)
    return out


def returns():
    """{player name: earliest date he might play again}"""
    return {i["athlete"]["displayName"]: i["details"]["returnDate"]
            for t in get("injuries")["injuries"] for i in t["injuries"] if i.get("details", {}).get("returnDate")}


def gamelogs(players, key):
    """{player id: [{"day", "opp", "min", "line"}]} for this regular season, line in model.STATS order. players = [(id, name, Yahoo team)]."""
    espn = {v: k for k, v in YAHOO_NAME.items()}
    ids = {}
    for team in {t for _, _, t in players}:
        for a in get(f"teams/{espn.get(team, team)}/roster")["athletes"]:
            ids[key(a["displayName"])] = a["id"]
    out = {}
    for pid, name, _ in players:
        if key(name) not in ids:
            continue
        log = get(f"https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/{ids[key(name)]}/gamelog")
        out[pid] = [row for season in log["seasonTypes"] if "Regular" in season["displayName"]
                    for month in season["categories"] for e in month.get("events", []) if (row := game(log, e))]
        out[pid].sort(key=lambda g: g["day"])
    return out


def game(log, e):
    s = dict(zip(log["labels"], e["stats"]))
    if not float(s["MIN"] or 0):
        return None
    pair = lambda k: [int(x) for x in s[k].split("-")]
    (fgm, fga), (tpm, _), (ftm, fta) = pair("FG"), pair("3PT"), pair("FT")
    ev = log["events"][e["eventId"]]
    return {"day": datetime.fromisoformat(ev["gameDate"]).astimezone(ZoneInfo("America/New_York")).date().isoformat(), "opp": ("@" if ev["atVs"] == "@" else "") + YAHOO_NAME.get(ev["opponent"]["abbreviation"], ev["opponent"]["abbreviation"]),
            "min": float(s["MIN"]), "line": [fgm, fga, ftm, fta, tpm, int(s["PTS"]), int(s["REB"]), int(s["AST"]), int(s["STL"]), int(s["BLK"]), int(s["TO"])]}

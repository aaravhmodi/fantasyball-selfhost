"""Reads an ESPN league into the same shape yahoo.js returns. ESPN's fantasy API is unofficial; every request is a GET."""
import json
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

BASE = "https://lm-api-reads.fantasy.espn.com/apis/v3/games/fba/seasons"
TZ = ZoneInfo("America/Toronto")
# ESPN's ids. Team names match Yahoo's, which the rest of the code uses.
NBA = dict(enumerate("ATL BOS NOP CHI CLE DAL DEN DET GSW HOU IND LAC LAL MIA MIL MIN BKN NYK ORL PHI PHX POR SAC SAS OKC UTA WAS TOR MEM CHA".split(), 1))
SLOT = {0: "PG", 1: "SG", 2: "SF", 3: "PF", 4: "C", 5: "G", 6: "F", 7: "SG/SF", 8: "G/F", 9: "PF/C", 10: "F/C", 11: "Util", 12: "BN", 13: "IL"}
STAT = {"fgm": "13", "fga": "14", "ftm": "15", "fta": "16", "tpm": "17", "pts": "0", "reb": "6", "ast": "3", "st": "2", "blk": "1", "to": "11"}
CAT_IDS = ("19", "20", "17", "0", "6", "3", "2", "1", "11")  # model.CATS order
STATUS = {"OUT": "O", "DAY_TO_DAY": "DTD", "QUESTIONABLE": "Q", "DOUBTFUL": "D", "PROBABLE": "P", "SUSPENSION": "SUSP"}


def get(url, cookie="", flt=None):
    headers = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
    if cookie:
        headers["Cookie"] = cookie
    if flt:
        headers["X-Fantasy-Filter"] = json.dumps(flt)
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as res:
            return json.load(res)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise SystemExit("ESPN says this league is private. Run: python fantasy.py login") from e
        if e.code == 404:
            raise SystemExit("ESPN has no such league this season. Check league_id and season in config.json.") from e
        raise


def per_game(p, season, source, split):
    """One block of a player's stats as per-game averages, or None. source 0 = real, 1 = projected; split 0 = season, 3 = last 30 days."""
    for s in p.get("stats", []):
        if (s.get("seasonId"), s.get("statSourceId"), s.get("statSplitTypeId")) == (season, source, split):
            total = s.get("stats") or {}
            gp = total.get("42")
            if gp:
                return {"gp": int(gp), **{k: total.get(i, 0) / gp for k, i in STAT.items()}}
    return None


def player(entry, season, teams):
    p = entry["player"]
    team = entry.get("onTeamId") or None
    proj = per_game(p, season, 1, 0)
    if proj:  # the model expects the projection as season totals
        proj = {k: v if k == "gp" else v * proj["gp"] for k, v in proj.items()}
    ranks = p.get("draftRanksByRankType") or {}
    return {
        "id": str(p["id"]), "name": p["fullName"], "nba": NBA.get(p.get("proTeamId"), ""),
        "pos": ",".join(SLOT[s] for s in sorted(p.get("eligibleSlots", [])) if s <= 4),
        "status": STATUS.get(p.get("injuryStatus"), ""), "owner_id": team, "owner": teams.get(team, "FA"),
        "preseason": (ranks.get("ROTO") or ranks.get("STANDARD") or {}).get("rank"),
        "year": per_game(p, season, 0, 0) or {}, "last30": per_game(p, season, 0, 3) or {},
        "proj": proj or {}, "last_year": per_game(p, season - 1, 0, 0) or {},
    }


def week_dates(game_days):
    """ESPN's fantasy weeks as [(Monday, Sunday)]. A week too short to stand alone (the All-Star break) is joined to the next one."""
    monday = min(game_days) - timedelta(days=min(game_days).weekday())
    weeks, start, played = [], None, 0
    while monday <= max(game_days):
        start = start or monday
        played += sum(monday + timedelta(days=i) in game_days for i in range(7))
        if played > 4 or monday + timedelta(days=7) > max(game_days):
            weeks.append((start, monday + timedelta(days=6)))
            start, played = None, 0
        monday += timedelta(days=7)
    return weeks


def totals(side):
    return {k: v.get("score") or 0 for k, v in ((side.get("cumulativeScore") or {}).get("scoreByStat") or {}).items()}


def finished_weeks(schedule, current, teams):
    """{week: {team id: {opp, score, cats, fga}}} for weeks before this one in which every team played."""
    weeks = {}
    for m in schedule:
        week = m.get("matchupPeriodId", 0)
        if week >= current or "away" not in m or "home" not in m:
            continue
        for side, other in ((m["home"], m["away"]), (m["away"], m["home"])):
            t = totals(side)
            if "14" in t:
                t.setdefault("19", t["13"] / t["14"] if t["14"] else 0)
                t.setdefault("20", t["15"] / t["16"] if t.get("16") else 0)
                weeks.setdefault(str(week), {})[str(side["teamId"])] = {
                    "opp": other["teamId"], "score": side["cumulativeScore"].get("wins", 0), "cats": [t.get(i, 0) for i in CAT_IDS], "fga": t["14"]}
    return {w: found for w, found in weeks.items() if len(found) == len(teams)}


def moves(topics, names):
    """Adds, drops and trades, newest first, in yahoo.js's shape: a trade is one entry per side, listing who that team received."""
    out = []
    for topic in topics:
        when = datetime.fromtimestamp(topic["date"] / 1000, TZ)
        when = f"{when:%b} {when.day}, {when:%I:%M %p}".replace(", 0", ", ").lower().capitalize()
        got = {}
        for m in topic.get("messages", []):
            kind, who = m.get("messageTypeId"), {"id": str(m.get("targetId")), "name": names.get(str(m.get("targetId")), "?")}
            if kind == 244:
                got.setdefault(m["to"], []).append(who)
            elif kind in (178, 180):
                out.append({"type": "add", "team": m["to"], "when": when, "players": [who]})
            elif kind in (179, 181, 239):
                out.append({"type": "drop", "team": m["for"] if kind == 239 else m["to"], "when": when, "players": [who]})
        if len(got) == 2:
            out += [{"type": "trade", "team": team, "when": when, "players": players} for team, players in got.items()]
    return out


def adds_line(settings, team, current, days):
    rules = settings.get("acquisitionSettings") or {}
    limit = rules.get("matchupAcquisitionLimit", -1)
    used = int((team.get("transactionCounter") or {}).get("matchupAcquisitionTotals", {}).get(str(current), 0))
    if limit < 0:  # no limit: plan up to three more
        return f"You have used {used} of your {used + 3} player adds for this week (your league has no limit)"
    return f"You have used {used} of your {int(limit * (days if rules.get('matchupLimitPerScoringPeriod') else 1))} player adds for this week"


def read(cfg, cookie=""):
    """Everything yahoo.js, matchup.js and read_lineup return, from ESPN. The NBA schedule and box scores are added by the caller."""
    season = cfg["season"] + 1  # ESPN names a season by the year it ends
    url = f"{BASE}/{season}/segments/0/leagues/{cfg['league_id']}"
    league = get(url + "?view=" + "&view=".join(("mSettings", "mTeam", "mRoster", "mStatus", "mDraftDetail", "mMatchupScore", "mScoreboard")), cookie)

    settings = league["settings"]
    scoring = settings["scoringSettings"]
    items = {str(x["statId"]) for x in scoring["scoringItems"]}
    if not scoring["scoringType"].startswith("H2H") or items != set(CAT_IDS):
        raise SystemExit("This only works for 9-category head-to-head leagues (FG%, FT%, 3PM, PTS, REB, AST, STL, BLK, TO).")

    teams = {t["id"]: t.get("name") or f"{t.get('location', '')} {t.get('nickname', '')}".strip() for t in league["teams"]}
    me = next((t for t in league["teams"] if t["id"] == cfg["team_id"]), None)
    if not me:
        raise SystemExit(f"No team {cfg['team_id']} in this league. team_id is the teamId in your team page's address.")

    def players_of(flt):
        return get(url + "?view=kona_player_info", cookie, {"players": {**flt, "sortPercOwned": {"sortPriority": 1, "sortAsc": False}}})["players"]

    entries = players_of({"filterStatus": {"value": ["ONTEAM"]}, "limit": 600}) + players_of({"filterStatus": {"value": ["FREEAGENT", "WAIVERS"]}, "limit": 150})
    players = [player(e, season, teams) for e in entries]
    names = {p["id"]: p["name"] for p in players}

    # ---------- calendar ----------
    pro = get(f"{BASE}/{season}?view=proTeamSchedules_wl")["settings"]["proTeams"]
    games = {int(sp): g for t in pro for sp, g in (t.get("proGamesByScoringPeriod") or {}).items()}
    day_of = lambda g: datetime.fromtimestamp(g["date"] / 1000, TZ).date()
    calendar = week_dates({day_of(g) for gs in games.values() for g in gs})
    current = league["status"]["currentMatchupPeriod"]
    weeks_in = settings["scheduleSettings"]["matchupPeriods"].get(str(current), [current])
    start, end = calendar[min(weeks_in[0], len(calendar)) - 1][0], calendar[min(weeks_in[-1], len(calendar)) - 1][1]

    # ---------- your lineup today ----------
    today = datetime.now(TZ).date()
    opp = {}
    for gs in games.values():
        for g in gs:
            if day_of(g) == today:
                home, away = NBA.get(g["homeProTeamId"], ""), NBA.get(g["awayProTeamId"], "")
                opp[home], opp[away] = away, "@" + home
    by_id = {p["id"]: p for p in players}
    lineup = []
    for e in sorted(me["roster"]["entries"], key=lambda e: (e["lineupSlotId"] >= 12, e["lineupSlotId"])):
        p = by_id.get(str(e["playerId"])) or player({"player": e["playerPoolEntry"]["player"], "onTeamId": me["id"]}, season, teams)
        lineup.append({"slot": SLOT.get(e["lineupSlotId"], "BN"), "name": p["name"], "status": p["status"], "nba": p["nba"], "pos": p["pos"], "opp": opp.get(p["nba"], "")})
    slots = [SLOT[int(i)] for i, n in sorted(settings["rosterSettings"]["lineupSlotCounts"].items(), key=lambda x: int(x[0])) if int(i) <= 11 for _ in range(n)]

    # ---------- this week ----------
    schedule = league.get("schedule", [])
    matchup = None
    for m in schedule:
        if m.get("matchupPeriodId") == current and "away" in m and cfg["team_id"] in (m["home"]["teamId"], m["away"]["teamId"]):
            sides = {}
            for side in (m["home"], m["away"]):
                t = totals(side)
                if t.get("0") and "14" not in t:
                    raise SystemExit("ESPN didn't send this week's shot attempts, so the matchup can't be read.")
                sides[str(side["teamId"])] = {"score": (side.get("cumulativeScore") or {}).get("wins", 0), "totals": [t.get(i, 0) for i in STAT.values()]}
            matchup = {"week": current, "start": start.isoformat(), "end": end.isoformat(), "sides": sides}

    # ---------- history ----------
    picks = {str(x["playerId"]): x for x in (league.get("draftDetail") or {}).get("picks", [])}
    topics = get(url + "/communication/?view=kona_league_communication", cookie, {"topics": {
        "filterType": {"value": ["ACTIVITY_TRANSACTIONS"]}, "limit": 1000, "limitPerMessageSet": {"value": 25}, "offset": 0,
        "sortMessageDate": {"sortPriority": 1, "sortAsc": False},
        "filterIncludeMessageTypeIds": {"value": [178, 179, 180, 181, 239, 244]}}}).get("topics", [])
    unknown = sorted({str(m.get("targetId")) for t in topics for m in t.get("messages", [])} | set(picks) - set(names))
    unknown = [int(i) for i in unknown if i not in names and i.isdigit()]
    if unknown:  # drafted or dropped players who fell out of the two lists above
        names.update({str(e["player"]["id"]): e["player"]["fullName"] for e in players_of({"filterIds": {"value": unknown}, "limit": len(unknown)})})

    record = me.get("record", {}).get("overall")
    seed = me.get("playoffSeed")
    place = f"{seed}{'th' if 10 <= seed % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(seed % 10, 'th')}" if seed else ""
    status = [adds_line(settings, me, current, (end - start).days + 1)]
    if me.get("waiverRank"):
        status.append(f"Waiver Priority: {me['waiverRank']}")
    return {
        "players": players, "slots": slots, "lineup": lineup, "matchup": matchup, "status": status, "news": {},
        "record": [f"{record['wins']}-{record['losses']}-{record['ties']}", place] if record else None,
        "draft": {names[i]: {"team": teams.get(x["teamId"], ""), "pick": x["overallPickNumber"]} for i, x in picks.items() if i in names},
        "moves": moves(topics, names), "weeks": finished_weeks(schedule, current, teams),
    }

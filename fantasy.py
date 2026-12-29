"""Fantasy basketball helper for Yahoo and ESPN leagues. Run `login` once, then `sync` before anything else."""
import argparse
import contextlib
import io
import json
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import ai
import browser
import dashboard
import pregame
import scorecard
from model import CATS, League, key
from scout import scout
from week import this_week

sys.stdout.reconfigure(encoding="utf-8")
CFG = dashboard.config()


def load():
    if not browser.DATA.exists():
        raise SystemExit("No data yet. Run: python fantasy.py sync")
    data = json.loads(browser.DATA.read_text("utf-8"))
    print(f"(data from {data['synced']})")
    return League(data, CFG)


def names(ps):
    return " + ".join(p["name"] + (f" ({p['status']})" if p["status"] else "") for p in ps)


def cats(d):
    return "  ".join(f"{c} {100 * x:+.0f}" for c, x in zip(CATS, d))


def show_team(lg):
    print("\n".join(lg.status))
    base = (lg.base["A", lg.me] + lg.base["B", lg.me]) / 2
    print(f"\n## Your team: {base.sum():.2f} of 9 categories a week")
    print("win chance vs the average opponent:  " + "  ".join(f"{c} {100 * x:.0f}" for c, x in zip(CATS, base)))
    for p in sorted(lg.rosters[lg.me], key=lambda p: sum(p["rank"].values())):
        print(f"  {p['name']:<22} {p['status']:<3} rank A{p['rank']['A']:<4} B{p['rank']['B']:<4} {'KEEP' if p['locked'] else ''}")


def show_week(lg, data):
    week = this_week(lg, data)
    if not week:
        print("\n## This week\nNo matchup data.")
        return
    r, name = week.report(), lambda i: week.players[i]["name"]
    print(f"\n## This week: matchup {r['week']} against {lg.teams[r['opp']]}, {r['start']} to {r['end']}")
    print(f"score now {r['me']['score']:.0f}-{r['them']['score']:.0f} | expected final {r['cats'].sum():.1f} of 9 categories | chance to win 5 or more {100 * r['win']:.0f}%")
    print(f"games left that fit in the lineup: you {r['me']['games'][1]}, them {r['them']['games'][1]} | adds left {r['adds']}")
    print("win chance this week:  " + "  ".join(f"{c} {100 * x:.0f}" for c, x in zip(CATS, r["cats"])))
    print("Best use of your adds (categories this week, then change per week for the rest of the season):")
    for x in r["plan"]:
        print(f"{x['gain']:+.2f} / {x['season']:+.2f}  in the lineup by {x['day']}: drop {name(x['drop'])} -> add {name(x['add'])} ({x['games']} games left)\n       {cats(x['cats'])}")
    if r["plan"]:
        print(f"With {'that' if len(r['plan']) == 1 else 'all of them'}: {r['cats_after'].sum():.1f} categories, chance to win {100 * r['win_after']:.0f}%")
    else:
        print("None is worth it. Keep them for injuries.")


def show_waivers(lg):
    print("\n## Waiver moves for the rest of the season (categories gained per week, then change in win chance per category)")
    for r in lg.waivers():
        print(f"{r['gain']:+.2f}  drop {names(r['give'])} -> add {names(r['get'])}\n       {cats(r['cats'])}")


def show_trades(lg):
    print("\n## Trades (a 2-for-1 includes the free agent you would add, so compare it with the best waiver move)")
    for r in lg.trade_search():
        chance = "good" if r["accept"] > 0.75 else "medium" if r["accept"] > 0.55 else "low"
        fill = f", then add {names(r['fill'])}" if r["fill"] else ""
        print(f"{r['gain']:+.2f}  {names(r['give'])} -> {names(r['get'])} [{lg.teams[r['team']]}]{fill}")
        print(f"       chance {chance} | value they get / give {r['fairness']:.2f} | their change {r['them']:+.2f}")
        print(f"       {cats(r['cats'])}")
        for p in r["get"]:
            print(f"       {p['name']}: {'; '.join(p['why']) or 'no obvious reason to sell'}")


def show_player(lg, name):
    p = lg.find(name)
    print(f"{p['name']} {p['nba']} {p['pos']} {p['status']} | {p['owner']} | rank A{p['rank']['A']} B{p['rank']['B']} | other managers see ~{p['seen']:.0f}")
    for label, table in zip(("this year", "last year"), lg.advanced):
        r = table.get(key(p["name"]))
        if r:
            print(f"  {label}: " + "  ".join(f"{k} {r.get(s)}" for k, s in (
                ("usage", "usg_pct"), ("TS", "ts_pct"), ("AST%", "ast_pct"), ("TOV%", "tov_pct"), ("STL%", "stl_pct"), ("BLK%", "blk_pct"))))


def check(lg, give, get):
    give, get = ([lg.find(n) for n in x.split(",")] for x in (give, get))
    try:
        r = lg.check(give, get)
    except ValueError as e:
        raise SystemExit(str(e))
    them = f" | them {r['them']:+.2f} | value they get / give {r['fairness']:.2f}" if r["team"] else ""
    print(f"you {r['gain']:+.2f} (models {r['by_model'][0]:+.2f} / {r['by_model'][1]:+.2f}){them}\n  {cats(r['cats'])}")
    if r["fill"]:
        print(f"  assumes you then add {names(r['fill'])}")
    for w in r["warnings"]:
        print(f"  WARNING: {w}")


def show_lineup(rows):
    for p in rows:
        print(f"{p['slot']:<5} {p['name']:<24} {p['opp'] or '-'}")
    print("\nBenched with a game today: " + (", ".join(p["name"] for p in rows if p["slot"] == "BN" and p["opp"]) or "nobody"))
    print("Starting without a game: " + (", ".join(p["name"] for p in rows if p["slot"] not in ("BN", "IL", "IL+") and not p["opp"]) or "nobody"))


def sync():
    data = browser.sync(CFG)
    lg = League(data, CFG)
    dashboard.save(lg, data, dashboard.last_written())
    return data, lg


def show_scout(lg, data):
    for t, e in sorted(scout(lg, data).items(), key=lambda x: -x[1]["deserved"]):
        print(f"\n## {lg.teams[t]}: {e['actual']:.1f} categories won, {e['deserved']:.1f} deserved")
        for heading, notes in e["notes"].items():
            print(f"{heading}: {' '.join(notes)}")


def write_up(lg, data, report, today):
    """The AI's to-do list and one line of advice per player. The numbers still get saved if the AI fails."""
    def news(p):
        n = data["news"].get(p["id"])
        return f"{n['when']}: {n['headline']}. {n['advice']}" if n else ""

    out = {"date": today, "cost": 0.0, "takes": {}}
    try:
        mine = "\n".join(f"{p['name']}: {news(p)}" for p in lg.rosters[lg.me] if news(p))
        out["summary"], cost = ai.todo(today, report, mine)
        out["cost"] += cost
        worth = [p for p in lg.players if p["owner_id"]] + lg.free[:40]
        worth.sort(key=lambda p: (p["owner_id"] != lg.me, -sum(p["z"].values())))  # if the cap bites, it drops the least useful
        lines = []
        for p in worth:
            owner = "mine" + ", untouchable" * p["locked"] if p["owner_id"] == lg.me else p["owner"] if p["owner_id"] else "free"
            facts = " ".join(dashboard.facts(lg, p, lg.value(p))[:4])
            lines.append(f"{p['id']} | {p['name']} | {owner} | {facts} | {news(p)[:260]}".replace("\n", " "))
        out["takes"], cost = ai.takes(lines)
        out["cost"] += cost
    except RuntimeError as e:
        out.setdefault("summary", f"_The AI summary failed ({e}). The numbers are below._")
        print(f"AI advice failed: {e}", file=sys.stderr)
    return out


def daily(saved):
    """Sync (or use the saved data), work out today's moves, have the AI write them up, save the dashboard and reports/<date>.md. Changes nothing in your league."""
    if saved:
        data = json.loads(browser.DATA.read_text("utf-8"))
        lg = League(data, CFG)
    else:
        data, lg = sync()
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        print("## Lineup")
        show_lineup(data["lineup"])
        show_week(lg, data)
        show_team(lg)
        show_waivers(lg)
        show_trades(lg)
    today = datetime.now(ZoneInfo("America/Toronto")).date().isoformat()
    log = scorecard.update(lg, data, scorecard.load(), this_week(lg, data), lg.waivers(), lg.trade_search())
    dashboard.write(scorecard.LOG, log)
    dashboard.write(browser.ROOT / "reports" / "scorecard.json", log)  # committed with the report, so the history has a backup
    written = write_up(lg, data, out.getvalue(), today)
    dashboard.save(lg, data, written)
    path = browser.ROOT / "reports" / f"{today}.md"
    path.write_text(f"# {today}\n\n{written['summary']}\n\n_AI cost: ${written['cost']:.4f}_\n\n"
                    f"<details><summary>Full numbers</summary>\n\n```\n{out.getvalue()}```\n</details>\n", "utf-8")
    print(written["summary"])


def check_lineup(force):
    """Prints lineup problems when one of your players tips off soon, and refreshes the score. Prints nothing when all is well."""
    data = json.loads(browser.DATA.read_text("utf-8"))
    now, m = datetime.now(ZoneInfo("America/Toronto")), data.get("matchup")
    mine = [p for p in data["players"] if p["owner_id"] == CFG["team_id"]]
    if not force and not (m and pregame.due(mine, m["games"], now)):
        return
    data["lineup"], adds, fresh = browser.glance(CFG)
    data["status"] = [adds if adds and "player adds" in s else s for s in data["status"]]
    data["matchup"] = m = fresh or m
    if not m:
        raise SystemExit("This week's matchup or the NBA schedule couldn't be read, so the lineup wasn't checked.")
    status = {key(p["name"]): p["status"] for p in data["lineup"]}
    for p in mine:
        p["status"] = status.get(key(p["name"]), p["status"])
    dashboard.write(browser.DATA, data)
    for line in pregame.problems(data["lineup"], m["games"], now.date().isoformat(), now, data.get("slots", CFG["slots"])):
        print(line)
    lg = League(data, CFG)
    dashboard.save(lg, data, dashboard.last_written())


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("login", help="sign in to Yahoo or ESPN in a Chrome window").add_argument("--server", help="also copy the session there, user@host:folder")
    sub.add_parser("daily", help="sync and write today's report").add_argument("--saved", action="store_true", help="write it again from the saved data, without your league site")
    sub.add_parser("sync", help="download the league and Basketball-Reference stats")
    sub.add_parser("report", help="team, waiver moves and trades")
    sub.add_parser("scout", help="every team's strengths, weaknesses and habits so far")
    sub.add_parser("rebuild", help="rebuild the dashboard from saved data, without your league site or the AI")
    sub.add_parser("week", help="this week's matchup and the best use of your adds")
    sub.add_parser("waivers")
    sub.add_parser("trades")
    sub.add_parser("lineup", help="show today's lineup").add_argument("--apply", action="store_true", help="press Start Active Players first (Yahoo only)")
    sub.add_parser("pregame", help="lineup problems, if one of your players tips off soon").add_argument("--force", action="store_true", help="check whatever the time")
    w = sub.add_parser("web", help="serve the dashboard")
    w.add_argument("--host", default="127.0.0.1")
    w.add_argument("--port", type=int, default=8098)
    c = sub.add_parser("check", help="evaluate one trade offer or one add/drop")
    c.add_argument("--give", required=True, help="comma-separated names")
    c.add_argument("--get", required=True, help="comma-separated names")
    sub.add_parser("player", help="advanced stats, this year and last").add_argument("name")
    a = ap.parse_args()

    if a.cmd == "login":
        browser.login(CFG, a.server)
    elif a.cmd == "daily":
        daily(a.saved)
    elif a.cmd == "sync":
        print(f"saved {len(sync()[0]['players'])} players")
    elif a.cmd == "lineup":
        show_lineup(browser.lineup(CFG, a.apply))
    elif a.cmd == "pregame":
        check_lineup(a.force)
    elif a.cmd == "web":
        dashboard.serve(a.host, a.port)
    elif a.cmd == "check":
        check(load(), a.give, a.get)
    elif a.cmd == "player":
        show_player(load(), a.name)
    elif a.cmd in ("scout", "week", "rebuild"):
        lg = load()
        data = json.loads(browser.DATA.read_text("utf-8"))
        show_scout(lg, data) if a.cmd == "scout" else show_week(lg, data) if a.cmd == "week" else dashboard.save(lg, data, dashboard.last_written())
    else:
        lg = load()
        if a.cmd == "report":
            show_team(lg)
        if a.cmd in ("report", "waivers"):
            show_waivers(lg)
        if a.cmd in ("report", "trades"):
            show_trades(lg)


if __name__ == "__main__":
    main()

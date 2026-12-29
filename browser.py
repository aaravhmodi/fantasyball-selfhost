"""Everything that touches a web page. The user signs in to Yahoo or ESPN by hand; only that site's cookies are kept."""
import json
import os
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from playwright.sync_api import sync_playwright

import espn
import nba
from model import key, news_time

ROOT = Path(__file__).parent
PROFILE = ROOT / ".profile"
SESSION = ROOT / "data" / "session.json"  # sign-in cookies: as good as a password, never commit it
DATA = ROOT / "data" / "league.json"
CHROME = ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" if sys.platform == "darwin"
          else r"C:\Program Files\Google\Chrome\Application\chrome.exe")
# Your own computer uses installed Chrome; the server uses Playwright's own Chromium.
CHANNEL = "chrome" if os.name == "nt" or sys.platform == "darwin" else None
YAHOO = "https://basketball.fantasysports.yahoo.com/nba"


def on_espn(cfg):
    return cfg.get("platform", "yahoo") == "espn"


def espn_cookie():
    """The saved ESPN sign-in as a Cookie header. Public leagues don't need one."""
    if not SESSION.exists():
        return ""
    return "; ".join(f"{c['name']}={c['value']}" for c in json.loads(SESSION.read_text("utf-8"))["cookies"] if c["domain"].endswith("espn.com"))


def login(cfg, server):
    """Opens ordinary Chrome for the user to sign in, then saves the site's cookies (and copies them to the server)."""
    espn_league = on_espn(cfg)
    site = "ESPN" if espn_league else "Yahoo"
    url = (f"https://fantasy.espn.com/basketball/team?leagueId={cfg['league_id']}&teamId={cfg['team_id']}" if espn_league
           else f"{YAHOO}/{cfg['league_id']}/{cfg['team_id']}")
    print(f"Sign in to {site} in the window that opens, then close that window.")
    subprocess.run([CHROME, f"--user-data-dir={PROFILE}", "--no-first-run", url])
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(str(PROFILE), channel=CHANNEL, headless=True)
        if espn_league:
            save_session(ctx, ".espn.com", ("espn_s2", "SWID"))
        else:
            open_team(ctx.new_page(), cfg)
            save_session(ctx)
        ctx.close()
    if espn_league:
        if "espn_s2" not in espn_cookie():
            raise SystemExit("ESPN didn't leave a sign-in cookie. Run login again and sign in before closing the window.")
        espn.read(cfg, espn_cookie())  # fails here, not tomorrow, if the account can't see the league
    print("Signed in.")
    if server:
        host, folder = server.split(":", 1)
        subprocess.run(["scp", "-q", str(SESSION), f"{server}/data/session.json"], check=True)
        subprocess.run(["ssh", host, f"chmod 600 {folder}/data/session.json"], check=True)
        print(f"Copied the {site} session to {server}")


def save_session(ctx, site=".yahoo.com", names=None):
    cookies = [c for c in ctx.cookies() if ("." + c["domain"].lstrip(".")).endswith(site) and (not names or c["name"] in names)]
    SESSION.parent.mkdir(parents=True, exist_ok=True)
    SESSION.touch(mode=0o600)
    SESSION.write_text(json.dumps({"cookies": cookies, "origins": []}), "utf-8")


@contextmanager
def chrome_page(cfg):
    """A page already on your team, signed in. Yahoo's refreshed cookies are saved afterwards."""
    if not SESSION.exists():
        raise SystemExit("Not signed in to Yahoo. Run: python fantasy.py login")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=CHANNEL, headless=True)
        try:
            ctx = browser.new_context(storage_state=str(SESSION))
            page = ctx.new_page()
            open_team(page, cfg)
            yield page
            save_session(ctx)
        finally:
            browser.close()


def open_team(page, cfg):
    res = page.goto(f"{YAHOO}/{cfg['league_id']}/{cfg['team_id']}", wait_until="domcontentloaded")
    if res.status in (429, 999):
        raise SystemExit("Yahoo is refusing requests for now because there were too many. Wait an hour or more, then try again.")
    if not page.locator("#statTable0").count():
        raise SystemExit("Could not open your team page. Sign in again with: python fantasy.py login")


def fetch_bbref(page, season):
    year = season + 1  # Basketball-Reference names a season by the year it ends
    out = {}
    for kind, back in (("per_game", 0), ("per_game", 1), ("per_game", 2), ("advanced", 0), ("advanced", 1), ("totals", 0)):
        page.goto(f"https://www.basketball-reference.com/leagues/NBA_{year - back}_{kind}.html", wait_until="domcontentloaded")
        out[f"{kind}_{back}"] = page.evaluate((ROOT / "bbref.js").read_text("utf-8"))
    return out


def read_yahoo(cfg, old):
    with chrome_page(cfg) as page:
        lineup_now = read_lineup(page)
        data = page.evaluate((ROOT / "yahoo.js").read_text("utf-8"), {**cfg, "known": {k: old.get(k) for k in ("draft", "moves", "all_moves", "weeks")}})
        data["lineup"] = lineup_now
        data["matchup"] = read_matchup(page, cfg)
        data["bbref"] = fetch_bbref(page, cfg["season"])
    return data


def read_espn(cfg):
    data = espn.read(cfg, espn_cookie())
    data["matchup"] = with_schedule(data["matchup"])
    with sync_playwright() as pw:  # Basketball-Reference still wants a real browser
        browser = pw.chromium.launch(channel=CHANNEL, headless=True)
        try:
            data["bbref"] = fetch_bbref(browser.new_page(), cfg["season"])
        finally:
            browser.close()
    return data


def sync(cfg):
    old = json.loads(DATA.read_text("utf-8")) if DATA.exists() else {}
    data = read_espn(cfg) if on_espn(cfg) else read_yahoo(cfg, old)
    try:
        data["games"] = nba.gamelogs([(p["id"], p["name"], p["nba"]) for p in data["players"] if p["owner_id"] == cfg["team_id"]], key)
    except (OSError, ValueError, KeyError) as e:  # the rest of the sync doesn't need game logs
        print(f"No game logs from ESPN today: {e!r}", file=sys.stderr)
        data["games"] = old.get("games", {})
    if not any(p["owner_id"] == cfg["team_id"] for p in data["players"]):
        raise SystemExit("Your roster came back empty. Check league_id and team_id in config.json; if they are right, the site's layout may have changed. Nothing saved.")
    now = datetime.now(ZoneInfo("America/Toronto"))
    for n in data["news"].values():
        n["when"] = news_time(n["when"], now)
    data["news"] = {**old.get("news", {}), **data["news"]}  # keep older news for players Yahoo returned none for today
    data["synced"] = now.isoformat(timespec="minutes")
    DATA.parent.mkdir(parents=True, exist_ok=True)
    DATA.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
    return data


def read_matchup(page, cfg):
    """This week's running totals from Yahoo, plus every NBA game in the matchup and injury return dates from ESPN."""
    return with_schedule(page.evaluate((ROOT / "matchup.js").read_text("utf-8"), cfg))


def with_schedule(m):
    if m:
        try:
            m["read"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            m["games"], m["returns"] = nba.games(m["start"], m["end"]), nba.returns()
        except (OSError, ValueError, KeyError) as e:  # the rest of the report doesn't need ESPN
            print(f"No schedule from ESPN today: {e!r}", file=sys.stderr)
            return None
    return m


def read_lineup(page):
    return page.evaluate(
        """() => [...document.querySelectorAll('#statTable0 tr')].filter(r => r.querySelector('a.name')).map(r => ({
            slot: r.cells[0].textContent.trim(), name: r.querySelector('a.name').textContent.trim(),
            status: (r.querySelector('.ysf-player-status')?.textContent || '').trim(),
            nba: (r.textContent.match(/([A-Z]{2,3}) - (?:PG|SG|SF|PF|C)/) || [])[1] || '', pos: (r.textContent.match(/[A-Z]{2,3} - ((?:PG|SG|SF|PF|C)(?:,(?:PG|SG|SF|PF|C))*)/) || [])[1] || '',
            opp: r.querySelector('a.name').closest('td').nextElementSibling.textContent.trim()}))"""
    )


def glance(cfg):
    """Your lineup now, adds used, and the running matchup totals."""
    if on_espn(cfg):
        data = espn.read(cfg, espn_cookie())
        return data["lineup"], data["status"][0], with_schedule(data["matchup"])
    with chrome_page(cfg) as page:
        adds = page.evaluate("() => (document.body.textContent.replace(/\\s+/g, ' ').match(/You have used \\d+ of your \\d+ player adds[^.]*/) || [''])[0]")
        return read_lineup(page), adds, read_matchup(page, cfg)


def lineup(cfg, apply):
    """Reads today's lineup; with apply, presses Yahoo's own Start Active Players button first."""
    if on_espn(cfg):
        if apply:
            raise SystemExit("--apply only works on Yahoo. Set your lineup on ESPN.")
        return espn.read(cfg, espn_cookie())["lineup"]
    with chrome_page(cfg) as page:
        if apply:
            page.locator("button.start-active-players").click()
            page.wait_for_timeout(4000)
            open_team(page, cfg)  # reload: report what Yahoo saved, not what the page shows
        return read_lineup(page)

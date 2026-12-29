<div align="center">

<img src="docs/logo.svg" width="76" alt="">

# Fantasyball

**A morning to-do list for your fantasy basketball team.**

It reads your Yahoo or ESPN league (9-category, head-to-head) and works out which moves win more categories.<br>It never adds, drops or trades on its own.

![Python 3.11+](https://img.shields.io/badge/Python_3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![Playwright](https://img.shields.io/badge/Playwright-2EAD33?style=flat-square&logo=playwright&logoColor=white)
![Docker Compose](https://img.shields.io/badge/Docker_Compose-2496ED?style=flat-square&logo=docker&logoColor=white)
![OpenAI: about half a cent a day](https://img.shields.io/badge/OpenAI%3A_about_half_a_cent_a_day-412991?style=flat-square)
![Yahoo and ESPN](https://img.shields.io/badge/Yahoo_%2B_ESPN-you_make_the_moves-6001D2?style=flat-square)
![License: MIT](https://img.shields.io/badge/license-MIT-green?style=flat-square)

[What it does](#what-it-does) · [Set it up](#set-it-up) · [Keep it up to date](#keep-it-up-to-date) · [Commands](#commands) · [Limits](#limits)

<img src="docs/demo.webp" width="880" alt="Demo video of fantasyball">

<p><a href="docs/demo.mp4?raw=true">Download the 46-second demo as MP4</a></p>

<sub>The video and screenshots are from my real league.</sub>

</div>

## What it does

Every morning it reads rosters, free agents, projections and trade history from your league, adds shooting and role stats from Basketball-Reference, and tells you what to do.

<table>
<tr>
<td width="50%" valign="top">

**This week**

Your chance in every category from the live score, the NBA schedule and injuries, and the best use of your adds.

<img src="docs/week.png" alt="Category-by-category win chances for this week's matchup">

</td>
<td width="50%" valign="top">

**My team**

What each player adds in every category. Mark players untouchable and they are left out of every trade and drop.

<img src="docs/team.png" alt="Table of players and their value per category">

</td>
</tr>
<tr>
<td width="50%" valign="top">

**Value map**

How much each player would help you, and over how many categories.

<img src="docs/map.png" alt="Scatter plot of player value">

</td>
<td width="50%" valign="top">

**Trades and advice**

Realistic trades where the other manager gets fair value, a checker for any offer, and a short written to-do list. Every suggestion is graded later.

<img src="docs/trades.png" alt="Suggested trades and waiver moves, with the effect on each category">

</td>
</tr>
</table>

**League**

Where every team is strong and weak, so you know who to trade with.

<img src="docs/league.png" width="880" alt="Every team's chance to win each category">

## Set it up

You need [`uv`](https://docs.astral.sh/uv/), Google Chrome and an OpenAI key (for the written advice).

**1. Get the code and describe your team.**

```sh
git clone https://github.com/aaravhmodi/fantasyball-selfhost && cd fantasyball-selfhost
```

In `config.json`, set `platform`, `league_id` and `team_id`. The two numbers are in your team page's address:

| `platform` | Team page address | `slots` |
|---|---|---|
| `yahoo` | `basketball.fantasysports.yahoo.com/nba/<league_id>/<team_id>` | make it match your league's lineup |
| `espn` | `fantasy.espn.com/basketball/team?leagueId=<league_id>&teamId=<team_id>` | read from your league |

`season` is the year the NBA season starts. List players you never want traded in `untouchable`.

**2. Install, sign in and read your league.** Windows paths shown; on macOS or Linux use `.venv/bin/python`.

```sh
uv venv --python 3.11 .venv
uv pip install --python .venv/Scripts/python.exe -r requirements.txt
.venv/Scripts/python.exe fantasy.py login   # opens Chrome: sign in to Yahoo or ESPN yourself
.venv/Scripts/python.exe fantasy.py sync
```

A public ESPN league can skip `login`.

**3. Look at the results.**

```sh
.venv/Scripts/python.exe fantasy.py report
.venv/Scripts/python.exe fantasy.py rebuild && .venv/Scripts/python.exe fantasy.py web   # http://127.0.0.1:8098
```

## Keep it up to date

Pick one. Most people want the first.

### Option A: on your own computer, when you feel like it

No server, Docker or schedule. Do the [setup](#set-it-up) once, then whenever you want fresh numbers, run these from the project folder.

**Windows (PowerShell)**

```powershell
$env:OPENAI_API_KEY = "sk-..."                 # for the written advice; once per terminal
.venv\Scripts\python.exe fantasy.py daily      # reads your league and works out today's moves
.venv\Scripts\python.exe fantasy.py web        # open http://127.0.0.1:8098, Ctrl+C to stop
```

**macOS or Linux** (needs Google Chrome on macOS)

```sh
export OPENAI_API_KEY=sk-...
.venv/bin/python fantasy.py daily
.venv/bin/python fantasy.py web
```

- Without a key everything still works, except the written to-do list.
- If it says you are not signed in, or your ESPN league is private, run `fantasy.py login` again.
- Close to tip-off, `fantasy.py pregame --force` checks for a starter who is out or benched.
- For the latest code: `git pull --autostash`, which keeps your `config.json` edits.

Nothing runs or alerts you unless you run it.

### Option B: on a Linux server, automatically every morning

With Docker, so the list is ready each day.

```sh
# on the server
git clone https://github.com/aaravhmodi/fantasyball-selfhost ~/projects/fantasyball && cd ~/projects/fantasyball
cp .env.example .env        # OpenAI key; optional BIND_IP and NOTIFY_CMD
nano config.json            # as in step 1
docker compose up -d --build

# on your own computer: sign in and copy the session to the server
.venv/Scripts/python.exe fantasy.py login --server you@yourserver:projects/fantasyball

# back on the server: first run, then schedule it
bash server/run-daily.sh
mkdir -p ~/.config/systemd/user && cp server/*.service server/*.timer ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now fantasyball.timer fantasyball-pregame.timer
```

`run-daily.sh` writes the daily report; `run-pregame.sh` warns you if a player about to play is out or benched. Set `NOTIFY_CMD` to a script of yours to get both on your phone. Run `login --server` again when the site signs you out, and rebuild after editing `config.json`. The dashboard has no password, so keep it on localhost or a private address.

## Commands

| Command | What it does |
|---|---|
| `report` | Team strengths, waiver moves and trades |
| `week` | This week's matchup and the best use of your adds |
| `waivers`, `trades` | Just that part |
| `scout` | Every team's strengths, weaknesses and habits so far |
| `rebuild` | Rebuilds the dashboard from saved data, without Yahoo or the AI |
| `check --give "A,B" --get "C"` | Scores one trade offer or add/drop |
| `player "Name"` | Usage, shooting and role, this year and last |
| `lineup` | Today's lineup and who is benched with a game |
| `pregame --force` | Refreshes the score and lists lineup problems now |
| `lineup --apply` | Presses Yahoo's Start Active Players button first (Yahoo only) |
| `web` | Serves the dashboard at http://127.0.0.1:8098 |
| `daily` | What the server runs: sync, AI advice, dashboard, then `reports/<date>.md` |

## Dashboard tabs

`fantasy.py web`, or the Docker service below, on http://127.0.0.1:8098.

- **Today:** the to-do list, category strengths, best waiver moves and lineup
- **This week:** the matchup so far, expected finish and win chance per category, the best adds and the day to make them, and a game calendar
- **My team:** what each player adds in every category, and who is untouchable. Untouchable players are left out of every trade, offer and drop
- **Trades and moves:** suggested trades with or without my assists rule, and a checker for any trade or add/drop
- **Players:** everyone's stats, value, best category, notes, news and advice, with filters
- **Advanced:** usage, efficiency, passing, defense and impact for everyone, with shooting luck and role changes from last year
- **Value map:** how much each player helps, and over how many categories. It can show only players you could realistically get, with what each might take
- **League:** every team's strengths this season, over the last three weeks and from here on, filterable by category with weekly trends and records. Also week-by-week results, and a scouting report per team: habits, trades, draft, and how to beat them
- **Game scores:** every game my players have played, valued in categories and scored against all games and the player's own average
- **Scorecard:** how the suggestions and forecasts turned out
- **How it works:** how every part of the agent works, in plain words

Every heading and column that needs explaining has an info icon to hover over or tap. On a phone, wide tables turn into cards and tapping a label explains it.

## How it works

```mermaid
flowchart LR
  Y[Yahoo or ESPN, your league] --> D[(data/)]
  BR[Basketball-Reference] --> D
  D --> M[Model<br/>category win chances]
  M --> O[OpenAI<br/>writes the advice]
  M --> W[Dashboard]
  O --> W
  O --> N([To-do list on your phone])
```

Each move has to help under two separate projections, one of which strips out shooting luck. Only the sign-in cookies for Yahoo or ESPN are saved, in `data/session.json`, which Git ignores, as it does `reports/`. Yahoo no longer gives new apps access to its fantasy API, so it is read through a browser; ESPN is read through its unofficial API. **Check Yahoo's or ESPN's and Basketball-Reference's terms before running it: they are read by automation.**

## Limits

- Week-to-week swings are estimated, not measured, so trust the order of the moves more than the decimals.
- The chance that a manager accepts a trade is a guess.
- News comes from Yahoo's player notes, so ESPN leagues get injury tags but no news. The daily job doesn't search the web.
- ESPN support is new and has only been tested on a made-up league with real player stats. If something looks off, open an issue.
- ESPN can change its unofficial API at any time.

<div align="center">

<img src="docs/logo.svg" width="76" alt="">

# Fantasyball

**A morning to-do list for your fantasy basketball team.**

It reads your Yahoo league (9-category, head-to-head) and works out which moves win more categories.<br>It never adds, drops or trades on its own.

![Python 3.11+](https://img.shields.io/badge/Python_3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![Playwright](https://img.shields.io/badge/Playwright-2EAD33?style=flat-square&logo=playwright&logoColor=white)
![Docker Compose](https://img.shields.io/badge/Docker_Compose-2496ED?style=flat-square&logo=docker&logoColor=white)
![OpenAI: about half a cent a day](https://img.shields.io/badge/OpenAI%3A_about_half_a_cent_a_day-412991?style=flat-square)
![Yahoo: you make the moves](https://img.shields.io/badge/Yahoo%3A_you_make_the_moves-6001D2?style=flat-square)
![License: MIT](https://img.shields.io/badge/license-MIT-green?style=flat-square)

[What it does](#what-it-does) · [Set it up](#set-it-up) · [Keep it up to date](#keep-it-up-to-date) · [Commands](#commands) · [Limits](#limits)

<img src="docs/demo.webp" width="880" alt="Demo video of fantasyball">

<p><a href="docs/demo.mp4?raw=true">Download the 46-second demo as MP4</a></p>

<sub>The video and screenshots are from my real league.</sub>

</div>

## What it does

Every morning it reads rosters, free agents, projections and trade history from Yahoo, adds shooting and role stats from Basketball-Reference, and tells you what to do.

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

In `config.json`, set `league_id` and `team_id`, the two numbers in your team's address (`basketball.fantasysports.yahoo.com/nba/<league_id>/<team_id>`). List players you never want traded in `untouchable`, and make `slots` match your league's lineup.

**2. Install, sign in and read your league.** Windows paths shown; on macOS or Linux use `.venv/bin/python`.

```sh
uv venv --python 3.11 .venv
uv pip install --python .venv/Scripts/python.exe -r requirements.txt
.venv/Scripts/python.exe fantasy.py login   # opens Chrome: sign in to Yahoo yourself
.venv/Scripts/python.exe fantasy.py sync
```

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
.venv\Scripts\python.exe fantasy.py daily      # reads Yahoo and works out today's moves
.venv\Scripts\python.exe fantasy.py web        # open http://127.0.0.1:8098, Ctrl+C to stop
```

**macOS or Linux** (needs Google Chrome on macOS)

```sh
export OPENAI_API_KEY=sk-...
.venv/bin/python fantasy.py daily
.venv/bin/python fantasy.py web
```

- Without a key everything still works, except the written to-do list.
- If it says you are not signed in to Yahoo, run `fantasy.py login` again.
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

# on your own computer: sign in to Yahoo and copy the session to the server
.venv/Scripts/python.exe fantasy.py login --server you@yourserver:projects/fantasyball

# back on the server: first run, then schedule it
bash server/run-daily.sh
mkdir -p ~/.config/systemd/user && cp server/*.service server/*.timer ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now fantasyball.timer fantasyball-pregame.timer
```

`run-daily.sh` writes the daily report; `run-pregame.sh` warns you if a player about to play is out or benched. Set `NOTIFY_CMD` to a script of yours to get both on your phone. Run `login --server` again when Yahoo signs you out, and rebuild after editing `config.json`. The dashboard has no password, so keep it on localhost or a private address.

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
| `lineup --apply` | Presses Yahoo's Start Active Players button first |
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
  Y[Yahoo, your signed-in session] --> D[(data/)]
  BR[Basketball-Reference] --> D
  D --> M[Model<br/>category win chances]
  M --> O[OpenAI<br/>writes the advice]
  M --> W[Dashboard]
  O --> W
  O --> N([To-do list on your phone])
```

Each move has to help under two separate projections, one of which strips out shooting luck. Only Yahoo's cookies are saved, in `data/session.json`, which Git ignores, as it does `reports/`. Yahoo no longer gives new apps access to its fantasy API, which is why this uses a browser. **Check Yahoo's and Basketball-Reference's terms before running it: both are read by automation.**

<!-- architecture-diagram -->
### Architecture diagram

```mermaid
flowchart TD

subgraph group_data_collection["Data collection"]
  node_chrome_session_scraper["Chrome session scraper<br/>[browser.py]"]
  node_league_and_stats_scrapers["League and stats scrapers<br/>[yahoo.js]"]
  node_local_data_store[("Local data store<br/>[dashboard.py]")]
end

subgraph group_model["Model"]
  node_category_win_model["Category win model<br/>[model.py]"]
  node_team_scouting_report["Team scouting report<br/>[scout.py]"]
  node_weekly_matchup_projection["Weekly matchup projection<br/>[week.py]"]
  node_trade_scorecard["Trade scorecard<br/>[scorecard.py]"]
end

subgraph group_daily_workflow["Daily workflow"]
  node_sync_and_report_cli["Sync and report CLI<br/>[fantasy.py]"]
  node_written_advice_generator["Written advice generator<br/>[ai.py]"]
end

subgraph group_dashboard["Dashboard"]
  node_dashboard_server["Dashboard server<br/>[dashboard.py]"]
  node_matchup_page["Matchup page<br/>[matchup.js]"]
end

node_fantasy_manager(("Fantasy manager"))
node_basketball_reference{{"Basketball-Reference"}}
node_openai{{"OpenAI"}}

node_fantasy_manager -->|"run daily report"| node_sync_and_report_cli
node_sync_and_report_cli -->|"sign in to Yahoo"| node_chrome_session_scraper
node_chrome_session_scraper -->|"fetch league data"| node_league_and_stats_scrapers
node_league_and_stats_scrapers -->|"save league snapshot"| node_local_data_store
node_basketball_reference -->|"fetch shooting stats"| node_league_and_stats_scrapers
node_sync_and_report_cli -->|"evaluate moves"| node_category_win_model
node_sync_and_report_cli -->|"project week"| node_weekly_matchup_projection
node_sync_and_report_cli -->|"write advice"| node_written_advice_generator
node_sync_and_report_cli -->|"serve dashboard"| node_dashboard_server
node_dashboard_server -->|"load saved data"| node_local_data_store
node_dashboard_server -->|"show this week"| node_weekly_matchup_projection
node_dashboard_server -->|"check trade"| node_trade_scorecard
node_dashboard_server -->|"render matchup"| node_matchup_page
node_written_advice_generator -->|"generate advice"| node_openai
node_weekly_matchup_projection -->|"score categories"| node_category_win_model
node_team_scouting_report -->|"uses"| node_category_win_model

click node_chrome_session_scraper "https://github.com/aaravhmodi/fantasyball-selfhost/blob/main/browser.py"
click node_league_and_stats_scrapers "https://github.com/aaravhmodi/fantasyball-selfhost/blob/main/yahoo.js"
click node_local_data_store "https://github.com/aaravhmodi/fantasyball-selfhost/blob/main/dashboard.py"
click node_category_win_model "https://github.com/aaravhmodi/fantasyball-selfhost/blob/main/model.py"
click node_team_scouting_report "https://github.com/aaravhmodi/fantasyball-selfhost/blob/main/scout.py"
click node_weekly_matchup_projection "https://github.com/aaravhmodi/fantasyball-selfhost/blob/main/week.py"
click node_trade_scorecard "https://github.com/aaravhmodi/fantasyball-selfhost/blob/main/scorecard.py"
click node_sync_and_report_cli "https://github.com/aaravhmodi/fantasyball-selfhost/blob/main/fantasy.py"
click node_written_advice_generator "https://github.com/aaravhmodi/fantasyball-selfhost/blob/main/ai.py"
click node_dashboard_server "https://github.com/aaravhmodi/fantasyball-selfhost/blob/main/dashboard.py"
click node_matchup_page "https://github.com/aaravhmodi/fantasyball-selfhost/blob/main/matchup.js"

classDef toneNeutral fill:#f8fafc,stroke:#334155,stroke-width:1.5px,color:#0f172a
classDef toneBlue fill:#dbeafe,stroke:#2563eb,stroke-width:1.5px,color:#172554
classDef toneAmber fill:#fef3c7,stroke:#d97706,stroke-width:1.5px,color:#78350f
classDef toneMint fill:#dcfce7,stroke:#16a34a,stroke-width:1.5px,color:#14532d
classDef toneRose fill:#ffe4e6,stroke:#e11d48,stroke-width:1.5px,color:#881337
classDef toneIndigo fill:#e0e7ff,stroke:#4f46e5,stroke-width:1.5px,color:#312e81
classDef toneTeal fill:#ccfbf1,stroke:#0f766e,stroke-width:1.5px,color:#134e4a
class node_chrome_session_scraper,node_league_and_stats_scrapers,node_local_data_store toneBlue
class node_category_win_model,node_team_scouting_report,node_weekly_matchup_projection,node_trade_scorecard toneAmber
class node_sync_and_report_cli,node_written_advice_generator toneMint
class node_dashboard_server,node_matchup_page toneRose
class node_fantasy_manager,node_basketball_reference,node_openai toneIndigo
```

## Limits

- Week-to-week swings are estimated, not measured, so trust the order of the moves more than the decimals.
- The chance that a manager accepts a trade is a guess.
- News comes from Yahoo's player notes. The daily job doesn't search the web.

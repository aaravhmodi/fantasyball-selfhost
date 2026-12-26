# fantasyball

An agent for your Yahoo fantasy basketball team (9-category, head-to-head). Every morning it reads the league, works out which moves would win more categories, and sends you a short to-do list. It never adds, drops or trades on its own.

![License: MIT](https://img.shields.io/badge/license-MIT-green?style=flat-square) ![Python](https://img.shields.io/badge/python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white)

![Dashboard with win chances by category and the best add](docs/fantasyball.png)

<sub>Made-up league and players.</sub>

## What it does

- **Reads the league:** rosters, free agents, projections, draft and trade history from Yahoo, plus shooting and role stats from Basketball-Reference.
- **Models each week:** it estimates the chance of winning each category against every team, with two separate projections. A move has to help in both. One of them strips out shooting luck.
- **Finds realistic trades:** it skips my stars and theirs, and looks for players who are slumping, hurt or buried on a bench. The other manager has to get fair value too.
- **Values every player:** how many extra categories a week they win for my team, and whether that comes from one category or many.
- **Plans this week:** it takes the live score, the real NBA schedule, 10 lineup spots and injury return dates, and works out my chance in every category. Then it picks the best use of my weekly adds, judged on this week plus the next three.
- **Checks itself:** every suggestion and weekly forecast is saved and graded later against what really happened.
- **Writes the advice:** two small OpenAI calls a day (`gpt-6-luna`, at most about half a cent a day, capped in `ai.py`). One writes the to-do list, the other one line of advice per player from the numbers and the latest news.

Daily reports are written to `reports/` (ignored by Git, since they describe your league).

## Dashboard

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

## Set it up

```sh
git clone https://github.com/aaravhmodi/fantasyball-selfhost && cd fantasyball-selfhost
```

1. Edit `config.json`: `league_id` and `team_id` are the two numbers in your team's address
   (`basketball.fantasysports.yahoo.com/nba/<league_id>/<team_id>`). List players you never want traded
   in `untouchable`. `slots` should match your league's lineup.
2. Install and sign in (Windows paths; on macOS or Linux use `.venv/bin/python`):

```
uv venv --python 3.11 .venv
uv pip install --python .venv/Scripts/python.exe -r requirements.txt
.venv/Scripts/python.exe fantasy.py login
.venv/Scripts/python.exe fantasy.py sync
```

`login` opens Chrome so you can sign in to Yahoo yourself. Only Yahoo's cookies are saved, in `data/session.json`, which is ignored by Git. Yahoo no longer gives new apps access to its fantasy API, which is why this uses a browser. Check Yahoo's and Basketball-Reference's terms before running it: both are read by automation.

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

## Run it on a server

```sh
git clone https://github.com/aaravhmodi/fantasyball-selfhost ~/projects/fantasyball && cd ~/projects/fantasyball
cp .env.example .env                 # OpenAI key, optional address and alert script
docker compose up -d --build         # the dashboard
.venv/Scripts/python.exe fantasy.py login --server you@yourserver:fantasyball   # run on your own computer
```

`server/run-daily.sh` runs the daily report and `server/run-pregame.sh` checks your lineup before games.
The systemd units in `server/` expect the folder at `~/projects/fantasyball`; edit them if yours differs,
copy them to `~/.config/systemd/user/` and enable the timers. Run `login --server` again when Yahoo signs you out.

## Limits

- Week-to-week swings are estimated, not measured, so trust the order of the moves more than the decimals.
- The chance that a manager accepts a trade is a guess.
- News comes from Yahoo's player notes. The daily job doesn't search the web.

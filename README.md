# nfl-advisor

Shared commands for the weekly NFL ratings operation. The adopted December 6, 2026 method is a ridge fit on margins capped at 24, with quarterback effects removed before the fit, a preseason win-total prior, a 1.5 home-edge prior shrunk with 48 pseudo-games, a situational cap of ±3, and a walk-forward totals shade from prior weeks only. `shaded_total = raw_total - shade`. Overall = offense + defense.

The published Tuesday, December 8, 2026 re-rate is in `data/published/`. It is 193 completed games through Monday DAL at SEA (ESPN 401873108, SEA 36, DAL 10), base home 0.575, and a totals shade of -0.37 through week 13.

```bash
python -m nfl_advisor fetch --week 15 --for board --out-dir /path/season-data
python -m nfl_advisor fetch --week 14 --for results --out-dir /path/season-data \
  --games /path/season-data/games.json --schedule /path/season-data/schedule.json \
  --box /path/season-data/box_pass.json
python -m nfl_advisor rerate --games /path/season-data/games.json \
  --schedule /path/season-data/schedule.json --box /path/season-data/box_pass.json --out ratings_out.json
python -m nfl_advisor board --week 15 --lines /path/season-data/lines/week15.json --data-dir /path/season-data
python -m nfl_advisor board --week 16 --lines /path/season-data/lines/week16.json --date 2026-12-27
python -m nfl_advisor grade --finals /path/season-data/finals/week14.json --closes /path/season-data/closes/week14.json
python -m nfl_advisor sync-check
python -m nfl_advisor draft --board board.json --out draft.json
python -m nfl_advisor draft --board board.json --date 2026-12-27 --out draft-sunday.json
python -m nfl_advisor promote --draft draft.json --now 2026-12-08T12:00:00-08:00 --out promoted.json
python -m nfl_advisor promote --draft draft.json --date 2026-12-27 --now 2026-12-27T15:00:00-05:00 --out promoted.json
python -m nfl_advisor late-alert --board board.json --updates updates.json
python -m nfl_advisor verify-input --board board.json --lines /path/season-data/lines/week16.json \
  --injuries /path/season-data/injuries/week16.json --weather /path/season-data/weather \
  --date 2026-12-27 --out claims.json
python -m nfl_advisor verify --input claims.json
python -m nfl_advisor markets --board board.json --date 2026-12-31 --out markets.json
```

`fetch` writes the inputs those commands already read. `--out-dir` is the season-data directory (it can live outside the repo). `--for board` is the pre-slate pull: lines, kickoff-hour weather, and the raw injury list. `--for results` is the Tuesday pull: finals, closes, and the games, schedule, and passing boxes `rerate` reads. `--for all` writes both. Re-running replaces the same week instead of appending. `fetch` never writes `ratings.json` or `picks.json`, and it does not apply injuries.

Pregame lines come from one VegasInsider page, `https://www.vegasinsider.com/nfl/odds/las-vegas/` (no query string). Spread, total, and moneyline are three tables on that page. The books read from that page are bet365, BetMGM, DraftKings, Caesars, FanDuel, Hard Rock, Fanatics, and Kalshi, plus an Open column and a Consensus column. The board line is the median spread and the median total across the eight book columns. Open and Consensus are stored and are not in the median. Kalshi is in the median, so one wild number does not set the line. Each game keeps every book's spread, total, and price, the rotation numbers, `fetched_at`, and the source URL.

A game that has started or ended is marked not pregame. Those VegasInsider columns are kept in the file and are not used as a pregame line or as a close. The close, and the board line for that game, is the ESPN summary pickcenter. If the VegasInsider HTML cannot be parsed, `fetch` says so, falls back to that pickcenter, and records the fallback. When the ESPN scoreboard odds feed and the summary pickcenter differ (Week 13 DEN -17.5 against DEN -16.5), both numbers are written and `grade` reports the mismatch instead of inventing a closing-line value.

ESPN scoreboard and summary need a browser User-Agent. Summary also supplies the final, the passing box, the open and close, and the injury list. Outdoor weather is the NWS hourly forecast at the kickoff hour (`api.weather.gov` points, then `forecastHourly`). Open-Meteo is requested for the same hour; a 429 is recorded and the cache is filled from NWS only. The cache is `weather/<espn id>.json`, which is the file `board` already reads. Raw response text is kept under `raw/`.

Files under `--out-dir`:

| Path | Command |
| --- | --- |
| `lines/weekN.json` | `board --lines` (`seen_at`, `source`, `games`) |
| `finals/weekN.json` | `grade --finals` |
| `closes/weekN.json` | `grade --closes` |
| `games/weekN.json` | `rerate --games` |
| `schedule/weekN.json` | `rerate --schedule` |
| `box/weekN.json` | `rerate --box` |
| `injuries/weekN.json` | raw ESPN injuries, not a ratings input |
| `weather/<id>.json` | situational weather cache |
| `wkN.json` | the ESPN scoreboard for that week |
| `manifest/weekN.json` | what was written, including disagreements |

`promote` writes a spread side as the team and the line (`DET -8.5`, `TB +2.5`), which is the form `grade` reads, and it sets the week from the board.

`draft` can record a judgment-call adjustment and recompute that side's gap and decision. The draft stores the amount, the reason, and the source.

```bash
python -m nfl_advisor draft --board board.json \
  --manual-adjust 401873111:total:-1:16 mph wind, gusts to 27
python -m nfl_advisor draft --board board.json \
  --weather-adj 401873123:-1.5:NWS rain
```

`--manual-adjust` is `ID:spread|total:PTS:REASON` (source `draft --manual-adjust`). `--weather-adj` is `ID:PTS:REASON` and is the weather-total sub-case (source `draft --weather-adj`). A 1-point total cut takes a 3.0 Over below the bar. Re-running the same flags on the same board reproduces the draft.

Outdoor weather from `fetch` keeps the Open-Meteo hourly rate and the NWS gridpoint precipitation total for the six local hours starting one hour before kickoff (an 8:15 PM ET kickoff is 7 PM–1 AM ET). Each value has `fetched_at` and a source URL. A gap of 2 mm or more between the NWS total and the Open-Meteo rate times that window is a disagreement: both numbers stay, and the manifest warning names them. Open-Meteo HTTP 429 is a manifest warning. If a previous cache still has a rate, that cached rate is what gets compared. The manifest `weather` list is not left empty when either of those happens.

`board` reads only the lines file you pass. An undated scoreboard snapshot needs `--seen-at`. Spread leans need 2.5 points on the fitted base and still 2.5 if that base is replaced by 1.5. The gap used for that bar is key-number adjusted: crossing 3, 6, or 7 counts for more than crossing 10 or 14, a dog getting a key number is worth more than the half point beside it, and a favorite laying a key number is worth less. The raw gap stays on the board next to the adjusted gap. Totals need 3 points after the shade and are not key-number adjusted. Each game also carries `qb_caveats` when either team is starting a backup or a first-time/rookie quarterback. That flag is metadata only: the spread, the shaded total, and the lean decision stay the same. An Over lean on such a game sets `over_lean_qb_caveat`. Questionable tags that leave the rated QB1 in place are not backup starts.

`--date YYYY-MM-DD` on `board`, `draft`, and `promote` keeps games whose kickoff falls on that local date. Kickoffs in the files are UTC, so Sunday Night Football at `2026-12-28T01:20Z` matches Sunday `2026-12-27` in the default zone `America/New_York`. Pass `--tz America/Los_Angeles` (or another IANA zone) to change the day boundary. Omit `--date` and the commands keep every game, as before. `promote --date` writes only that day's leans and can be run again for a later day on the same draft.

`draft` does not write the pick log. `promote` writes leans only before kickoff and refuses a draft marked not for the log. The Monday, December 7 Week 14 early board stays unlogged.

`grade` keeps Ian's bets out of the model record. If an odds read and the ESPN summary close disagree, it reports both and does not pick a closing-line value. A new week can be graded from only that week's finals: a pick that already has a recorded W/L/P keeps it and still counts in the season record, and a pick with no result and no final is listed under `pending` instead of aborting the command. Repeat `--finals` to merge weeks; a later file wins on the same event id.

```bash
python -m nfl_advisor grade --picks picks.json \
  --finals /path/season-data/finals/week14.json \
  --closes /path/season-data/closes/week14.json
python -m nfl_advisor grade --picks picks.json \
  --finals /path/season-data/finals/week13.json \
  --finals /path/season-data/finals/week14.json
```

`fetch --for results` writes this week's situational factors when you pass the season directory, the ratings, and the factors file. Only that week's event ids are replaced. Earlier weeks are left as they were. The same rows are also written to `factors/weekN.json` under `--out-dir`. The calculation is `Situational.game_factors`, the call the board uses, with weather read from the cache only.

```bash
python -m nfl_advisor fetch --week 14 --for results --out-dir /path/season-data \
  --games /path/season-data/games.json \
  --schedule /path/season-data/schedule.json \
  --box /path/season-data/box_pass.json \
  --data-dir /path/season-data \
  --ratings-for-factors /path/season-data/ratings.json \
  --factors /path/season-data/factors_by_game.json
```

`sync-check` resolves `--page`, `--ratings`, `--picks`, and `--teams` from the process working directory. A relative path that is not in that directory raises `FileNotFoundError` and names that directory. The box wrapper `bin/nfl` lives outside this repo and cds into the repo before it runs the command, so a path the caller wrote relative to their own directory is no longer valid. Absolutize every forwarded path before that `cd`. The command does not try to recover the directory the wrapper already left. An absolute path is unchanged.

The current shade and base home are read only from one marker. A pick row that says `shade −0.37` is not the shade. A missing marker fails and names `nfl-advisor-current-shade`.

```text
nfl-advisor-current-shade: -0.37 base-home: 0.575
```

A Unicode minus in the marker is accepted. The Dec 8 snapshot carries `-0.37` and `0.575`. Put the live numbers on the Page, for example `{/* nfl-advisor-current-shade: -0.67 base-home: 0.788 */}`.

The model record is read only from one marker in the Page source:

```text
nfl-advisor-model-record: ATS 0-4-0 totals 1-1-0
```

`ATS W-L-P totals W-L-P`. The push count may be omitted (`ATS 0-4 totals 1-1` means 0-4-0 and 1-1-0). A Page with no marker fails and names `nfl-advisor-model-record`. A stale `totals 1-1` elsewhere in the file is not the record. Put this line in the Page source (a comment is fine). The snapshot in `data/published/page_after.tsx` already has it.

`page-update` prints a new Page snapshot. It rebuilds the TEAMS table from ratings, sets the record marker from the grade output, sets the shade marker from ratings, and fills pick rows whose result cell is `Pending` or starts with `Pending` and continues, such as `Pending · logged …`. It does not write `ratings.json`, `picks.json`, or the Page path it read. Prose and quarterback notes stay put unless you pass `--summary` or `--replacements`. Running it on its own output changes nothing.

```bash
python -m nfl_advisor page-update \
  --page page.tsx --ratings ratings.json --picks picks.json --grade grade.json \
  --out page_new.tsx
python -m nfl_advisor page-update \
  --page page.tsx --ratings ratings.json --picks picks.json --grade grade.json \
  --summary "Tuesday re-rate text" --replacements notes.json
```

`notes.json` is a list of `{"old": "...", "new": "..."}` exact replacements. Each `old` must occur once.

Judgment calls for Jev are in `data/judgment/judgment_calls.json` and `data/judgment/jev_questions.json`. The fact-check answers are in `data/judgment/jev_answers.json`, one candidate per question. Jev only confirms text-sourced facts. It is never pick confidence and never rewrites published ratings.

`verify-input` builds that `--input` file from a board, a lines file, and optional injuries and weather. It is offline and deterministic. `--date` limits the payload to one game day. `--out` uses the same protected-path refusal as `verify`.

```bash
python -m nfl_advisor verify-input --board board.json --lines lines/week16.json \
  --injuries injuries/week16.json --weather weather --date 2026-12-27 --out claims.json
python -m nfl_advisor verify --input claims.json
```

`verify` checks a list of factual claims against one or more evidence items by calling TypeSafe Jev over HTTP. It reads `TYPESAFE_API_KEY` from the environment and optional `TYPESAFE_ENDPOINT` (or `TYPESAFE_BASE_URL`). It does not wait for the Jev MCP connector. Each claim gets a Choice question with `supports`, `contradicts`, and `says_nothing`, which map to `verified`, `contradicted`, and `unsupported`. Confidence at or above `--auto-accept` (default 0.8) is `auto`; below that is `review`. The JSON includes a `jev_check` block with `checked_at`, `result`, `inputs_unconfirmed`, and `note`. The API key is never printed. `--out` refuses `ratings.json`, `picks.json`, and Page snapshots.

```bash
python -m nfl_advisor verify --input claims.json
python -m nfl_advisor verify --claims claims.json --evidence evidence.json --auto-accept 0.8
python -m nfl_advisor verify --claims '["MIN is -6.5"]' --evidence lines.json --out verify.json
```

`claims.json` is `{"claims": [...], "evidence": ...}`. A claim is a string or `{"id", "text"}`. Evidence is a string, `{"id", "text"}`, or a list of those.

`markets` reads a board JSON and compares each game to public Kalshi and Polymarket prices. It is read-only: public GET only, no orders, no portfolio, no credentials. `--date YYYY-MM-DD` keeps games whose kickoff falls on that day in `--tz` (default `America/New_York`), using the same game-day helper as `board`. Each game and venue reports the moneyline both sides, the spread rung nearest the sportsbook number, and the total rung nearest the market total: buy price (the ask; a No buy is the complement of the yes bid), mid, our fair probability, and edge = fair − buy in percentage points. Exchange fees are ignored. The lean bar and the board decision are not changed.

Kalshi event tickers use the US Eastern game date (`KXNFLGAME-26DEC31BALCIN`). Polymarket slugs use the UTC date of the event end (`nfl-bal-cin-2027-01-01` for a 8:15 PM ET kickoff). A missing market is reported and not invented.

Fair probability uses the exchange ladder, shifted by the gap between the sportsbook number and our number: fair P(home by > k) = market P(home by > k + (market_margin − our_margin)), interpolated. Totals use the same shift. A query past the ladder end is extrapolated and clamped. A labeled normal fallback (`--margin-sd`, `--total-sd`) is used only when the ladder has fewer than three rungs.

```bash
python -m nfl_advisor markets --board board.json --out markets.json
python -m nfl_advisor markets --board board.json --date 2026-12-31 --text
```

`export-feed` writes Ian's dashboard files in the shared football-feed/v1 format. It reads the current ratings and pick log and writes `ratings.json` and `picks.json` under `--out-dir`. `--now` stamps `updated_at`; a naive or Zulu time is converted to America/Los_Angeles. The feed keeps current state only: all 32 teams, the source player table, and model-record picks. Ian's own bets and any row with `in_model_record` false stay out. Pick ids are `{kickoff date}-{away}-{home}-{market}` and do not change on re-export. Spread `line` is the line for the side taken. `rating_line` uses that same basis, and `gap` is the absolute difference. Missing source fields stay null. A totals final stored only as `total 49` has no team scores, so `result` is null. A graded-at stamp that is only a date is exported as midnight Pacific. Player statuses map to `active`, `questionable`, `out`, `opted_out`, or `ir`. Doubtful, unconfirmed, and any other wording map to `questionable`. The command writes a temp file in the same folder and then replaces the destination. New files are mode 0644 so the dashboard can read them; a re-export keeps an existing target's mode. It refuses an `--out-dir` that would overwrite the source ratings or picks files. The record is counted from the exported graded picks and must match the source record.

```bash
python -m nfl_advisor export-feed \
  --ratings ratings.json --picks picks.json \
  --out-dir /home/box/sand-data/football-feed/nfl \
  --now 2026-12-31T12:00:00-08:00
```

Tests use the committed fixtures and do not call the network:

```bash
python -m pytest
```

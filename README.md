# nfl-advisor

Shared commands for the weekly NFL ratings operation. The adopted December 6, 2026 method is a ridge fit on margins capped at 24, with quarterback effects removed before the fit, a preseason win-total prior, a 1.5 home-edge prior shrunk with 48 pseudo-games, a situational cap of ±3, and a walk-forward totals shade from prior weeks only. `shaded_total = raw_total - shade`. Overall = offense + defense.

The published Tuesday, December 8, 2026 re-rate is in `data/published/`. It is 193 completed games through Monday DAL at SEA (ESPN 401873108, SEA 36, DAL 10), base home 0.575, and a totals shade of -0.37 through week 13.

```bash
python -m nfl_advisor rerate --out ratings_out.json
python -m nfl_advisor board --week 14 --lines lines.json --out board.json
python -m nfl_advisor grade --finals data/fixtures/finals.json --closes data/fixtures/week13_closes.json
python -m nfl_advisor sync-check
python -m nfl_advisor draft --board board.json --out draft.json
python -m nfl_advisor promote --draft draft.json --now 2026-12-08T12:00:00-08:00 --out promoted.json
python -m nfl_advisor late-alert --board board.json --updates updates.json
```

`board` reads only the lines file you pass. An undated scoreboard snapshot needs `--seen-at`. Spread leans need 2.5 points on the fitted base and still 2.5 if that base is replaced by 1.5. Totals need 3 points after the shade. `draft` does not write the pick log. `promote` writes leans only before kickoff and refuses a draft marked not for the log. The Monday, December 7 Week 14 early board stays unlogged.

`grade` keeps Ian's bets out of the model record. If an odds read and the ESPN summary close disagree, it reports both and does not pick a closing-line value.

Judgment calls for Jev are in `data/judgment/judgment_calls.json` and `data/judgment/jev_questions.json`. An answer there does not change the published ratings.

Tests use the committed fixtures and do not call the network:

```bash
python -m pytest
```

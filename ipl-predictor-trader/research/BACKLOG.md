# Experiment backlog: IPL and Big Bash in-play model

Status: `todo`, `done (accepted)`, `done (rejected)`. Results in LOG.md.

"Live: score line" = needs only score, wickets, overs and target, which the exchange
page shows. "Live: scorecard" = needs batter/bowler names and figures, which would need
a second page (a live scorecard) read by the bot.

| # | Experiment | Live input | Status |
|---|---|---|---|
| 1 | Weight IPL and BBL matches more in training | score line | done (rejected) |
| 2 | Weight recent seasons more | score line | done (rejected) |
| 3 | Regularisation strength | score line | done (rejected) |
| 4 | Momentum windows: last 6 and last 30 balls, dot-ball share | score line | done (rejected) |
| 5 | Resources-remaining table (expected runs left for balls x wickets, learned per fold) | score line | done (rejected) |
| 6 | Per-league calibration on the last training season | score line | done (rejected) |
| 7 | Low-capacity boosted trees on the logistic model's residual | score line | done (rejected) |
| 8 | Wickets x phase and required-rate x wickets interactions | score line | done (rejected) |
| 9 | Batters at the crease: quality and how set (balls faced) | scorecard | done (rejected) |
| 10 | Bowling resources left: overs remaining from the best bowlers | scorecard | done (rejected) |
| 11 | Batting depth: quality of batters still to come | scorecard | done (rejected) |
| 12 | Era terms for rule changes (IPL impact player 2023+, BBL power surge 2020+) | score line | not run: tuning seasons hold no data from these eras, so testing it would spend the exam |
| 13 | Calibration for the Big Bash only (idea taken from #6's result, so it must also pass the exam seasons) | score line | done (rejected) |
| 14 | Big Bash power surge: balls of it unused, surge in progress, era terms | scorecard | done (rejected): tuning gain was the era, and the era terms fail the exam |
| 15 | More matches: T20 internationals between full members, Syed Mushtaq Ali, MSL, CSA T20, Nepal PL | score line | done (rejected): worse |
| 16 | Momentum over the last 18 balls (was in the model; the live bot could not see it) | ball-by-ball feed | done (removed from the model: worth 0.0002) |
| 17 | Prior fades as the match goes on (prior x share bowled, prior x log balls left) | score line | done (rejected) |
| 18 | Target against par matters less late in the chase | score line | done (rejected) |
| 19 | Ball-by-ball dynamic programme (WASP): win probability from per-ball outcome rates, tilted to par, as a feature | score line | done (rejected): passed tuning at a wide spread, failed the exam |

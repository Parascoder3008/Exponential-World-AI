# Improvement log: IPL and Big Bash

Tuning = walk-forward seasons 2017-2022 on IPL+BBL matches (671 matches). Exam =
2023-2026, looked at only after a change is accepted. Accept rule: tuning log loss
down by at least 0.001 and P(better) >= 0.90 (paired bootstrap over matches).

Starting point: tuning log loss 0.5322 (IPL 0.5547, BBL 0.5044).

## Iteration 1 (2026-11-17): score-line tweaks - nothing accepted

| Experiment | Tuning log loss | Delta | P(better) | IPL | BBL |
|---|---|---|---|---|---|
| IPL+BBL weighted x2 | 0.5326 | +0.0004 | 0.03 | 0.5551 | 0.5047 |
| IPL+BBL weighted x4 | 0.5329 | +0.0008 | 0.02 | 0.5556 | 0.5050 |
| Recency 0.9^age | 0.5320 | -0.0001 | 0.59 | 0.5550 | 0.5038 |
| Recency 0.8^age | 0.5319 | -0.0002 | 0.59 | 0.5556 | 0.5027 |
| C = 0.002 / 0.05 / 0.3 | 0.5323 / 0.5322 / 0.5322 | ~0 | <0.45 | | |
| Momentum: last 6 and 30 balls, dot share | 0.5322 | +0.0000 | 0.40 | 0.5549 | 0.5043 |
| Wickets x phase, required rate x wickets | 0.5325 | +0.0003 | 0.14 | 0.5552 | 0.5045 |

Reading: training on all leagues beats focusing on IPL/BBL, and the score-line model is
close to what a linear model can extract. Next: a resources-remaining table, per-league
calibration, a residual tree model, then scorecard features (who is batting/bowling).

Rating: 5.0/10 (prediction 2/3, correctness 1/1, live readiness 2/2, real prices 0/4).

## Iteration 2 (2026-11-17): structure tweaks - nothing accepted

| Experiment | Tuning log loss | Delta | P(better) | IPL | BBL |
|---|---|---|---|---|---|
| Resources-remaining table, both innings | 0.5321 | -0.0001 | 0.57 | 0.5540 | 0.5050 |
| Resources table, chase terms only | 0.5323 | +0.0002 | 0.30 | 0.5543 | 0.5053 |
| Per-league calibration | 0.5361 | +0.0039 | 0.25 | 0.5676 | **0.4972** |
| Residual trees, 60 x 4 leaves | 0.5359 | +0.0037 | 0.02 | 0.5572 | 0.5096 |
| Residual trees, 150 x 8 leaves | 0.5405 | +0.0083 | 0.04 | 0.5615 | 0.5146 |

Reading: the score line (runs, wickets, balls, target, par) is exhausted - fifteen
variants, none reliably better. Calibration helped the Big Bash but hurt the IPL, which
drifts more season to season; tested on its own as #13. The remaining upside is in
who is batting and bowling (#9-11), which needs a live scorecard as well as the score.

Rating: 5.0/10 (prediction 2/3, correctness 1/1, live readiness 2/2, real prices 0/4).

## Iteration 3 (2026-11-17): who is batting and bowling - nothing accepted; loop stopped

| Experiment | Tuning log loss | Delta | P(better) | IPL | BBL |
|---|---|---|---|---|---|
| Batters at the crease: quality and how set | 0.5340 | +0.0019 | 0.01 | 0.5564 | 0.5064 |
| Quality of bowling overs still available | 0.5323 | +0.0001 | 0.38 | 0.5541 | 0.5053 |
| Batting depth still to come | 0.5316 | -0.0006 | 0.82 | 0.5543 | 0.5036 |
| All three together | 0.5333 | +0.0011 | 0.15 | 0.5552 | 0.5063 |
| Big Bash-only calibration | 0.5289 | -0.0032 | 0.82 | 0.5547 | 0.4972 |

Big Bash-only calibration on the exam seasons (checked because the idea came from
iteration 2's results): 0.5329 -> 0.5508 overall, BBL 0.5225 -> **0.5746**. It looked
good on tuning and fails badly out of sample - the reason the exam seasons stay locked.

Reading:
- Scorecard information (who is batting, bowling resources, depth) does not improve
  the model reliably. So building a second live data source (a scorecard reader) is
  not worth it. The exchange's score line is enough.
- Across 3 iterations and 19 variants, nothing beat the current model on IPL and Big
  Bash by a reliable margin. Model-side improvement is exhausted with the data
  available.
- The one thing that can move the rating now is evidence against real prices: does
  the market misprice these matches by more than the spread and commission? That needs
  `ipl bot --mode paper --record ticks.csv` on live Big Bash matches (from mid-December)
  and IPL matches (from March).

Loop stopped: backlog exhausted (#12 cannot be tested without spending the exam
seasons) and two consecutive iterations without an accepted gain.

Rating: 5.0/10 (prediction 2/3, correctness 1/1, live readiness 2/2, real prices 0/4).

## Trading rule change (2026-11-17): no re-entry on a side after its stop loss - adopted

Prompted by the demo: in Perth Scorchers v Sydney Sixers the bot laid Perth, was
stopped out, then laid Perth again and was stopped out again (-141.28). Tested on all
679 IPL+BBL matches of 2021-2026 (out-of-sample model, simulated markets), not on that
one match:

| Simulated market | Rule | Trades | ROI on risk | P(profit) | Max drawdown |
|---|---|---|---|---|---|
| Knows what the model knows | current | 830 | +7.97% | 100% | 3,884 |
| | no re-entry after stop | 816 | +8.36% | 100% | 3,737 |
| Knows more than the model | current | 1,410 | +0.14% | 53% | 78,833 |
| | no re-entry after stop | 806 | +0.85% | 60% | 63,973 |
| Efficient | current | 1,054 | -5.23% | 13% | 127,661 |
| | no re-entry after stop | 496 | -4.18% | 18% | 79,078 |
| any | no trades beyond 80/20 | | mixed: worse in the middle row | | not adopted |

Better in every scenario and roughly halves the worst drawdown in the efficient market,
so it is now the default (`reenter_after_stop=False`). It does not turn the efficient
market profitable: that still needs real prices to settle.

Rating unchanged: 5.0/10.

## Iteration 4 (2026-11-18): power surge, more data, momentum - model made simpler

| Experiment | Tuning log loss | Delta | P(better) | IPL | BBL |
|---|---|---|---|---|---|
| 14a: Big Bash power surge balls unused | 0.5310 | -0.0012 | 0.91 | 0.5547 | 0.5018 |
| 14b: 14a + surge in progress | 0.5309 | -0.0012 | 0.92 | 0.5547 | 0.5017 |
| 14c: surge-era terms only (Big Bash since Dec 2020, and its first 10 overs) | 0.5309 | -0.0012 | 0.90 | 0.5547 | 0.5016 |
| 14d: 14c + surge balls unused | 0.5312 | -0.0010 | 0.82 | 0.5547 | 0.5023 |
| 15: + T20 internationals (full members), Syed Mushtaq Ali, MSL, CSA T20, Nepal PL (2,284 more matches) | 0.5354 | +0.0033 | 0.08 | 0.5582 | 0.5073 |
| 16: last-18-balls momentum removed | 0.5324 | +0.0002 | 0.09 | 0.5549 | 0.5046 |
| 16c: trained with momentum, served without (what the live bot did) | 0.5327 | +0.0005 | 0.20 | 0.5546 | 0.5057 |

Exam seasons, looked at for the two changes that passed or were due to ship:
- 14c: 0.5329 -> 0.5391 (BBL 0.5225 -> **0.5405**). Fails, like the Big Bash calibration
  in iteration 3: the second Big Bash-only adjustment to fit the tuning seasons and
  break on the exam.
- 16 (momentum removed): 0.5329 -> 0.5335, inside the 0.001 allowed.
- 16c (momentum blank at serving time): 0.5329 -> 0.5310, better, where tuning said
  worse. Not explained. One candidate: a blank wicket count nudges every probability
  toward the side batting, and the report's calibration table shows the model about a
  point too low on that side in every bin for 2021-2026. A one-point bias is worth about
  0.0002 of log loss, so correcting it could not pass the bar; left as it is.

Reading:
- Power surge: the tuning gain in 14a is the era, not the surge. Era terms alone match it
  (14c), the surge state adds nothing on top (14d against 14c: +0.0003, P 0.15), and the
  era terms fail the exam. So the bot does not need to be told when the surge is taken.
- More data from other competitions makes IPL and Big Bash forecasts worse. The model is
  fitted to how franchise leagues play; internationals and domestic trophies play
  differently. The 11 leagues stay.
- Momentum is worth 0.0002, a fifth of what a feature has to earn. It mattered for
  another reason: the bot reads a scoreboard and was serving the model with momentum
  blank, so the model that ran live was not the model in the report. Removed from the
  in-play model (rule fixed in exp_batch5.py before running). The bot now prices a
  scoreboard reading exactly as the model was trained; `tests/test_live.py` enforces it.
  Walk-forward 2021-2026 after the change: 0.5110 all leagues (was 0.5107).
- 24 variants over 4 iterations, none accepted. The score-line model is at its ceiling.

Changes outside the model, made because they affect what the bot does in a match:
- Prior: the model's own pre-match rating scores 0.683 against 0.693 for a coin and gets
  the IPL winner 48% of the time. With it, a bot's first trade of a match is its weak
  rating against the market's strong one. The bot now starts level with the first tight
  price (`--prior market`), so gaps come from the play. Not validated: there are no
  historical prices here. `ipl forward` reports both variants on every live match.
- `--par`, `--sent-in`, a rain guard (shortened innings, revised target), name checks,
  `ipl refresh`, `ipl forward`.

Rating: 5.0/10 (prediction 2/3, correctness 1/1, live readiness 2/2, real prices 0/4).
Live readiness was scored 2/2 before on the claim that every model input is available
live; that is true only as of this iteration. The remaining 4 points need recorded
prices: `ipl bot --mode paper --record ticks.csv` on the Big Bash, then `ipl forward`.

## Iteration 5 (2026-11-19): let the prior fade - nothing accepted

| Experiment | Tuning log loss | Delta | P(better) | IPL | BBL |
|---|---|---|---|---|---|
| 17: prior x share of innings bowled (1st), prior x log balls left (chase) | 0.5324 | +0.0001 | 0.03 | 0.5550 | 0.5047 |
| 17a: chase only | 0.5324 | +0.0000 | 0.03 | 0.5550 | 0.5047 |
| 17b: first innings only | 0.5324 | +0.0000 | 0.27 | 0.5549 | 0.5046 |
| 18: target against par x log balls left (chase) | 0.5324 | +0.0000 | 0.38 | 0.5550 | 0.5046 |

Reading: the scoreboard terms already outweigh the prior as the match goes on, so a
fading term adds nothing. 28 variants over 5 iterations, none accepted.

Fixes outside the experiments, found reading the code:
- A missing league (`ipl predict-live`, `ipl advise`, the app) gave the in-play model
  all-zero league columns: no league at all, not the average. On an IPL chase at
  96/3 after 12 overs needing 181 that read 45.5% against 49.0% with the league
  given. Callers now pass the league, and an unknown one gets the training mix of
  leagues (the average offset the docstring promised); `tests/test_models.py`
  checks it. Walk-forward prices a league's first season (SA20, ILT20, MLC in 2023)
  the same way now; the report barely moves (MLC 0.6144 -> 0.6145, 2023 0.5151 ->
  0.5152), so the gain is in the callers, not the evaluation.
- The first-innings total model kept last-18-balls momentum, which the bot cannot see.
  Walk-forward 2021-2026 MAE: 16.34 with it, 16.33 without, 16.32 trained with it
  and served blank. Removed.

## Iteration 6 (2026-11-26): ball-by-ball dynamic programme - nothing accepted

Why: every earlier feature was another transform of the same ~5,000 match results. This
one learns from ~1.2M legal balls: the chance of each outcome (0-12 runs, wicket or not)
for every (innings, over, wickets down), tilted per match until the expected first-innings
total equals par, then solved exactly: P(reach the target) in a chase, and the spread of
runs still to come in the first innings against that chase table. `sigma` averages the
tables over a spread of tilts (uncertainty about the day's scoring level), because
independent balls give too narrow a spread of outcomes. Code: research/wasp.py,
exp_batch7.py. On its own the DP is far worse than the model (2023 IPL+BBL: first innings
0.672, chase 0.525 at sigma 10), since it knows nothing of team strength or of chasers
taking more risk when behind; the question was whether it adds to the model as a feature.

| Experiment | Tuning log loss | Delta | P(better) | IPL | BBL |
|---|---|---|---|---|---|
| 19, sigma 0, both innings | 0.5320 | -0.0004 | 0.76 | 0.5532 | 0.5059 |
| 19a, sigma 0, first innings | 0.5323 | -0.0001 | 0.72 | 0.5543 | 0.5050 |
| 19b, sigma 0, chase | 0.5322 | -0.0002 | 0.74 | 0.5538 | 0.5055 |
| 19, sigma 10, both innings | 0.5315 | -0.0009 | 0.94 | 0.5537 | 0.5042 |
| 19a, sigma 10, first innings | 0.5318 | -0.0006 | 0.90 | 0.5545 | 0.5038 |
| 19b, sigma 10, chase | 0.5321 | -0.0003 | 0.85 | 0.5540 | 0.5050 |
| 19, sigma 15, both innings | 0.5313 | -0.0011 | 0.91 | 0.5541 | 0.5033 |
| 19, sigma 20, both innings | 0.5313 | -0.0011 | 0.90 | 0.5543 | 0.5030 |

Exam seasons for the two that passed: sigma 15 0.5335 -> 0.5386 (IPL 0.5392 -> 0.5446,
BBL 0.5227 -> 0.5271, P(better) 0.006); sigma 20 0.5335 -> 0.5393. Fails clearly, on both
leagues.

Reading:
- Third tuning pass that breaks on 2023-2026 (after Big Bash calibration and the surge
  era terms). Anything learned in detail from older seasons - here the shape of the
  per-ball run and wicket rates - does not carry into the impact-player, 200-a-side era,
  even rescaled to par. The shipped model survives the shift because it only uses the
  score line measured against par.
- 36 variants over 6 iterations, none accepted. The model stays as it is. Before the
  2026-27 Big Bash: tests pass (122), the shipped bundle matches the code and is trained
  through 2026-09-20.

Rating: 5.0/10 (prediction 2/3, correctness 1/1, live readiness 2/2, real prices 0/4).

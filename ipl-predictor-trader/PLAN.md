# Plan: in-play T20 trader

Decisions this plan is built on:

| Question | Your choice |
|---|---|
| Target | Profit over many trades; individual trades can lose |
| Execution | Both: advise (you place bets) and automatic (the bot clicks) |
| Venue | A Betfair-style exchange website, through the browser; a demo account first |
| Coverage | All franchise T20 leagues like the IPL |
| Data | Free: Cricsheet history, live score and prices read off the exchange page |

## What "9.9 out of 10" will mean here

Not "every trade wins". No system does that, and one that claims to is hiding its
losses. The measurable version:

- positive return over at least 300 trades at real exchange prices,
- a 90% confidence interval on that return that sits above zero,
- no single day losing more than a fixed cap,
- every number produced walk-forward, never on data the model was fitted to.

If the system cannot reach that bar on the demo account, it does not get real money.

## What the evidence says so far (2026-11-17)

- 5,532 matches in 11 leagues. In-play held-out log loss 0.511 across leagues, 0.535 on
  the IPL (the reference-repo approach: 0.605 and 0.584). Well calibrated.
- Turnaround matches are common: in 43% of 2,447 held-out matches both sides traded at
  3.0 or longer. Backing both underdogs loses 2.3% at fair prices and 7.1% after
  spread and commission. The hint from the IPL alone that late first bets do better
  did not hold up across all leagues.
- Against simulated markets, the trading rule makes money only when the market knows
  no more than the model. Real markets probably know more. Only real prices settle it.

## Phases

### Phase 1 - Stronger model, all leagues - partly done

Done: all 11 leagues ingested (`ipl ingest`), league-aware par scores and chase bias, a
per-league offset in the in-play model, players carrying their record across leagues.

Tested and rejected (research/LOG.md, 24 variants): who is batting and how set they
are, bowling overs left, batting depth, phase of play, the Big Bash power surge, more
matches from other competitions. Momentum over the last 18 balls was removed: it was
worth 0.0002 and the live bot could not see it. The score-line model is at its
ceiling; what is left to learn is in the prices.

### Phase 2 - Real-time engine and browser bot - done

- Live engine with a stale-score guard and paper ledger (`live.py`).
- Browser bot (`exchange/`): calibrate any Betfair-style page by clicking its elements
  once; read score and prices; modes advise, paper and execute; stake cap, daily loss
  limit, kill switch; fills booked at the price the page reports.
- Practice exchange (`ipl practice`) that replays a past match, so every mode can be
  rehearsed with no account. Tested end to end in a headless browser.
- Added 2026-11-18: the bot starts from the market's price instead of the model's own
  team ratings (`--prior market`), takes today's par (`--par`) and the toss
  (`--sent-in`), stops on rain-shortened matches, and warns about misspelt names.
  `ipl refresh` fetches new results; `ipl forward` scores the live log.

### Phase 3 - Forward test on the Big Bash - next, needs you

A forward test: the model is frozen before each match, the bot paper-trades it live at
the prices on the page, and `ipl forward` scores the log afterwards. No money moves.

- Once: `ipl calibrate --out site.json --read-only` on the site whose prices you will
  read, and one rehearsal with `ipl demo`.
- Each match day: `ipl refresh`, then at the toss
  `ipl bot --site site.json --mode paper --record ticks.csv --batting-first ... --bowling-first ... --venue ...`
  (README, "Match day"). Let it run to the end of the match so the result is logged.
- Any time: `ipl forward`. It reports the model's log loss against the market's on the
  same balls, which way the market was wrong when the two disagreed, and the paper
  result against the bar above.
- `ticks.csv` keeps every raw reading, so a later model can be re-scored on the same
  matches without waiting for another season.

What the Big Bash alone can and cannot show: a season of about 44 matches gives about
10,000 ball states, enough to see whether the market out-forecasts the model (it probably does)
and whether the disagreements point the right way. It will not reach 300 trades; SA20
and ILT20 in January and the IPL from March carry the count the rest of the way.

Leagues in season soon: Big Bash (from mid-December), SA20 and ILT20 (January),
PSL (spring), IPL (from March).

### Phase 4 - Execute mode on the demo account

The bot places bets itself on the demo account. Done when 300 trades are logged.
Then one of two things is true:

- The bar above is met. Go to Phase 5.
- It is not. I report why, and we change the strategy or stop.

### Phase 5 - Real money, small and capped

Only after Phase 4 meets the bar. Starts at the minimum stake with the code-enforced
limits; stakes rise only after a further 300 real trades still meet the bar. Runs on a
machine of yours, because this cloud session shuts down when idle.

## Things that could stop this

| Risk | What it means |
|---|---|
| The market is sharper than the model | The most likely outcome. Phase 3 measures it before any money is involved |
| The site's score widget lags its prices | The guard refuses to trade, so the bot trades rarely. Shows up in the paper ledger |
| The site changes its page | Re-run `ipl calibrate --update` |
| The site blocks automated use | Possible on any site without an official interface; advise mode still works |
| In-play bet delay | Prices move before a bet is matched; the bot books the matched price and skips unmatched bets |
| Betting law | Your responsibility to confirm for where you live before Phase 5 |

## What I need from you

| When | What |
|---|---|
| Phase 3 | The exchange (or odds) page you will read prices from, opened and logged in by you; then `ipl calibrate --read-only` on it |
| Phase 3 | Paper mode with `--record` on every live match, started at the toss and left running to the result |
| Phase 5 | A funded account, a machine to run it on, and your confirmation that betting is legal where you live |

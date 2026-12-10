# In-play T20 predictor and trader

Win-probability models for 11 franchise T20 leagues (IPL, Big Bash, PSL, CPL, SA20,
ILT20, MLC, BPL, LPL, Vitality Blast, Super Smash), an odds-trading engine (value
entries, hedging to an equal result on both outcomes, stop-losses, arbitrage), and a
browser bot that reads a Betfair-style exchange page and either advises you, paper
trades, or clicks the bets itself.

Started from two public IPL repos
([beingpratheek/IPL-win-probability-predictor](https://github.com/beingpratheek/IPL-win-probability-predictor),
[sanidhyajadaun/IPL-Match-Winner-Prediction](https://github.com/sanidhyajadaun/IPL-Match-Winner-Prediction))
and rebuilt the parts of them that do not hold up. Roadmap: [PLAN.md](PLAN.md).

## Read this first

1. **Nothing here has been tested against real betting odds.** The trading results are
   a stress test against *simulated* markets. Whether this makes money is open until
   it has run on real prices.
2. **No trade wins every time.** A hedge locks in whatever the price move gave you; if
   the price moved against you it locks in a loss on both outcomes. Against an
   efficient simulated market the rule ended green on 4% of trades and red on 83%.
3. **The in-play model is good and well calibrated.** A good model is still not an
   edge. An edge is knowing something the market does not.
4. **The bot cannot tell a demo account from a real one.** In execute mode it clicks
   on whatever account the browser is logged into. Stake and loss limits are enforced
   in code; check which account is open before starting.
5. **Check the law where you live.** Several countries, India included, restrict or
   prohibit online betting.

## Run it, or copy it to another PC

Double-click **`T20 Trader.bat`**. It shows a menu: match-day bot, dashboard, predictor,
update, forward-test report.

To move it: copy this folder (or unzip `dist\T20-Trader.zip`, made by
`git archive`) onto any Windows 10/11 PC and double-click the same file. The first run on
each PC installs Python if it is missing, the libraries and a browser, and trains the
model from `data/`; that takes 5-10 minutes and needs internet. A `.venv` copied from
another PC is detected and rebuilt.

It needs no AI service and no subscription (Claude's toss-time labels are optional). The model is an ordinary statistics file
(`models/bundle.joblib`) that runs on the PC itself. Internet is used only for the
exchange page and for `ipl refresh`.

What does not come across in the copy, on purpose: the browser login (log in again on the
new PC), the dashboard password, and the files a run writes (`ticks.csv`,
`signals.jsonl`, `ledger.jsonl`). Copy those three by hand if the forward-test log
should continue on the new PC.

While the bot runs the PC and screen are kept awake. Keep the lid open and the charger in.

## Web predictor

`web/` is a one-page predictor that runs the in-play model in the browser: no server, no
install. Type the score, the par and the pre-match odds; it shows each side's chance and
fair odds. `python web/build.py` writes the trained model into `web/model.json` (run it
again after `ipl refresh`), and `node web/check.js` checks the page's arithmetic against
the Python model. Deployed as a static site on Vercel from the `web` folder.

The bot, the dashboard and the recorder are not on the web: they need a visible browser
logged into the exchange on your own PC for the length of a match.

## Results

Walk-forward on 2021-2026: each season is predicted by models trained only on earlier
seasons. Full tables, per league, in [reports/REPORT.md](reports/REPORT.md).

| | This project | Reference-repo approach | No skill |
|---|---|---|---|
| In-play log loss, all leagues (lower is better) | **0.511** | 0.606 | 0.693 |
| In-play log loss, IPL only | **0.535** | 0.584 | 0.693 |
| Pre-match accuracy, all leagues | 56.4% | - | 50.0% |
| Pre-match accuracy, IPL only | 48.1% | - | 50.0% |
| First-innings total, average miss | **16.3 runs** | - | 18.2 (par rate) |

Calibration: when the model said 80-90%, the batting side won 86.8% of the time; when
it said 30-40%, 36.2%. Pre-match picks are better than a coin flip in most leagues
(65% in the BPL, 62% in the Big Bash) but not in the IPL, SA20 or LPL.

Trading rule against simulated markets (2,447 matches, 5% commission, 1-point spread):

| Simulated market | ROI on money risked | Chance of any profit | Green / red on both sides |
|---|---|---|---|
| Only as smart as the reference repos | +30.0% | 100% | 31% / 60% |
| Knows what this model knows, plus random mispricing | +8.1% | 100% | 61% / 38% |
| Knows more than this model, plus random mispricing | -1.8% | 18% | 14% / 75% |
| Efficient: knows more, no mispricing | -4.4% | 4% | 4% / 83% |

A liquid exchange market most likely sits in the bottom rows. Turnaround matches
(both sides become the outsider) are common - in 43% of matches both sides traded at
3.0 or longer - but backing both underdogs loses 2.3% at fair prices and 7.1% after
costs.

## Can swing trading win every match?

The idea: prices in a T20 match swing a long way, so back a side while it is long,
lay it back when it shortens, and the book is green whoever wins; do the same on
session lines (runs in 6, 10, 15, 20 overs). `research/strategy_lab.py` tests it on
2,447 real matches (2021-2026, 11 leagues), with prices built from the model's
walk-forward probabilities, a stand-in for a fair market. Full tables in
[research/STRATEGY_LAB.md](research/STRATEGY_LAB.md).

- Swings are common: in 36% of matches each side was at 30% or less at some point; in
  19% one side went from 20% or less to 80% or more.
- Against a fair market no rule makes money. Before costs every swing rule is about
  zero (-5% to +4% of the stake per match); a fair price is a martingale, and the
  choice of when to get in and out changes only the shape of the results, not their
  average. After a 1-point spread and 5% commission: -2% to -11% per match. The best
  swing rules won 39-53% of matches and lost the rest, losing 50-100% of the stake in
  a losing match. 21-42% of 60-match seasons ended in profit.
- Scalping the favourite (+5 / -5 points, and similar): -2% to -4% per trade, -12% to
  -20% per match when repeated, because every round trip pays the spread.
- Sessions, NO a / YES a+1 at even money: every rule loses 1-4% of the money at risk.
  A "middle" (YES early, NO after the line has climbed, NO at a lower line to cut) does
  give the shape asked for: 79-95% of sessions end at exactly zero. But 2-9% win both
  bets, 3-13% lose both, and the runs landing on the gap run costs more than the
  middles earn.
- What would make swing trading pay: a market that overreacts, every move
  overshooting and falling back. Against one that overshoots by half, the same rules
  make +7% to +33% per match. Against one that lags the ball they lose 10-38%. Which
  kind the real market is cannot be known without real prices, and `ipl forward`
  measures exactly that (below).
- 10-20% of capital per match: even in the overreacting market the rules that make
  +25-33% of the stake lose the whole stake in 35-75% of matches, so 10-20% a match
  means staking 30-80% of capital each time and losing it that often. A rule that
  never takes a big loss and makes 10-20% a match does not exist in this data, in any
  of the four markets.
- With no costs at all (no spread, no commission, session lines with no gap run),
  everything comes to about zero against a fair market: swing rules -5% to +4% a
  match, sessions -2% to +1%. Costs turn zero into a loss; removing them does not
  turn it into a profit.

Using the players, the toss and the ground to pick matches
([research/INFO_EDGE.md](research/INFO_EDGE.md), `research/info_edge.py`). The model
already knows team ratings, form, both playing XIs' records, the toss and the
ground's par and chase record (the nearest thing to a pitch report in the data);
`--par` brings in today's pitch through the market's runs line. Knowing all that
improves the in-play forecast only a little (log loss 0.5110 against 0.5165 for the
score line alone), and the model picks 56% of winners before the start.

- If the market ignored all of it, trading only the clear matches (model 60/40 or
  stronger before the start, 13% of matches) would make +21% of the money at risk per
  match after costs (90% interval +12% to +30%), profitable in 96% of 60-match
  seasons. It would still lose 39% of those matches, some by the whole stake.
- If the market knows what the model knows, the model never disagrees with it and
  there is nothing to trade. A real exchange prices the XIs and the toss within
  seconds, so real results lie between these two, most likely near the second.
- `ipl bot --min-clear 0.10` trades only the clear matches, and `ipl forward`
  compares the model's own rating with the market on exactly those matches. Use the
  gate with `--prior model` only once that comparison favours the model over many
  matches.

## The app

Double-click **`T20 Trader.bat`** and choose 3 (or run `streamlit run app.py`). The first run sets
up Python and trains the model; after that it opens in your browser in a few seconds.

- **Live match**: pick the league, the two sides and the ground, type the score. You get
  each side's win chance with fair odds, the projected first-innings total (and the
  chance of going over a runs line), and a trade signal against the prices you enter.
  Before the first ball, give it the bookmaker's pre-match odds: they already know the
  toss, the XIs and the pitch, so they make a far better starting point than the
  model's own team ratings (which pick about 56% of winners). Same idea as the bot's
  `--prior market`.
- **Replay a match**: any recent match in the league, drawn ball by ball as the model
  saw it.
- **Before the match**, **Hedge and arbitrage**, **How good is it?**: as named.

All 11 leagues are covered; nothing in the app places a bet.

## Trading from the browser

The bot runs on **your** computer, in a normal browser window you log into yourself.
It never sees or stores your password: the login lives in a browser profile folder on
your machine (`~/.iplquant/browser-profile`).

### 1. Install (once)

```bash
cd ipl-predictor-trader
pip install -e ".[browser,app,dev]"
playwright install chromium
ipl train                # about 15 seconds
```

### 2. Rehearse on the practice exchange (no account, no money)

```bash
ipl practice ipl-1535465        # replays the 2026 IPL final with simulated prices
# in a second terminal:
ipl bot --site practice_site.json --mode execute --yes-place-bets --prior model \
    --batting-first "Gujarat Titans" --bowling-first "Royal Challengers Bengaluru" \
    --venue "Narendra Modi Stadium"
```

Watch it read the score and prices, open a position, and hedge it on the page.
`--prior model` is for this rehearsal only: the practice prices are the model's own
numbers plus noise, so a bot that starts level with them (`--prior market`, the default
on a real site) usually finds nothing to trade in this match.

Or run the whole thing on recent IPL and Big Bash matches in one go:

```bash
ipl demo --leagues ipl bbl --matches 6      # opens a browser window and trades each match
ipl dashboard                               # in a second terminal, to watch the signals
```

The demo trains its model only on matches before the first one it replays, so the
probabilities shown are genuine forecasts; the prices are simulated.

### 3. Calibrate your exchange site (once per site)

```bash
ipl calibrate --out site.json
```

A browser opens. Log in, open a live match's match-odds market, press Enter, then click
each item the terminal names: both team names, both back and lay prices, the score,
and the bet slip's stake box and Place button. While calibrating, those clicks are
captured and place nothing. Add `--read-only` to skip the bet slip if you only want
advise or paper mode.

Calibration ends by reading the page back with what you clicked: both team names, all
four prices and the score as the bot understands it. If the score line says NOT
READABLE, the bot would record prices but never trade.

#### probet247.net (no calibration needed)

`probet247.json` in this folder is a ready site file, checked against the live page on
2026-11-18. The site relays Betfair's match-odds prices and shows a Sportradar
scoreboard; a match page needs a login, and the site's own "Demo login" button is
enough to read it.

```bash
ipl bot --site probet247.json --mode paper --record ticks.csv \
    --batting-first "Perth Scorchers" --bowling-first "Sydney Sixers" --venue "Perth Stadium"
```

A browser window opens. Click Demo login, open the match from the cricket list, then
press Enter in the terminal. The site file tells the bot to read only the block headed
"Match Odds" (the Bookmaker and Fancy blocks under it use the same team names with
different numbers), to take the best back and best lay of the three shown, and to treat
prices as missing while the block says SUSPENDED. The scoreboard is read only when it
shows a 20-over innings, so one-day games, T10 and rain-cut matches are never priced.

Checked live: team names, all four prices, and the first-innings scoreboard. Not yet
checked: how the scoreboard lays out a chase. The parser's reading of it is inferred and
refuses anything that does not add up; `ticks.csv` keeps the raw text so it can be
confirmed from the first recorded chase.

Checked again on 2026-12-02 on a live ILT20 match: names, prices and scoreboard still
read. Two things found then:

- The scoreboard only loads in a visible browser window. With `--headless` its script is
  refused, the score is never read and the bot never trades. Leave the window open.
- The bet slip is now in `probet247.json` (stake box, odds box, Place Bet, Cancel Bet),
  so `--mode execute` will start. Opening the slip, filling it and cancelling was checked
  for a back and a lay; pressing Place Bet was not, because the Demo login has a balance
  of 0. Still unknown until a funded account places one minimum bet: what the site shows
  for a matched bet (`bet_matched` is blank, so the bot books the price it asked for and
  cannot tell a matched bet from a refused one), and the site's bet delay.

`T20 Trader.bat`, option 1, asks for the teams, ground and mode and runs this command.

The amounts shown under the prices are Betfair's market, not money available on this
site, and the site's own stake limits and bet delay apply to real bets. Paper results
measure the prices, not what this site would actually fill.

#### Betfair

```bash
ipl calibrate --name betfair --out betfair.json --read-only \
    --url https://www.betfair.com/exchange/plus/en/cricket-betting-4
```

Log in, open the match-odds market of a cricket match that is in play, press Enter,
click the seven items. Then, per match:

```bash
ipl bot --site betfair.json --mode paper --record ticks.csv --commission 0.05 \
    --batting-first "Perth Scorchers" --bowling-first "Sydney Sixers" --venue "Perth Stadium"
```

- `--commission`: your account's rate (0.05 is Betfair's usual market base rate).
- `--fill-delay` (default 5 seconds): Betfair holds every in-play bet for a few seconds
  before matching it, and shows the delay on the market. Paper mode waits that long and
  books the bet at the price then on offer, or not at all if the price has gone past
  what was asked. Without this a paper result flatters the strategy.
- The prices must be live. If the market page is marked as delayed, the forward test
  is measuring old prices.
- The score has to be on the same page as the prices.

Not verified: none of this has been run against Betfair's page. The first calibration
on a live match is the test.

### 4. Run a match

```bash
ipl bot --site site.json --mode advise \
    --batting-first "Mumbai Indians" --bowling-first "Chennai Super Kings" \
    --venue "Wankhede Stadium" --alias "MI=Mumbai Indians,CSK=Chennai Super Kings"
```

| Mode | What it does |
|---|---|
| `advise` | Beeps and prints each bet, price and stake for you to place by hand, and tells you when and how to hedge. Never clicks. |
| `paper` | Same decisions, recorded to `ledger.jsonl` only. Never clicks. |
| `execute` | Clicks the bet slip. Needs `--yes-place-bets`. Records the price the page actually matched. |

Limits enforced in code: `--max-risk` (money at risk per new position, default 100),
`--daily-loss-limit` (no new positions after this, default 300). To stop, press Ctrl+C
or create a file named `STOP` in the folder: the bot first hedges any open position at
the current price, then exits. If the score on the page cannot be read, or the price
moves without the score changing, the bot does not trade.

`--alias` maps the names the site shows to the team names in the data, when they
differ. `--batting-first` is the side that bats first: the model prices that side.

If rain shortens the first innings or the target is revised, the bot hedges any open
position and stops: the model was fitted on full 20-over games only. If you already
know a match is reduced before it starts, do not run the bot on it.

#### The pre-match card

`T20 Trader.bat`, option 1 (or `ipl matchday`) builds the card at the toss with as little
typing as possible:

1. **The match, from Cricbuzz.** It lists the matches Cricbuzz has on now in leagues the
   model covers; pick one by number (or paste a Cricbuzz match link). It reads the toss,
   who bats first, the ground and both announced XIs. Before the toss those are not
   published, so it asks instead.
2. **The odds, from the exchange page.** A browser opens; log in, open the match, press
   Enter. It reads both sides' prices and the "20 Over Runs" line off the page and shows
   them as defaults you can accept or overtype.
3. It prints the card and offers to start the bot in the same browser window.

`--no-cricbuzz` and `--no-browser` switch either source off and ask instead; `ipl
prematch` prints the card from typed values alone.

Cricbuzz has no public interface: this reads two of its ordinary pages, once, when you ask
for a card. It will break when they change their layout; anything it cannot find is asked
for by hand. The runs line is a pre-match figure: once the innings has started the page's
number follows the score, so skip it then.

```
PRE-MATCH CARD   Desert Vipers (batting first) v Abu Dhabi Knight Riders
  Model rates Desert Vipers: 50.1%  (with the last-known XIs: 50.4%)
  Market rates Desert Vipers: 43.5%   Model is 6.6 points higher.
  Usual first-innings score here: 165   Runs line today: 150 (-15)
  Labels: unclear, model disagrees with market, low-scoring pitch
```

- XI names can be typed as a team sheet prints them ("Sam Curran"); they are matched to
  the names in the data ("SM Curran") and the card lists who is in, who is out and anyone
  it could not find. An XI changes the model's own rating only. With `--prior market`
  (the default) the bot still starts from the market's price.
- The labels (`clear`/`unclear`; model agrees or disagrees with the market by 5 points;
  runs line 10 or more above or below the ground's usual score) are written into the log
  with the match. `ipl forward` then reports paper result and log loss per label.
- **The card does not say trade or skip.** No skip rule has been tested on real prices.
  Record every match in paper mode; a label becomes a rule once about 30 matches under it
  point the same way. Until then `--min-clear 0.10` (trade only `clear` matches) is an
  untested guess, not advice.
- The model has no pitch report or weather input. The runs line is the market's reading of
  the pitch as a number, and that is what the model uses.
- **Claude's labels (optional).** With a Claude API key saved (`T20 Trader.bat`, option 7, or
  `ipl claude-key`), the wizard asks Claude once after the card. Claude searches the web for
  today's reports and answers with labels from a fixed list: `ai: dew expected`,
  `ai: rain risk`, `ai: batting pitch`, `ai: bowling pitch`, `ai: key player out`,
  `ai: leans batting first`, `ai: leans bowling first`. They are logged with the match and
  scored per label by `ipl forward`; the bot never trades on them. One request per match,
  none during play. The key is kept in `~/.iplquant/claude.json` on that PC, as plain text,
  outside this folder; it is billed to the key's own Claude Console account. The default
  model is `claude-opus-5-5`; option 7 changes it. Without a key the step is skipped.

#### Match day: what to prepare and what the bot needs

Once, before the season: `ipl calibrate` on your site, one rehearsal with `ipl demo`.

Each match day, before the toss:

```bash
ipl refresh        # latest results from Cricsheet, rebuilds data/ and retrains (about a minute)
```

Team ratings, form and each ground's par score move with every result, and Cricsheet
adds a match a day or two after it is played.

At the toss, start the bot before the first ball and leave it running to the result:

```bash
ipl bot --site site.json --mode paper --record ticks.csv --league bbl \
    --batting-first "Perth Scorchers" --bowling-first "Sydney Sixers" \
    --venue "Perth Stadium" --par 172
```

What the probability depends on, and where each input comes from:

| Input | Where it comes from | How much it matters |
|---|---|---|
| Score, wickets, overs, target | Read off the page on every poll | The main driver |
| Par score for the ground | The venue's last 30 first innings, pulled toward the league average. `--par` overrides it: the market's first-innings runs line at the toss is the best figure, because it knows today's pitch | Every first-innings number is measured against it |
| Pre-match strength of the two sides | `--prior market` (default): implied by the first tight price on the page, which already contains the toss, the XIs and the pitch. `--prior model`: the model's own Elo, form and last-known XIs, plus `--sent-in` if the side batting first lost the toss | About one for one at the start, fading through the chase |
| League | `--league`, or worked out from the team names | Small |
| Back and lay prices | Read off the page | Decide whether there is a trade and at what stake; with `--prior market` the first one also sets the prior |

Start before the first ball: a bot started mid-match anchors its prior to a mid-match
price, so it inherits whatever the market thinks of the play so far.

Those are all the inputs. The bot prices a scoreboard reading exactly as the model
was trained and evaluated (a test enforces it). Tested and left out because they did
not improve the forecast reliably: who is at the crease, which bowlers have overs
left, batting depth, runs and wickets in the last 3 overs, and the Big Bash power
surge (research/LOG.md). So nothing has to be typed in during a match.

#### Paper trading a whole season (Big Bash 2026-27)

44 matches, 12 Dec 2026 to the final on 26 Jan 2027. Most start at 13:45 IST; the toss is
30 minutes earlier. For each match:

1. After the toss, double-click `T20 Trader.bat`, choose 1, pick the match by number.
2. In the browser window: click Demo login, open the match, press Enter in the black window.
3. Accept the odds and runs line it read (Enter), then Enter again for `paper`.
4. Leave the window visible and the PC on charge until it prints "Match over".

Every match appends to the same `signals.jsonl`, `ledger.jsonl` and `ticks.csv`, so the
season builds one forward-test log. Option 5 reports on it at any time; option 4 once a week
adds the finished results (and the results of any match the bot was stopped early on).

Double-headers overlap by up to half an hour (26 Dec, 1 Jan, 4 Jan, 16 Jan): when the
second match's toss comes, double-click `T20 Trader.bat` again. The second bot opens its
own browser (log in there too). Keep both windows open, not minimised; side by side is
safest. A `STOP` file stops every bot running in the folder.

#### Unattended: every match by itself

`T20 Trader.bat`, option 8 (or `ipl auto`) runs the season with nobody at the PC. It also
adds itself to Windows start-up, so it comes back after a restart; option 9 undoes that.

- Once a day, when no match is near, it fetches the latest results and retrains.
- 40 minutes before each match it opens a window for it. That window waits for the toss on
  Cricbuzz, opens the exchange in a browser, logs in to the demo, opens the match, prints the
  pre-match card and runs the bot in paper mode to the result. Overlapping matches each get
  a window.
- With a Claude key saved (option 7) it asks Claude twice per match: before the first ball
  for today's labels and a short preview, and after the result for a review of how the model
  and the market did. Never during play. Card, preview and review are saved in `reviews/`,
  one file per match.
- Trading is the bot's alone. Claude's labels are scored by `ipl forward`; its review is for
  you to read. Neither changes the trading rule or the model: the model is retrained only on
  match results. A rule suggested by the reviews has to earn its place in the forward test.

The PC must be on, signed in, awake and plugged in, with the lid open; auto keeps it from
sleeping. It runs demo/paper only. Not yet run through a whole live match: watch the first one.

### 5. Watch every signal on the dashboard

```bash
ipl dashboard            # first run asks you to choose a password
```

Open http://127.0.0.1:8800 and log in. The bot writes every poll to `signals.jsonl`
and the page shows it live:

- a banner with the bet to place now (advise mode) or the bet just placed;
- model against market for both teams, with the edge and back/lay prices;
- a chart of model and market over the match;
- open position (what you win or lose either way, and what hedging now locks in),
  this match, today and all-time results;
- a feed of trade signals, or every signal including each hold and why.

Run the dashboard from the same folder as the bot, or pass `--signals <path>`.
Change the password with `ipl dashboard --set-password`. It is stored only as a
scrypt hash in `~/.iplquant/dashboard.json`; five wrong attempts lock that device out
for five minutes. To open it from your phone on the same Wi-Fi, use `--host 0.0.0.0`
and browse to your computer's address; that is plain HTTP unless you pass `--cert`
and `--key`, so only do it on a network you trust.

### 6. Forward test

```bash
ipl forward                      # reads signals.jsonl, which the bot writes on every poll
```

For every match the bot watched to a result it compares, ball by ball, the model's
probability with the market's price and with what happened:

- log loss of the market, of the model as it ran, and of the model on its own
  pre-match rating (lower is better; the chance that the model is the better
  forecaster comes from resampling whole matches);
- on the balls where model and market differed by enough to trade, which way the
  market was wrong;
- the paper trades: count, result, return on money risked, a 90% interval, and whether
  the bar in [PLAN.md](PLAN.md) is met (300 trades, interval above zero);
- swing trading on the same prices: the price-move slope (0 for a fair market, below
  0 when moves overshoot and fall back, the one case in which swing trading pays; see
  "Can swing trading win every match?"), and what the swing rules would have made on
  each match's real prices and spread. Give it about 30 matches before reading it.

Nothing is fitted after the fact, so this is the first number in this project that
measures the model against real prices.

## Command line

```bash
# Win probability and fair odds for a live match state
ipl predict-live --batting "Mumbai Indians" --bowling "Chennai Super Kings" \
    --venue "Wankhede Stadium" --innings 2 --score 96 --wickets 3 --overs 12.0 --target 181

# First innings: also prices an innings-runs line
ipl predict-live --batting "Punjab Kings" --bowling "Delhi Capitals" \
    --venue "Arun Jaitley Stadium" --innings 1 --score 88 --wickets 2 --overs 9.4 --line 195.5

# One-off trade advice from a state and the prices you can get
ipl advise --prob 0.58 --back 2.02 --lay 2.04

# Hedge calculator: what to place so both outcomes pay the same
ipl hedge --position "back@2.5x100" --back 1.98 --lay 2.00

# Arbitrage check across bookmakers (book:oddsA,oddsB)
ipl arb bookA:2.10,1.80 bookB:1.85,2.06 --stake 1000

# How often matches turn around, and what backing both underdogs earns
ipl swings

# Run a past match through the live engine, ball by ball
ipl replay ipl-1535465

# Fetch the latest matches from Cricsheet, rebuild data/ and retrain
ipl refresh

# Score the matches the bot has watched: model against market
ipl forward

# Re-run the evaluation, or backtest on real odds once you have them
ipl evaluate
ipl backtest --odds-csv my_odds.csv --trades-out trades.csv
```

App (manual entry of score and prices): `T20 Trader.bat` option 3, or `streamlit run app.py`.

## What was wrong with the reference repos

- **beingpratheek**: shuffles individual balls and splits them 80/20 at random, so
  balls from the same match land in both training and test sets. Its 80% accuracy
  comes from that. Scored honestly on later seasons the same approach gets a log loss
  of 0.584 on the IPL.
- **sanidhyajadaun**: uses `player_of_match` and `result_margin` as inputs. Both are
  only known after the match.
- Both stop at 2019/2020. The average IPL first-innings score has since risen from
  168 (2019) to 196 (2026).

## What this does differently

- **Data**: 5,532 matches across 11 leagues, with playing XIs; players carry their
  record from league to league.
- **No leakage**: every feature uses earlier matches only, and tests enforce it.
- **Era- and league-adjusted**: scores are measured against a par for the venue and
  league, and the model has a per-league offset.
- **Simple on purpose**: gradient-boosted trees overfit; regularised logistic
  regression on engineered features won on tuning seasons and ships. Its only live
  inputs are the score line, a par score and a pre-match prior, so the bot prices a
  match exactly as the model was evaluated.
- **Live safety**: a stale-score guard, a rain guard, stake caps, a daily loss limit,
  a kill switch, and fills booked at the price actually matched.

## Not verified

- The bot has only run against the practice exchange in this repo. Your site's page
  will differ; calibration handles layout, but each site's bet slip may behave in ways
  not seen here. Run it in advise and paper mode first.
- `ipl odds` (The Odds API client) is tested on a sample payload only.
- The trading rule's settings were not tuned, because tuning them on simulated prices
  would be meaningless.
- Partially matched and unmatched bets are treated as not filled; the bot does not
  cancel or manage resting orders on the site.

## Layout

```
src/iplquant/
  ingest.py     Cricsheet JSON -> data/matches.csv, data/balls.csv.gz
  data.py       loading, name clean-up, per-ball match state
  features.py   point-in-time ratings, form, venue, squad strength
  models.py     pre-match, in-play and innings-total models; walk-forward
  odds.py       odds maths, price ladder, positions, hedging, arbitrage
  trader.py     the entry/exit rule
  live.py       live scoreboard, stale-score guard, paper ledger, match replay
  forward.py    forward-test report from the bot's signal log
  backtest.py   market simulation, real-odds loader, backtest, summary
  swings.py     turnaround matches and the back-both-underdogs strategy
  report.py     evaluation -> reports/
  oddsfeed.py   The Odds API client (unverified)
  exchange/     browser bot: site config, calibration, score reader, bot, practice exchange
  dashboard/    password-protected live dashboard of every signal
  cli.py        the `ipl` command
app.py          the app (Streamlit); T20 Trader.bat opens it
```

Data: [Cricsheet](https://cricsheet.org), see [data/SOURCE.md](data/SOURCE.md).

# Alpaca paper account check

The **Alpaca paper account check** workflow makes a read-only request to
`https://paper-api.alpaca.markets/v2/account`. It does not submit orders or
access a live account.

1. In the GitHub environment to test (`copilot` or `github-pages`), configure
   `ALPACA_API_KEY` and `ALPACA_SECRET_KEY` with your Alpaca **paper** API
   credentials. Never commit credentials or paste them into workflow logs.
2. Once this workflow is on the default branch, open **Actions > Alpaca paper
   account check > Run workflow**, select the environment, and run it.
   Environment branch restrictions and approvals still apply. Repeat for the
   other environment if needed.
3. Check the job result. Success means authentication worked and the returned
   account is active and unblocked; it does not verify market data, order
   placement, buying power, or a trading strategy.

For a local check, provide the same environment variables securely and run
`python scripts/check_alpaca_paper.py`. GitHub environment secrets are not
automatically available in a local shell.

## Daily paper trading

The separate **Daily Alpaca paper trading** workflow runs at 15:15 UTC on
weekdays (10:15 or 11:15 a.m. Eastern, depending on daylight saving time).
It also supports manual runs from the default branch. Once the workflow is on
the default branch, its schedule is active and uses the `copilot` environment's
paper credentials. Use a dedicated paper account with no concurrent manual
trading or other bots.

The execution layer reads `docs/data.json`; it does not calculate indicators.
It requires the prior trading session's underlying price bar and data gathered
after that session's close, with the options request completed before the next
regular session opens. The pipeline records those timestamps; older rows cannot
be traded. These timestamps do not verify when the provider last updated each
quote. If fresh data is missing, trading stops rather than using stale signals.
The scheduled analysis must finish and publish its results before the next
trading run.

- HIGH-reliability UP signals buy up to 1% of equity per session. Repeated
  signals may add to a position, up to 5% of equity per ticker.
- HIGH-reliability DOWN signals sell the entire reconciled bot-owned position.
  Other signals do not place orders. Higher sentiment scores get buy priority.
- New buy orders are limited by cash, buying power, and a 75%-of-equity gross
  portfolio target, accounting for all existing positions. These are estimates
  at order time, not guarantees: market prices and equity can change.
- Only active, tradable, fractional US stocks are bought, using day market
  orders. No shorts, options orders, or live-account endpoint are supported.
- Alpaca fill history and bot client order IDs are reconciled against current
  positions. Tickers with any non-bot fill history, or mismatched quantities,
  are skipped. Existing open orders stop the run; reruns use the same order ID
  for each ticker and signal session to avoid duplicate orders.

The bot stops placing orders five minutes before the regular session closes,
including early-close days. A failed run can have submitted some orders already:
review the Alpaca paper dashboard and resolve any open orders before rerunning.
Order submission is not a guarantee of execution. Alpaca's account and order
history, not GitHub logs, are the source of truth for fills.

The existing HIGH label is an options-sentiment classification, not a validated
daily trading strategy or probability. Signal confidence is unavailable until a
forward-looking model has been validated. Missing sentiment inputs are still
imputed at the neutral midpoint; the existing trading rules are unchanged.
There are no stop-loss or profit-taking orders.
To stop future scheduled runs, disable **Daily Alpaca paper trading** in
GitHub Actions; also inspect any already-running job and open orders in Alpaca.

## Research and data collection

Run the exploratory historical comparison with:

```sh
python scripts/research_signal_study.py --split 2026-09-01 --cost-bps 10
```

It compares HIGH sentiment, HIGH sentiment plus positive 21–35-day price
momentum, and HIGH sentiment plus an upward PDF estimate. It purges development
outcomes crossing the split and compares each selection with the same-date,
same-expiration eligible universe. The 10 basis points are an illustrative
round-trip cost, not a quotation of Alpaca's fees. Returns are equal-weighted by
signal date, not simulated account returns. Net excess subtracts the assumed
cost from the strategy but not from its matched-universe benchmark.

Historical `logged_at` values are assumed UTC and mapped to New York trading
dates; this cannot establish when quotes or indicator values were available.
The study excludes weekends and published 2026–2028 NYSE holidays and stops if
asked to process another year without an updated holiday calendar. Historical
indicators can have been recomputed later, expiration prices can be stale, and
missing outcomes or ticker histories can bias the sample. Observations overlap;
they are not independent trades. The entry price is a recorded snapshot rather
than the bot's next-session fill, and the exit is an expiration-price proxy,
not the bot's actual sell rule. Do not treat this as a portfolio backtest or
use its results to enable a trading rule without further validation.

Scheduled analysis runs archive separate `research/snapshots/<run>-<attempt>.json`
files in the repository containing the newly generated indicator rows and their
capture times. These files contain market/indicator data, not account orders,
and are public if the repository is public. New rows also record the underlying
bar date and open/high/low alongside the existing price and volume, plus option
request completion time. Provider quote age and price-adjustment details still
need independent verification. To evaluate the actual bot, collect historical
next-session prices at execution time and reconcile its Alpaca fills, fees,
cash, positions, and outstanding orders. Compare against a 75%-stock / 25%-cash
benchmark using point-in-time universe membership and a later untouched period.

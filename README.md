# predicted-options-all-week-01

[![make.fun · predicted-options-all-week-01](https://make.fun/badge/predicted-options-all-week-01.svg)](https://make.fun/bounty/predicted-options-all-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-options-all-week-01)
[![rank](https://make.fun/badge/predicted-options-all-week-01/tronolllanj-creator/predicted-options-all-week-01/rank.svg)](https://make.fun/bounty/predicted-options-all-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-options-all-week-01)
[![reward](https://make.fun/badge/predicted-options-all-week-01/tronolllanj-creator/predicted-options-all-week-01/reward.svg)](https://make.fun/bounty/predicted-options-all-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-options-all-week-01)
## Willow Theta Guard

Willow Theta Guard is a cautious, live options paper-trading bot engineered for the `predicted.gg` five-session NYSE options race covering December 28, 2026 through January 4, 2027. It targets an annualized MPPM (Mean-Variance Penalized Performance Measure) scoring objective with $\gamma=10$ over five trading-day splits (252 periods/year), heavily penalizing volatility while requiring positive cash-par performance and strict drawdown control.

### Core Strategy & Rules

- **Long Premium Only (Defined Risk):** Never naked short options, never sell to open. Total premium at risk is strictly capped at 2.5% of the $100,000 USD paper equity, with a per-underlying cap of 1.2%.
- **Trend Direction:** Direction is governed by underlying trend analysis (fast EMA 12 versus slow EMA 48, confirmed by 24-bar momentum). Long calls in a clear uptrend, long puts in a clear downtrend, flat otherwise.
- **Contract Selection:** Prefers expiries at least 10 days past the deadline (Deribit late-January 2027, US listed `2027-01-15`) and near-the-money strikes (moneyness within 6%) to minimize theta bleed and spread costs.
- **Execution:** Entry orders are sliced into small quantities spread over cycles (at least 10 fills required). Alpaca OPRA US-listed options trade exclusively during regular NYSE hours (9:30-16:00 NY time) with spreads constrained under 10% of mid. Deribit USDC crypto options trade 24/7.
- **Risk Management & Exits:** Exit decisions trigger on premium take-profit (+60%) or stop-loss (-45%). A peak-equity guard flattens positions and pauses new entries for 24 hours if equity falls >1.5% below its peak. A complete final flatten initiates 60 minutes prior to `DEADLINE_UTC` (`2027-01-04T21:30:00Z`).
- **Order Tagging:** Every race order is tagged `client_order_id` in the format `mf1.<commit8>.<n>` using `RACE_COMMIT8` and a persistent monotonic counter.

### Repository Structure

- `strategy.py`: Pure logic module containing EMA, momentum, realized volatility, trend direction, contract picking, premium budgeting, slicing, exit rules, and OCC symbol formatting.
- `bot.py`: Live runner handling HTTP polling (Coinbase, Stooq, Deribit, predicted.gg), order placement, state persistence, dry-run mode, and loop management.
- `main.py`: Sandbox entrypoint that copies `PREDICTED.json` to the designated output directory and prints a summary line.
- `backtest.py`: Offline simulator using historical Coinbase daily candles, Black-Scholes pricing approximations, spread/fee deductions, and MPPM gamma=10 scoring.

### Running the Bot

Set required environment variables and run the live bot loop or dry-run:

```bash
export CT_API_KEY="your_api_key"
export RACE_COMMIT8="abcdef01"
python bot.py --dry-run
python bot.py
```

### License

Distributed under the MIT License.

<sub>Powered by make.fun</sub>

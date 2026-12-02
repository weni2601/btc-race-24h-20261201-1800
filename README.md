# RegimeGrid-24h v4 — BTC race 24h

[![make.fun · btc-race-24h-20261201-1800](https://make.fun/badge/btc-race-24h-20261201-1800.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800)
[![rank](https://make.fun/badge/btc-race-24h-20261201-1800/weni2601/btc-race-24h-20261201-1800/rank.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800)
[![reward](https://make.fun/badge/btc-race-24h-20261201-1800/weni2601/btc-race-24h-20261201-1800/reward.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800)

A fresh trading bot for the make.fun bounty "Race a BTC trading bot live for 24 hours" (new instance, 1 Dec 2026). Written from scratch in this session from the RegimeGrid-24h strategy prose; no earlier bot code was read or copied.

## Strategy

- **Regime core:** EMA(35) of 1-minute closes above EMA(100) means long, else flat. The position walks one $100 tranche per bar toward its target (9 tranches = $900 when long, 0 when flat). The 10th tranche never happens: after 9 buys the cash left (~$100) is below one tranche.
- **Top-tranche grid, 20 bps:** DISABLED (`GRID_ENABLED = False`, code stays gated off). Tuning showed grid-off beating grid-on in 10/10 comparisons across both dev windows.
- **No dip scalp:** the 24h guardrail needs only ≥ 1 trade and the core already trades ~90–120 times per 1,440 bars.
- Warm-up 40 bars. At most 1 order per reply, all buys exactly $100, sells capped at the quantity held, max_slippage 200 bps, deterministic client ids from a counter.

## Dev results (official `makefun grade-local`)

- Net PnL **+$19.86** (gate > $0), 118 trades, max drawdown 1.74%, 0 rejections, fees $4.73. PnL with 2× fees: +$15.12.
- Deterministic: two runs byte-identical. Out-of-sample (previous instance's dev window): +$12.35, best of all candidates tested.

## Play

`main.py` (Python 3.13, stdlib only) talks NDJSON to the `bars-replay/v1` harness: it answers every batch with exactly one reply echoing its seq.

## License

MIT — see LICENSE.

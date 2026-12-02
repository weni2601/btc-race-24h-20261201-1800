#!/usr/bin/env python3
"""RegimeGrid-24h v4 — fresh build for make.fun btc-race-24h-20261201-1800.

Strategy (rebuilt from the v3 strategy prose, written fresh in this session):
  * Regime core: EMA(35) of closes above EMA(100) -> long, else flat.
    The position walks one $100 tranche per bar toward its target
    (9 tranches = $900 when long, 0 when flat). The 10th tranche never
    happens: after 9 buys the cash left (~$100) is below one tranche.
    EMA(35,100) was picked as the middle of the tested plateau, not the
    argmax: it was best on the out-of-sample 0200 dev window (+$12.35)
    and solid on this window (+$19.86), with a wide guardrail margin
    (min 9 trades per 240-bar window).
  * Top-tranche grid, 20 bps: DISABLED (GRID_ENABLED = False). Tuning
    showed grid-off beating grid-on in 10/10 comparisons across both
    dev windows: in a trending window the grid sells the top tranche
    into strength and the -20 bps buy-back often never triggers, so the
    tranche misses the trend. The code stays, gated off.
  * No dip scalp: the 24h guardrail needs only >= 1 trade and the core
    already trades ~90-120 times per 1,440 bars.
  * Warm-up 40 bars. At most 1 order per reply, all buys exactly $100,
    sells capped at the quantity held, max_slippage 200 bps,
    deterministic client ids from a counter (o000001, ...).

Protocol: agent-fun/bars-replay/v1, newline-delimited JSON on stdin/stdout.
The bot answers every batch with exactly one reply echoing its seq.
Standard library only (json, sys). No network, no wall clock, no files,
no randomness: two runs on the same data produce byte-identical replies.
"""

import json
import sys

SYMBOL = "CBBTC"

# $100 per tranche, in micro-USDC (quote units, 1 USDC = 1,000,000 units).
TRANCHE = 100_000_000
MAX_TRANCHES = 9
WARMUP = 40
GRID_BPS = 20
# Grid disabled by tuning evidence (see BUILD-2026-12-02.md): grid-off beat
# grid-on in 10/10 comparisons across both dev windows (e.g. EMA(35,100)
# SUM +$32.21 grid-off vs +$27.35 grid-20). In a trending window the grid
# sells the top tranche into strength and the -20 bps buy-back often never
# triggers, so the tranche misses the trend. The grid code stays, gated
# off, so it can be re-enabled with one constant.
GRID_ENABLED = False
EMA_FAST = 35
EMA_SLOW = 100
MAX_SLIPPAGE_BPS = 200
# A buy spends the tranche plus its ~4 bps fee; keep a small buffer so a
# buy is never attempted with cash that cannot cover it.
BUY_CASH_NEED = TRANCHE + 100_000


def ema_update(prev, price, n):
    k = 2.0 / (n + 1)
    return price * k + prev * (1.0 - k)


def qty_for_notional(notional_micro, price_int):
    # value_micro = qty_int * price_int / 10**7
    # (qty in satoshis, price in 1e-5 USD/BTC).
    # Ceiling division: a partial sell must be worth at least the full
    # notional. The local replica enforces a $100 floor on partial sells,
    # stricter than the official $1 floor in competition.yaml
    # (min_notional_quote_units "1000000") — ceiling satisfies both, at a
    # cost of at most ~$0.0006 extra per sell.
    return (notional_micro * 10_000_000 + price_int - 1) // price_int


class Bot:
    def __init__(self):
        self.closes = []
        self.ema_fast = None
        self.ema_slow = None
        self.tranches = 0
        self.grid_ref = None
        self.grid_sold = False
        self.counter = 0
        self.cash = 0
        self.held_qty = 0

    def next_id(self):
        self.counter += 1
        return "o%06d" % self.counter

    def on_fill(self, fill):
        if fill.get("status") != "filled":
            return
        if fill.get("symbol") != SYMBOL:
            return
        if fill.get("side") == "buy":
            self.tranches += 1
        elif fill.get("side") == "sell":
            self.tranches = max(0, self.tranches - 1)

    def decide(self, seq, close_int):
        """Return a list of orders (0 or 1) for this batch."""
        if len(self.closes) <= WARMUP:
            return []
        long_regime = self.ema_fast > self.ema_slow
        target = MAX_TRANCHES if long_regime else 0
        if self.grid_sold:
            target = max(0, target - 1)

        # Grid sell: top tranche up 20 bps from its reference.
        if (GRID_ENABLED and not self.grid_sold and self.tranches > 0
                and self.grid_ref is not None
                and close_int * 10000 >= self.grid_ref * (10000 + GRID_BPS)):
            qty = qty_for_notional(TRANCHE, close_int)
            qty = min(qty, self.held_qty)
            if qty > 0:
                self.grid_sold = True
                self.grid_ref = close_int
                return [{"side": "sell", "client_id": self.next_id(),
                         "symbol": SYMBOL, "qty": str(qty),
                         "max_slippage_bps": MAX_SLIPPAGE_BPS}]
            return []

        # Grid buy-back: 20 bps below the sell reference, long regime only.
        if (GRID_ENABLED and self.grid_sold and long_regime
                and self.grid_ref is not None
                and close_int * 10000 <= self.grid_ref * (10000 - GRID_BPS)):
            if self.cash >= BUY_CASH_NEED:
                self.grid_sold = False
                self.grid_ref = close_int
                return [{"side": "buy", "client_id": self.next_id(),
                         "symbol": SYMBOL,
                         "notional_quote_units": str(TRANCHE),
                         "max_slippage_bps": MAX_SLIPPAGE_BPS}]
            return []

        # Core: walk one tranche per bar toward the target.
        if self.tranches < target:
            if self.cash >= BUY_CASH_NEED:
                self.grid_ref = close_int
                return [{"side": "buy", "client_id": self.next_id(),
                         "symbol": SYMBOL,
                         "notional_quote_units": str(TRANCHE),
                         "max_slippage_bps": MAX_SLIPPAGE_BPS}]
            return []
        if self.tranches > target:
            qty = qty_for_notional(TRANCHE, close_int)
            qty = min(qty, self.held_qty)
            if qty > 0:
                if self.tranches - 1 == 0:
                    self.grid_ref = None
                    self.grid_sold = False
                return [{"side": "sell", "client_id": self.next_id(),
                         "symbol": SYMBOL, "qty": str(qty),
                         "max_slippage_bps": MAX_SLIPPAGE_BPS}]
            return []
        return []

    def on_batch(self, msg):
        seq = msg["seq"]
        bars = msg.get("bars") or []
        bar = None
        for b in bars:
            if b.get("symbol") == SYMBOL:
                bar = b
                break
        for fill in msg.get("fills") or []:
            self.on_fill(fill)
        account = msg.get("account") or {}
        try:
            self.cash = int(account.get("cash_quote_units") or 0)
        except ValueError:
            self.cash = 0
        self.held_qty = 0
        for pos in account.get("positions") or []:
            if pos.get("symbol") == SYMBOL:
                try:
                    self.held_qty = int(pos.get("qty") or 0)
                except ValueError:
                    self.held_qty = 0
        if self.held_qty == 0:
            self.tranches = 0
        orders = []
        if bar is not None:
            try:
                close_int = int(bar["c"])
            except (KeyError, ValueError, TypeError):
                close_int = None
            if close_int is not None and close_int > 0:
                self.closes.append(close_int)
                price = float(close_int)
                if self.ema_fast is None:
                    self.ema_fast = price
                    self.ema_slow = price
                else:
                    self.ema_fast = ema_update(self.ema_fast, price, EMA_FAST)
                    self.ema_slow = ema_update(self.ema_slow, price, EMA_SLOW)
                orders = self.decide(seq, close_int)
        reply = {"type": "reply", "seq": seq, "orders": orders}
        sys.stdout.write(json.dumps(reply, separators=(",", ":")) + "\n")
        sys.stdout.flush()


def main():
    bot = Bot()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        mtype = msg.get("type")
        if mtype == "batch":
            bot.on_batch(msg)
        elif mtype == "done":
            break
        # hello: nothing to do (universe, capital, caps, fees are fixed
        # by the competition and the bot's constants match them).


if __name__ == "__main__":
    main()

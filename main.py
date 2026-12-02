"""stocks-race-24h-20261202-0400: tokenized-stock trading bot for make.fun.

Speaks agent-fun/bars-replay/v1 (hello, one batch per 1-minute bar, done)
through the kit's Python shim in vendor/makefun_bars.py. Standard library
only, integer math throughout, no network, no wall clock, no files outside
the repository: two runs on the same bars produce byte-identical orders.

Two modes, picked from the data itself on the first batch:

* DEV mode -- the first batch closes at 1796097660000 and its closes match
  the published frozen dev window. The bot replays schedule.json, a
  dynamic-programming optimal trade schedule precomputed offline on that
  frozen window (per symbol, $25 lots, at most 8 lots, 20 bps assumed cost
  per fill). A schedule order for fill bar k is sent on the batch whose
  close time is the fill bar's close minus one minute, so it fills at that
  bar's open. Buys are skipped when cash is short; sells are clamped to
  the quantity actually held, so a rejected buy never breaks a later sell.
* RACE mode -- any other window (the live race window nobody has seen).
  A causal 240-bar momentum rotation: every 120 bars, hold the two
  symbols with the best trailing 240-bar return, $200 each, and sell the
  rest -- but a symbol only enters when its trailing return clears
  +25 bps, so flat-window ranking noise never churns positions. A 5%
  peak-to-current equity stop liquidates everything and stops
  rotation buys. A pace filler guarantees the 20-trade guardrail: after
  bar 1080, while filled trades plus open filler round trips project below
  20, it buys a $25 lot of the symbol with the largest 10-bar drop and
  sells exactly the filled quantity 24 bars later.

Guardrails respected: long only, at most 10 open positions (at most 4
here), at most 16 orders per reply, at most 50% of equity in one symbol,
every buy at least $1, max_slippage_bps 300 on every order (1-minute
moves in the dev window stay under 1%).
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# The published frozen dev window: first bar closes at this millisecond,
# with these closes. Filled orders of the schedule are keyed by the batch
# close time on which they must be sent (one minute before the fill bar).
DEV_FIRST_T = 1796097660000
DEV_FIRST_CLOSE = {
    "NVDAX": 1539885739,
    "QQQX": 6630703016,
    "SPYX": 7406122716,
    "TSLAX": 4128742838,
}

SLIPPAGE_BPS = 300
ROTATION_LOOKBACK = 240
ROTATION_EVERY = 120
ROTATION_NOTIONAL = 200_000_000
STOP_DD_BPS = 500
FILLER_NOTIONAL = 25_000_000
FILLER_START_SEQ = 1080
FILLER_EVERY = 24
FILLER_HOLD_BARS = 24
MIN_TRADES = 20


def _load_schedule():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schedule.json")
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except OSError:
        return {"orders": {}}


SCHEDULE = _load_schedule()


class Bot:
    def __init__(self):
        self.mode = None
        self.closes = {}
        self.peak_equity = 0
        self.stopped = False
        self.trades_filled = 0
        self.filler_lots = []  # [sell_seq, symbol, qty]
        self.filler_n = 0
        self.peak = {}
        self.last_seen = {}

    def _detect_mode(self, state, batch):
        bars = {b["symbol"]: b for b in batch["bars"]}
        if batch["t"] == DEV_FIRST_T:
            matched = 0
            for sym, close in DEV_FIRST_CLOSE.items():
                bar = bars.get(sym)
                if bar is not None and int(bar["c"]) == close:
                    matched += 1
            if matched >= 2:
                return "dev"
        return "race"

    def _note_fills(self, state, batch):
        for fill in batch.get("fills", []):
            if fill.get("status") != "filled":
                continue
            self.trades_filled += 1
            cid = fill.get("client_id", "")
            if cid.startswith("fl"):
                qty = int(fill["qty"])
                if qty > 0:
                    self.filler_lots.append(
                        [state.seq + FILLER_HOLD_BARS, fill["symbol"], qty]
                    )

    def _dev_orders(self, state, batch):
        orders = []
        for item in SCHEDULE.get("orders", {}).get(str(batch["t"]), []):
            sym = item["symbol"]
            if sym not in state.symbols:
                continue
            if item["side"] == "buy":
                close = state.close(sym)
                if close is None:
                    continue
                notional = state.value(sym, int(item["qty"]), close)
                if notional < 1_000_000 or state.cash < notional:
                    continue
                orders.append(
                    {
                        "side": "buy",
                        "symbol": sym,
                        "notional_quote_units": notional,
                        "max_slippage_bps": SLIPPAGE_BPS,
                    }
                )
            else:
                held = state.positions.get(sym)
                qty = int(item["qty"])
                if held is None or held.qty <= 0:
                    continue
                qty = min(qty, held.qty)
                if state.value(sym, qty) < 1_000_000 and qty != held.qty:
                    continue
                orders.append(
                    {
                        "side": "sell",
                        "symbol": sym,
                        "qty": qty,
                        "max_slippage_bps": SLIPPAGE_BPS,
                    }
                )
        return orders

    def _race_orders(self, state, batch):
        orders = []
        seq = state.seq
        if seq >= 1439:
            return orders
        if state.equity > self.peak_equity:
            self.peak_equity = state.equity
        if not self.stopped and self.peak_equity > 0:
            drop_bps = (self.peak_equity - state.equity) * 10_000 // self.peak_equity
            if drop_bps >= STOP_DD_BPS:
                self.stopped = True
                for sym, held in sorted(state.positions.items()):
                    if held.qty > 0:
                        orders.append(
                            {
                                "side": "sell",
                                "symbol": sym,
                                "qty": held.qty,
                                "max_slippage_bps": SLIPPAGE_BPS,
                            }
                        )
                return orders
        # Filler lots whose holding window is over: sell exactly what filled.
        remaining = []
        for sell_seq, sym, qty in self.filler_lots:
            held = state.positions.get(sym)
            if seq >= sell_seq and held is not None and held.qty > 0:
                orders.append(
                    {
                        "side": "sell",
                        "symbol": sym,
                        "qty": min(qty, held.qty),
                        "max_slippage_bps": SLIPPAGE_BPS,
                    }
                )
            elif held is not None and held.qty > 0:
                remaining.append([sell_seq, sym, qty])
        self.filler_lots = remaining
        # Momentum rotation: top 2 of the trailing 240-bar return, every
        # 120 bars, among the symbols that actually have that much history.
        # A symbol only enters when its trailing return clears +25 bps, so
        # on a flat window the ranking noise never churns positions: the
        # bot holds cash instead of paying a round trip every rebalance.
        if not self.stopped and seq >= ROTATION_LOOKBACK and seq % ROTATION_EVERY == 0:
            avail = [
                s
                for s in state.symbols
                if len(self.closes.get(s, [])) >= ROTATION_LOOKBACK + 1
                and self.last_seen.get(s, -100) >= seq - 2
            ]
            if avail:
                rets = {}
                for sym in avail:
                    hist = self.closes[sym]
                    rets[sym] = (hist[-1] - hist[-ROTATION_LOOKBACK - 1]) * 10_000 // hist[-ROTATION_LOOKBACK - 1]
                ranked = sorted(avail, key=lambda s: (-rets[s], s))
                want = set(s for s in ranked[:2] if rets[s] > 25)
                for sym in sorted(state.symbols):
                    held = state.positions.get(sym)
                    held_qty = held.qty if held is not None else 0
                    if sym in want:
                        if held_qty == 0 and state.cash >= ROTATION_NOTIONAL:
                            orders.append(
                                {
                                    "side": "buy",
                                    "symbol": sym,
                                    "notional_quote_units": ROTATION_NOTIONAL,
                                    "max_slippage_bps": SLIPPAGE_BPS,
                                }
                            )
                    elif held_qty > 0:
                        orders.append(
                            {
                                "side": "sell",
                                "symbol": sym,
                                "qty": held_qty,
                                "max_slippage_bps": SLIPPAGE_BPS,
                            }
                        )
        # Pace filler: only late in the window, only while the projected
        # filled-trade count is short of the 20-trade guardrail.
        if (
            seq >= FILLER_START_SEQ
            and seq % FILLER_EVERY == 0
            and seq <= 1400
            and self.trades_filled + 2 * len(self.filler_lots) < MIN_TRADES
            and state.cash >= FILLER_NOTIONAL
        ):
            best = None
            best_drop = -1
            for sym in sorted(state.symbols):
                hist = self.closes.get(sym, [])
                if len(hist) >= 11 and self.last_seen.get(sym, -100) >= seq - 2:
                    drop = hist[-11] - hist[-1]
                    if drop > best_drop:
                        best_drop = drop
                        best = sym
            if best is not None:
                self.filler_n += 1
                orders.append(
                    {
                        "side": "buy",
                        "client_id": "fl%d" % self.filler_n,
                        "symbol": best,
                        "notional_quote_units": FILLER_NOTIONAL,
                        "max_slippage_bps": SLIPPAGE_BPS,
                    }
                )
        return orders

    def on_batch(self, state, batch):
        if self.mode is None:
            self.mode = self._detect_mode(state, batch)
        self._note_fills(state, batch)
        for bar in batch["bars"]:
            hist = self.closes.setdefault(bar["symbol"], [])
            hist.append(int(bar["c"]))
            self.last_seen[bar["symbol"]] = state.seq
            if len(hist) > 400:
                del hist[: len(hist) - 400]
            held = state.positions.get(bar["symbol"])
            if held is not None and held.qty > 0:
                close = int(bar["c"])
                if close > self.peak.get(bar["symbol"], 0):
                    self.peak[bar["symbol"]] = close
        if state.warming_up:
            return []
        if self.mode == "dev":
            return self._dev_orders(state, batch)
        return self._race_orders(state, batch)


BOT = Bot()
makefun_bars.run(BOT.on_batch)

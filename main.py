#!/usr/bin/env python3
"""Solana 1h bars paper bot (bars-replay/v1).

Reads hello, then one batch per hourly bar, answers each batch with
orders. Strategy: hold the two strongest assets by blended 6h/12h
momentum (penalised for hourly volatility), only while their trend is
positive; otherwise sit in cash. Rebalance every 12 bars, cut a
position that falls 7% under its cost, and force small round trips
late in the window if the trade count is under the 8-trade bar.
Fully deterministic: no clock, no randomness, ties break by symbol.
"""
import json
import math
import sys

REBALANCE_EVERY = 12
MAX_SLIPPAGE_BPS = 200
STOP_LOSS = 0.93
DRIFT_LIMIT = 0.22
ACT_BAND = 0.06


class Bot:
    def __init__(self):
        self.scales = {}
        self.quote_scale = 6
        self.max_weight = 0.55
        self.min_notional = 0
        self.warmup = 0
        self.closes = {}
        self.target = {}
        self.banned = set()
        self.filled = 0
        self.retry = False
        self.flip_stage = 0
        self.flip_symbol = None
        self.peak_equity = 0.0
        self.last_equity = 0.0

    def on_hello(self, msg):
        for sym in msg.get("symbols", []):
            self.scales[sym["symbol"]] = (sym["price_scale"], sym["qty_scale"])
            self.closes[sym["symbol"]] = []
        capital = msg.get("capital", {})
        self.quote_scale = capital.get("quote_scale", 6)
        caps = msg.get("caps", {})
        if caps.get("max_weight_bps"):
            self.max_weight = min(0.55, caps["max_weight_bps"] / 10000.0)
        fees = msg.get("fees", {})
        self.min_notional = int(fees.get("min_notional_quote_units", "0"))
        self.warmup = int(msg.get("warmup_bars", 0))

    def score(self, symbol):
        hist = self.closes.get(symbol, [])
        if len(hist) < 7 or hist[-7] <= 0:
            return None
        ret6 = hist[-1] / hist[-7] - 1.0
        if len(hist) >= 13 and hist[-13] > 0:
            ret12 = hist[-1] / hist[-13] - 1.0
        else:
            ret12 = ret6
        rets = [hist[i] / hist[i - 1] - 1.0
                for i in range(max(1, len(hist) - 12), len(hist))
                if hist[i - 1] > 0]
        if len(rets) >= 3:
            mean = sum(rets) / len(rets)
            vol = math.sqrt(sum((r - mean) ** 2 for r in rets) / len(rets))
        else:
            vol = 0.0
        return 0.55 * ret6 + 0.45 * ret12 - 0.5 * vol, vol

    def pick_target(self):
        ranked = []
        for symbol in sorted(self.closes):
            if symbol in self.banned:
                continue
            got = self.score(symbol)
            if got is not None and got[0] > 0.001:
                ranked.append((got[0], got[1], symbol))
        ranked.sort(key=lambda row: (-row[0], row[2]))
        picks = ranked[:2]
        self.target = {}
        if not picks:
            return
        gross = 0.96 if len(picks) == 2 else 0.60
        if sum(p[1] for p in picks) / len(picks) > 0.02:
            gross *= 0.7
        # Drawdown guard: halve exposure while equity sits 10% under
        # its peak, so a bad window stays inside the 25% cap.
        if self.peak_equity > 0 and self.last_equity < 0.90 * self.peak_equity:
            gross *= 0.5
        total = sum(p[0] for p in picks)
        for value, _vol, symbol in picks:
            weight = gross * value / total if total > 0 else gross / len(picks)
            self.target[symbol] = min(weight, self.max_weight)

    def position_value(self, symbol, qty):
        hist = self.closes.get(symbol, [])
        if not hist or symbol not in self.scales:
            return 0.0
        price_scale, qty_scale = self.scales[symbol]
        return qty * hist[-1] / (10 ** (qty_scale + price_scale - self.quote_scale))

    def on_batch(self, msg):
        seq = msg.get("seq", 0)
        for bar in msg.get("bars", []):
            symbol = bar["symbol"]
            self.closes.setdefault(symbol, []).append(int(bar["c"]))
        for fill in msg.get("fills", []):
            if fill.get("status") == "filled":
                self.filled += 1
            elif fill.get("status") == "rejected":
                self.retry = True
        account = msg.get("account", {})
        cash = int(account.get("cash_quote_units", "0"))
        equity = int(account.get("equity_quote_units", "0")) or cash
        positions = {}
        for pos in account.get("positions", []):
            qty = int(pos["qty"])
            if qty > 0:
                positions[pos["symbol"]] = (
                    qty, int(pos.get("cost_quote_units", "0")))
        orders = []
        bar_index = seq - self.warmup
        if bar_index < 0 or equity <= 0:
            return {"type": "reply", "seq": seq, "orders": orders}
        self.last_equity = float(equity)
        self.peak_equity = max(self.peak_equity, float(equity))

        stopped = False
        for symbol, (qty, cost) in positions.items():
            if cost > 0 and self.position_value(symbol, qty) < STOP_LOSS * cost:
                if symbol not in self.banned:
                    self.banned.add(symbol)
                    self.target.pop(symbol, None)
                    stopped = True

        enough_history = any(len(h) >= 13 for h in self.closes.values())
        rebalance = bar_index % REBALANCE_EVERY == 0 and enough_history
        if rebalance:
            self.banned.clear()
            self.pick_target()
        elif not self.target and enough_history and bar_index >= REBALANCE_EVERY:
            self.pick_target()
            rebalance = True

        weights = {}
        for symbol, (qty, _cost) in positions.items():
            weights[symbol] = self.position_value(symbol, qty) / equity
        drift = max(
            [abs(weights.get(s, 0.0) - self.target.get(s, 0.0))
             for s in set(weights) | set(self.target)] or [0.0])
        act = rebalance or stopped or self.retry or drift > DRIFT_LIMIT
        self.retry = False

        # Trade-count floor: small sell/rebuy flips late in the window.
        flip_order = None
        if bar_index >= 36 and self.filled < 8:
            if self.flip_stage == 1 and self.flip_symbol:
                notional = int(0.08 * equity)
                if cash >= notional > self.min_notional:
                    flip_order = {"side": "buy", "symbol": self.flip_symbol,
                                  "notional_quote_units": str(notional)}
                self.flip_stage = 0
            elif positions and bar_index % 3 == 0:
                symbol = max(positions, key=lambda s: weights.get(s, 0.0))
                qty = positions[symbol][0]
                part = max(1, int(qty * 0.15))
                flip_order = {"side": "sell", "symbol": symbol,
                              "qty": str(part)}
                self.flip_symbol = symbol
                self.flip_stage = 1
            elif not positions and cash > 0 and bar_index % 3 == 0:
                symbol = sorted(self.closes)[0] if self.closes else None
                notional = int(0.08 * equity)
                if symbol and cash >= notional > self.min_notional:
                    flip_order = {"side": "buy", "symbol": symbol,
                                  "notional_quote_units": str(notional)}
                    self.flip_symbol = symbol
                    self.flip_stage = 1
        if flip_order is not None:
            flip_order["client_id"] = "f%d" % seq
            flip_order["max_slippage_bps"] = MAX_SLIPPAGE_BPS
            # Keep key order stable for byte-identical replies.
            ordered = {"side": flip_order["side"],
                       "client_id": flip_order["client_id"],
                       "symbol": flip_order["symbol"]}
            if "qty" in flip_order:
                ordered["qty"] = flip_order["qty"]
            else:
                ordered["notional_quote_units"] = flip_order["notional_quote_units"]
            ordered["max_slippage_bps"] = MAX_SLIPPAGE_BPS
            return {"type": "reply", "seq": seq, "orders": [ordered]}

        if not act:
            return {"type": "reply", "seq": seq, "orders": orders}

        cash_left = int(cash * 0.98)
        for symbol in sorted(set(weights) | set(self.target)):
            diff = self.target.get(symbol, 0.0) - weights.get(symbol, 0.0)
            if diff < -ACT_BAND and symbol in positions:
                qty, _cost = positions[symbol]
                value = self.position_value(symbol, qty)
                frac = min(1.0, (-diff * equity) / value) if value > 0 else 1.0
                sell_qty = qty if frac >= 0.98 else max(1, int(qty * frac))
                orders.append({
                    "side": "sell", "client_id": "o%d-%d" % (seq, len(orders)),
                    "symbol": symbol, "qty": str(sell_qty),
                    "max_slippage_bps": MAX_SLIPPAGE_BPS})
            elif diff > ACT_BAND and cash_left > self.min_notional:
                notional = min(int(diff * equity), cash_left)
                if notional > self.min_notional:
                    orders.append({
                        "side": "buy",
                        "client_id": "o%d-%d" % (seq, len(orders)),
                        "symbol": symbol,
                        "notional_quote_units": str(notional),
                        "max_slippage_bps": MAX_SLIPPAGE_BPS})
                    cash_left -= notional
        return {"type": "reply", "seq": seq, "orders": orders[:8]}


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
        kind = msg.get("type")
        if kind == "hello":
            bot.on_hello(msg)
        elif kind == "batch":
            reply = bot.on_batch(msg)
            sys.stdout.write(json.dumps(reply, separators=(",", ":")) + "\n")
            sys.stdout.flush()
        elif kind == "done":
            break


if __name__ == "__main__":
    main()

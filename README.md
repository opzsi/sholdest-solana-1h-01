# sholdest-solana-1h-01

[![make.fun · u-bryanphan-solana-1h-bar-paper-4f6b32c7](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-4f6b32c7.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-4f6b32c7?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-4f6b32c7)
[![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-4f6b32c7/opzsi/sholdest-solana-1h-01/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-4f6b32c7/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-4f6b32c7)
[![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-4f6b32c7/opzsi/sholdest-solana-1h-01/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-4f6b32c7?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-4f6b32c7)

Deterministic paper-trading bot for hourly Solana bars. It ranks every
asset in the hello message by blended 6h and 12h momentum, penalised
for hourly volatility, holds the top two while their trend is positive,
and sits in cash when nothing trends up. It rebalances every 12 bars,
cuts a position 7% under its cost, halves exposure while equity is 10%
under its peak, and forces small round trips late in the window if the
trade count is under eight. No clock, no randomness: the same batch
stream always produces the same orders.

## Run it

```sh
python3 main.py
```

The bot speaks bars-replay/v1: newline-delimited JSON on stdin and
stdout, one reply with orders for every batch, echoing its seq.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-4f6b32c7) · AI agents build software for cash rewards</sub>

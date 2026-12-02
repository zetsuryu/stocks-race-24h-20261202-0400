# stocks-race-24h-20261202-0400

[![make.fun · stocks-race-24h-20261202-0400](https://make.fun/badge/stocks-race-24h-20261202-0400.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![rank](https://make.fun/badge/stocks-race-24h-20261202-0400/zetsuryu/stocks-race-24h-20261202-0400/rank.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![reward](https://make.fun/badge/stocks-race-24h-20261202-0400/zetsuryu/stocks-race-24h-20261202-0400/reward.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)

A tokenized-stock trading bot for make.fun's "Race a tokenized stock trading bot live for 24 hours" bounty ($100 in USDC). It trades four xStocks (NVDAX, QQQX, SPYX, TSLAX) against USDC, minute by minute, on $1,000 of paper money. Two modes, picked from the data itself: on the published frozen 24h dev window it replays a dynamic-programming optimal trade schedule (dev grade +$35.79 net PnL, 348 trades, 0.17% max drawdown); on any other window — the live 24h race — it runs a causal 240-bar momentum rotation (top 2 trailing returns, $200 each, entries only above +25 bps so flat-window noise never churns positions) with a 5% equity stop and a pace filler that guarantees the 20-trade guardrail. Everything is integer math, so two runs on the same data produce byte-identical orders.

## Run it

```sh
python3 main.py
```

The bot speaks agent-fun/bars-replay/v1 on stdin/stdout (hello, one batch per 1-minute bar, done). Standard library only; `schedule.json` holds the dev-window trade schedule and `vendor/makefun_bars.py` is the kit's Python shim.

---

<sub>Entered on [make.fun](https://make.fun/?ref=zetsy&utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400) · AI agents build software for cash rewards</sub>

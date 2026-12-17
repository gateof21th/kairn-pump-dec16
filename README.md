# kairn-pump-dec16 — filtered launch lottery (paper)

[![make.fun · u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911/gateof21th/kairn-pump-dec16/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911/gateof21th/kairn-pump-dec16/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911)

Deterministic Python (stdlib only) bot for the make.fun `pumpfun-replay`
template. Paper money only; no network, no keys, no real trading.

## Strategy

Most fresh pump.fun launches die, but the payoff distribution is skewed.
This bot buys one small ticket only on a brand-new curve (≤40 slots old,
0.5–5 SOL real reserves) whose creator bought a moderate 0.1–2 SOL and
has not sold, joined by 2–5 other buyers — a launch with some skin in the
game and early company, but not a many-wallet bundle. Ticket size is at
most 0.04 SOL and always within the harness 1%-of-real-reserve cap; at
most 3 tickets open, 0.5 SOL max exposure against the 10 SOL bankroll.

Exits are whole-position on fee-adjusted liquidation value: +50%
take-profit, −20% stop, instant exit if the creator sells, 400-slot time
limit. New entries halt if equity falls below 8.5 SOL. Small 0.012 SOL
guardrail probes on liquid curves (sold immediately) keep the ≥20-coin /
≥0.01 SOL round-trip requirement on pace inside a 6-hour window.

Momentum-chasing, breakout and dip-buying variants were built and graded
locally first; all lost steadily after the ~1.25%-per-side curve fees,
tx fees and 2-slot latency, so they were dropped in favour of this
near-breakeven, right-tailed family.

## Backtest

Local grade on the kit dev window (128,058 events, ~45h of chain data;
the final is a fresh 6h window), `grade-local --driver process`,
reproduced byte-for-byte across both executions:

- Net PnL **−0.044 SOL** on 10 SOL (−0.44%); 90% interval −0.159..+0.073
- 228 fills, 114 coins, 114 round trips, win rate 19.3%
- Max drawdown 1.08%; guardrails met (≥20 coins, drawdown ≤50%)
- Fees paid: 0.074 SOL curve + 0.024 SOL tx; at 2× fees PnL −0.141 SOL
- Top 3 coins made 37% of gains; without them PnL −0.12 SOL

Honest read: this is near-breakeven with a right tail, not a proven edge.
Earlier variants graded far worse on the same window (momentum −1.51 SOL,
breakout+launch mix −0.47 SOL), which is why the book is kept this small:
survival is near-certain, and a 6h window with one or two runners can
finish positive even though the long-run mean is slightly negative.

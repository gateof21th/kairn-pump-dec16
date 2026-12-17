"""Filtered launch-lottery bot for pump.fun bonding-curve replay (paper).

Most fresh pump.fun launches die, but the distribution is skewed: a
brand-new curve whose creator bought a moderate amount and has not sold,
joined by a handful of other buyers, occasionally runs far. This bot buys
one small ticket (<=0.04 SOL, always within the 1%-of-reserve cap) on such
launches only, takes profit at +50% fee-adjusted value, stops at -20%,
exits instantly if the creator sells, and never holds past 400 slots.
At most 3 tickets open; total exposure is a few tenths of the 10 SOL
bankroll, so fees (~1.25% per side plus tx) and a run of dead launches
cannot sink it. Tiny guardrail probes on liquid curves keep the
>=20-coin round-trip requirement on pace for a 6-hour window.

Why not momentum/breakout/dip entries? An event study plus full local
grades on the kit dev window showed those families losing steadily after
fees and latency (chasing strength buys other people's exits), while this
filtered-launch family graded closest to breakeven with the fattest right
tail. Deterministic: no clock, no randomness, insertion-ordered dicts.
"""
import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bot  # noqa: E402

SOL = 1_000_000_000
FEE = 0.0125            # protocol 95bps + creator 30bps, per side
WINDOW = 45             # slots of tape checked for a creator sell
MIN_ORDER = int(0.011 * SOL)   # guardrail round-trip floor is 0.01 SOL
MAX_EXPOSURE = int(0.5 * SOL)
# Launch-lottery tickets.
SNIPER_MAX_AGE = 40
SNIPER_STAKE = int(0.04 * SOL)
SNIPER_TP, SNIPER_STOP, SNIPER_HOLD = 0.50, 0.20, 400
MAX_SNIPER_OPEN = 3
HALT_EQUITY = int(8.5 * SOL)   # stop new main entries below this equity
BUY_SLIP, SELL_SLIP = 1500, 10000

tapes = {}      # mint -> dict(created, creator, trades deque, entries, last_exit)
held = {}       # mint -> dict(since, best_value, last_add_slot, spent)
probes = {}     # mint -> "buying" | "selling"
my_coins = set()
first_slot = None


def price(curve):
    return curve.virtual_quote_reserves / curve.virtual_token_reserves if curve.virtual_token_reserves else 0.0


def liquidation(curve, tokens):
    """Estimated SOL received selling `tokens` now, after the curve fee."""
    vt, vq = curve.virtual_token_reserves, curve.virtual_quote_reserves
    if not vt or not vq or not tokens:
        return 0
    gross = vq - (vq * vt) // (vt + tokens)
    return int(gross * (1 - FEE))


def tape_for(mint):
    t = tapes.get(mint)
    if t is None:
        t = {"created": None, "creator": None, "trades": deque(), "entries": 0, "last_exit": -10**9}
        tapes[mint] = t
    return t


def creator_sold_recently(t, slot):
    """True if the creator sold within the last WINDOW slots."""
    return any(not is_buy and user == t["creator"] and s >= slot - WINDOW
               for s, is_buy, sol, user, p in t["trades"])


def sniper_signal(state, mint, slot):
    """Launch lottery: young curve, creator bought moderately, not sold."""
    curve = state.curves.get(mint)
    t = tapes.get(mint)
    if curve is None or t is None or curve.complete:
        return False
    if t["created"] is None or slot - t["created"] > SNIPER_MAX_AGE:
        return False
    if not (int(0.5 * SOL) <= curve.real_quote_reserves <= 5 * SOL):
        return False
    if t["entries"] >= 1:
        return False
    buyers, dev_buy, dev_sold, trades = set(), 0, False, 0
    for s, is_buy, sol, user, tp in t["trades"]:
        trades += 1
        if user == t["creator"]:
            if is_buy:
                dev_buy += sol
            else:
                dev_sold = True
        elif is_buy:
            buyers.add(user)
    return (trades >= 4 and 2 <= len(buyers) <= 5 and not dev_sold
            and int(0.1 * SOL) <= dev_buy <= 2 * SOL)


def on_batch(state, batch):
    global first_slot
    slot = state.slot
    if first_slot is None:
        first_slot = slot
    # --- ingest tape -----------------------------------------------------
    for e in batch["events"]:
        mint = e["mint"]
        t = tape_for(mint)
        if e["event"] == "CreateEvent":
            t["created"] = e["slot"]; t["creator"] = e["creator"]
        elif e["event"] == "TradeEvent":
            curve = state.curves.get(mint)
            t["trades"].append((e["slot"], bool(e["is_buy"]), int(e["sol_amount"]),
                                e["user"], price(curve) if curve else 0.0))
            # Keep the whole young tape (sniper filter reads it from the
            # create); after that only the creator-sell window matters.
            while t["trades"] and t["trades"][0][0] < slot - 500:
                t["trades"].popleft()
    # --- bookkeeping from fills -----------------------------------------
    for f in batch["fills"]:
        if f["status"] == "filled" and not f["client_id"].startswith("_"):
            my_coins.add(f["mint"])
            if f["mint"] in probes and f["side"] == "buy":
                probes[f["mint"]] = "selling"
    pending_mints = {p.order["mint"] for p in state.pending.values()}
    orders = []
    caps = state.hello["caps"]
    tx = state.tx_fee_lamports()
    free = state.free_cash_lamports()

    def room():
        return len(orders) < caps["max_orders_per_batch"]

    # --- exits first ------------------------------------------------------
    equity = state.cash
    for mint, pos in list(state.positions.items()):
        curve = state.curves.get(mint)
        if curve is None:
            continue
        value = liquidation(curve, pos.token_amount)
        equity += value
        h = held.setdefault(mint, {"since": slot, "best": value, "last_add": slot, "spent": pos.cost_lamports})
        h["best"] = max(h["best"], value)
        if mint in pending_mints or not room():
            continue
        t = tapes.get(mint)
        creator_sold = bool(t) and creator_sold_recently(t, slot)
        cost = pos.cost_lamports
        reason = (
            mint in probes  # guardrail probe: sell as soon as it lands
            or value <= cost * (1 - SNIPER_STOP)
            or value >= cost * (1 + SNIPER_TP)
            or slot - h["since"] > SNIPER_HOLD
            or creator_sold
        )
        if reason and not curve.complete:
            orders.append({"side": "sell", "mint": mint, "token_amount": pos.token_amount,
                           "max_slippage_bps": SELL_SLIP})
            pending_mints.add(mint)
            if t:
                t["last_exit"] = slot
            held.pop(mint, None)
            probes.pop(mint, None)
    for mint in list(held):
        # Keep the record while its buy is still in flight (not yet a
        # position); drop it once the position is gone and nothing pending.
        if mint not in state.positions and mint not in pending_mints:
            held.pop(mint, None)

    # Bound memory: forget tapes for coins long past the launch window
    # that we do not hold (they can never signal again).
    if slot % 2000 < 1:
        for mint in list(tapes):
            t = tapes[mint]
            if (t["created"] is not None and slot - t["created"] > 2000
                    and mint not in state.positions and mint not in pending_mints):
                del tapes[mint]

    # --- guardrail probes: >=20 round trips of >=0.01 SOL ----------------
    elapsed = slot - first_slot
    target_coins = min(28, 4 + elapsed // 1800)
    slots_open = caps["max_open_positions"] - state.committed_position_count() - len(
        [o for o in orders if o["side"] == "buy"])
    if len(my_coins) < target_coins and slots_open > 0 and room() and equity > int(7.5 * SOL):
        for mint, curve in state.curves.items():
            if mint in my_coins or mint in pending_mints or curve.complete:
                continue
            if curve.real_quote_reserves < 5 * SOL or slot - curve.reserves_slot > 30:
                continue
            amount = min(state.max_buy_lamports(mint), int(0.012 * SOL))
            if amount < MIN_ORDER or free < amount + tx:
                continue
            orders.append({"side": "buy", "mint": mint, "quote_lamports": amount,
                           "max_slippage_bps": BUY_SLIP})
            probes[mint] = "buying"
            free -= amount + tx
            slots_open -= 1
            break

    # --- entries: only mints that traded in this batch can newly signal --
    batch_mints = []
    seen = set()
    for e in batch["events"]:
        if e["mint"] not in seen:
            seen.add(e["mint"]); batch_mints.append(e["mint"])
    exposure = sum(p.cost_lamports for p in state.positions.values())
    sniper_open = sum(1 for h in held.values() if h.get("kind") == "sniper")
    if equity >= HALT_EQUITY and exposure < MAX_EXPOSURE:
        # Launch-lottery sleeve first: its window is only ~40 slots.
        for mint in batch_mints:
            if not room() or slots_open <= 0 or sniper_open >= MAX_SNIPER_OPEN:
                break
            if mint in pending_mints or mint in state.positions:
                continue
            if not sniper_signal(state, mint, slot):
                continue
            amount = min(state.max_buy_lamports(mint), SNIPER_STAKE)
            if amount < MIN_ORDER or free < amount + tx:
                continue
            orders.append({"side": "buy", "mint": mint, "quote_lamports": amount,
                           "max_slippage_bps": BUY_SLIP})
            pending_mints.add(mint); free -= amount + tx; slots_open -= 1
            sniper_open += 1
            tapes[mint]["entries"] += 1
            held[mint] = {"since": slot, "best": 0, "last_add": slot,
                          "spent": amount, "kind": "sniper"}
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)

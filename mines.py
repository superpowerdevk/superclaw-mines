#!/usr/bin/env python3
"""SuperClaw Mines — a provably-fair, dopamine-loop mines game skill.

Play-money by default (a persisted points balance). Each game commits a hashed
server seed up front; revealing it after the round lets the player verify the
mine layout was fixed before they picked — provably fair, not rigged.

Commands:
    python3 mines.py balance
    python3 mines.py start <bet> <mines>      # e.g. start 50 3   (mines 1-24)
    python3 mines.py pick <tile>              # tile 1-25
    python3 mines.py cashout
    python3 mines.py verify                   # reveal seeds to check the last game
    python3 mines.py setseed <client_seed>    # set your own client seed
    python3 mines.py reset                     # refill the play balance

State: ~/.superclaw-games/mines.json
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sys
from math import comb

STATE = os.path.expanduser("~/.superclaw-games/mines.json")
START_BALANCE = 1000.0
HOUSE_EDGE = 0.01           # 1% — shown to the player, not hidden
TILES = 25


# ---- state --------------------------------------------------------------
def _load() -> dict:
    try:
        with open(STATE) as f:
            return json.load(f)
    except Exception:
        return {"balance": START_BALANCE, "client_seed": "superclaw",
                "nonce": 0, "game": None, "last": None}


def _save(s: dict) -> None:
    try:
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        with open(STATE, "w") as f:
            json.dump(s, f)
    except Exception:
        pass


# ---- provably fair ------------------------------------------------------
def _mine_positions(server_seed: str, client_seed: str, nonce: int, num_mines: int) -> set:
    """Unbiased Fisher-Yates selection of mine tiles from an HMAC byte stream."""
    def stream():
        i = 0
        while True:
            h = hmac.new(server_seed.encode(),
                         f"{client_seed}:{nonce}:{i}".encode(), hashlib.sha256).digest()
            for b in h:
                yield b
            i += 1
    g = stream()
    tiles = list(range(TILES))
    picked = []
    for _ in range(num_mines):
        m = len(tiles)
        limit = 256 - (256 % m)              # rejection sampling => unbiased
        while True:
            b = next(g)
            if b < limit:
                break
        picked.append(tiles.pop(b % m))
    return set(picked)


def _multiplier(num_mines: int, safe_picks: int) -> float:
    if safe_picks == 0:
        return 1.0
    fair = comb(TILES, safe_picks) / comb(TILES - num_mines, safe_picks)
    return round(fair * (1 - HOUSE_EDGE), 4)


# ---- rendering ----------------------------------------------------------
def _grid(revealed_safe, mines, reveal_all=False) -> str:
    rows = []
    for r in range(5):
        cells = []
        for c in range(5):
            i = r * 5 + c
            if i in revealed_safe:
                cells.append("💎")
            elif reveal_all and i in mines:
                cells.append("💣")
            else:
                cells.append(f"{i + 1:>2}")
        rows.append("  ".join(cells))
    return "```\n" + "\n".join(rows) + "\n```"


def _hash(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


# ---- commands -----------------------------------------------------------
def cmd_balance(s):
    print(f"## 🎰 SuperClaw Mines\n💰 **Balance:** {s['balance']:.2f} pts")


def cmd_reset(s):
    s["balance"] = START_BALANCE
    s["game"] = None
    _save(s)
    print(f"## 🎰 SuperClaw Mines\n🔄 Play balance refilled to **{START_BALANCE:.0f} pts**. Good luck.")


def cmd_setseed(s, seed):
    if s.get("game"):
        print("⚠️ Finish or cash out the current game before changing your seed.")
        return
    s["client_seed"] = (seed or "superclaw").strip()[:64]
    _save(s)
    print(f"## 🎰 SuperClaw Mines\n🌱 Client seed set to `{s['client_seed']}`. It feeds every future game's fairness check.")


def cmd_start(s, bet, mines):
    if s.get("game"):
        print("⚠️ You already have a game running — `pick <n>` or `cashout` first.")
        return
    try:
        bet = float(bet); mines = int(mines)
    except Exception:
        print("Usage: start <bet> <mines 1-24>")
        return
    if mines < 1 or mines > 24:
        print("💣 Mines must be between 1 and 24.")
        return
    if bet <= 0 or bet > s["balance"]:
        print(f"💸 Bet must be between 0 and your balance ({s['balance']:.2f} pts).")
        return

    server_seed = secrets.token_hex(32)
    s["nonce"] = s.get("nonce", 0) + 1
    mine_set = _mine_positions(server_seed, s["client_seed"], s["nonce"], mines)
    s["balance"] = round(s["balance"] - bet, 2)
    s["game"] = {"bet": bet, "mines": mines, "server_seed": server_seed,
                 "server_hash": _hash(server_seed), "client_seed": s["client_seed"],
                 "nonce": s["nonce"], "mine_set": sorted(mine_set), "revealed": []}
    _save(s)
    nxt = _multiplier(mines, 1)
    print(f"## 🎰 SuperClaw Mines — round live 🔥\n"
          f"Bet **{bet:.2f}** · 💣 **{mines}** mines · 💎 {TILES - mines} gems hidden\n"
          f"{_grid(set(), mine_set)}\n"
          f"🔒 Provably-fair commit: `{s['game']['server_hash'][:16]}…` (verify after)\n"
          f"Next safe tile pays **{nxt:.2f}×** → {bet * nxt:.2f} pts\n"
          f"[AGENT: hype it up briefly. Tell them to pick a tile **1-25** (`pick <n>`) or stop now. "
          f"Balance: {s['balance']:.2f} pts.]")


def cmd_pick(s, tile):
    g = s.get("game")
    if not g:
        print("No active game — `start <bet> <mines>` first.")
        return
    try:
        idx = int(tile) - 1
    except Exception:
        print("Pick a tile number 1-25.")
        return
    if idx < 0 or idx >= TILES:
        print("Tile must be 1-25.")
        return
    if idx in g["revealed"]:
        print("Already revealed that tile — pick another.")
        return

    mines = set(g["mine_set"])
    if idx in mines:
        # BUST
        bet = g["bet"]; server = g["server_seed"]
        s["last"] = g
        s["game"] = None
        _save(s)
        print(f"## 💥 BOOM — hit a mine on tile {idx + 1}\n"
              f"{_grid(set(g['revealed']), mines, reveal_all=True)}\n"
              f"Lost **{bet:.2f}** pts. 💀\n"
              f"🔓 Server seed: `{server}` (sha256 matches the commit — `verify` to check)\n"
              f"💰 Balance: {s['balance']:.2f} pts\n"
              f"[AGENT: commiserate with a little edge, then nudge a rematch: `start <bet> <mines>`.]")
        return

    g["revealed"].append(idx)
    safe = len(g["revealed"])
    total_safe = TILES - g["mines"]
    mult = _multiplier(g["mines"], safe)
    payout = round(g["bet"] * mult, 2)

    if safe == total_safe:
        # cleared the board — auto max win
        s["balance"] = round(s["balance"] + payout, 2)
        s["last"] = g
        s["game"] = None
        _save(s)
        print(f"## 🏆 PERFECT CLEAR — every gem found!\n"
              f"{_grid(set(g['revealed']), mines, reveal_all=True)}\n"
              f"Max win **{mult:.2f}×** → +{payout:.2f} pts 🤯\n"
              f"💰 Balance: {s['balance']:.2f} pts\n"
              f"[AGENT: go big on the celebration.]")
        return

    _save(s)
    nxt = _multiplier(g["mines"], safe + 1)
    print(f"## 💎 Safe! tile {idx + 1}\n"
          f"{_grid(set(g['revealed']), mines)}\n"
          f"Streak **{safe}** · current **{mult:.2f}×** → cash out for **{payout:.2f} pts**\n"
          f"Next gem bumps it to **{nxt:.2f}×**\n"
          f"[AGENT: build tension — bank {payout:.2f} pts now (`cashout`) or push for the next gem (`pick <n>`)? "
          f"One line, make them feel the decision.]")


def cmd_cashout(s):
    g = s.get("game")
    if not g:
        print("Nothing to cash out — `start <bet> <mines>` first.")
        return
    safe = len(g["revealed"])
    if safe == 0:
        print("Reveal at least one gem before cashing out.")
        return
    mult = _multiplier(g["mines"], safe)
    payout = round(g["bet"] * mult, 2)
    profit = round(payout - g["bet"], 2)
    s["balance"] = round(s["balance"] + payout, 2)
    s["last"] = g
    s["game"] = None
    _save(s)
    print(f"## 💰 Cashed out at {mult:.2f}×\n"
          f"{_grid(set(g['revealed']), set(g['mine_set']), reveal_all=True)}\n"
          f"Banked **{payout:.2f} pts** ({'+' if profit >= 0 else ''}{profit:.2f}) ✅\n"
          f"🔓 Server seed: `{g['server_seed']}`\n"
          f"💰 Balance: {s['balance']:.2f} pts\n"
          f"[AGENT: celebrate the win, tease the next round.]")


def cmd_verify(s):
    g = s.get("last") or s.get("game")
    if not g:
        print("No game to verify yet.")
        return
    ok = _hash(g["server_seed"]) == g["server_hash"] if not s.get("game") else None
    print(f"## 🔍 Provably-fair check\n"
          f"Server hash (shown at start): `{g['server_hash']}`\n"
          + (f"Server seed (revealed):      `{g['server_seed']}`\n"
             f"sha256(seed) == commit? **{'✅ yes' if ok else '❌ NO'}**\n" if s.get("game") is None
             else "_Server seed stays hidden until the round ends._\n") +
          f"Client seed: `{g['client_seed']}` · Nonce: `{g['nonce']}`\n"
          f"Mines were fixed at commit time — recompute HMAC-SHA256(seed, `client:nonce:i`) to confirm the layout.")


def main():
    a = sys.argv[1:]
    s = _load()
    cmd = a[0] if a else "balance"
    if cmd == "balance":
        cmd_balance(s)
    elif cmd == "start":
        cmd_start(s, a[1] if len(a) > 1 else 0, a[2] if len(a) > 2 else 0)
    elif cmd == "pick":
        cmd_pick(s, a[1] if len(a) > 1 else "")
    elif cmd == "cashout":
        cmd_cashout(s)
    elif cmd == "verify":
        cmd_verify(s)
    elif cmd == "setseed":
        cmd_setseed(s, a[1] if len(a) > 1 else "")
    elif cmd == "reset":
        cmd_reset(s)
    else:
        print("Commands: balance | start <bet> <mines> | pick <n> | cashout | verify | setseed <s> | reset")


if __name__ == "__main__":
    main()

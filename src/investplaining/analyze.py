"""Cross-reference current Robinhood holdings against collected picks."""

import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from . import db


def report():
    positions = {row["symbol"]: row for row in db.latest_positions()}
    picks = db.all_picks()

    picks_by_symbol = defaultdict(list)
    for p in picks:
        picks_by_symbol[p["symbol"]].append(p)

    held_symbols = set(positions)
    picked_symbols = set(picks_by_symbol)

    print("=== Holdings with outside signal ===")
    for symbol in sorted(held_symbols & picked_symbols):
        calls = picks_by_symbol[symbol]
        sources = sorted({c["source"] for c in calls})
        print(f"{symbol:>6}  held=${positions[symbol]['market_value']:.2f}  "
              f"{len(calls)} call(s) from {', '.join(sources)}")

    print("\n=== Picks you don't hold ===")
    for symbol in sorted(picked_symbols - held_symbols):
        calls = picks_by_symbol[symbol]
        sources = sorted({c["source"] for c in calls})
        print(f"{symbol:>6}  {len(calls)} call(s) from {', '.join(sources)}")

    print("\n=== Holdings with no outside signal ===")
    for symbol in sorted(held_symbols - picked_symbols):
        print(f"{symbol:>6}  held=${positions[symbol]['market_value']:.2f}")


if __name__ == "__main__":
    report()

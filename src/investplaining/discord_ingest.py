"""Ingest manually-copied Discord messages (no bot, no automated login --
automating a personal Discord account violates Discord's ToS).

Workflow: copy/paste messages you care about from the private group into a
text file (default: data/discord_export.txt), one message per line or
paragraph, optionally prefixed with a date like [2026-03-01]. Run this
script to extract cashtags ($TICKER or bare TICKER mentions) as picks.

This is intentionally simple pattern-matching, not NLP -- review
data/discord_export.txt output and raw_text in the picks table if a line
looks misparsed.
"""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from . import db

CASHTAG_RE = re.compile(r"\$([A-Z]{1,5})\b")
DATE_PREFIX_RE = re.compile(r"^\[(\d{4}-\d{2}-\d{2})\]\s*")

CALL_WORDS = {
    "buy": "buy",
    "long": "buy",
    "sell": "sell",
    "short": "sell",
    "undervalued": "undervalued",
    "overbought": "overbought",
    "overvalued": "overbought",
}


def guess_call_type(text: str) -> str | None:
    lower = text.lower()
    for word, call_type in CALL_WORDS.items():
        if word in lower:
            return call_type
    return None


def parse_file(path: Path) -> list[dict]:
    text = path.read_text()
    pulled_at = db.now_iso()
    rows = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        pick_date = None
        m = DATE_PREFIX_RE.match(line)
        if m:
            pick_date = m.group(1)
            line = line[m.end():]

        for ticker in CASHTAG_RE.findall(line):
            rows.append(
                {
                    "source": "discord",
                    "symbol": ticker,
                    "call_type": guess_call_type(line),
                    "note": None,
                    "raw_text": line,
                    "pick_date": pick_date,
                    "known_at": pulled_at,  # you're pasting it now, so "known" = ingest time
                    "pulled_at": pulled_at,
                }
            )
    return rows


def main():
    default_path = Path(__file__).resolve().parents[2] / "data" / "discord_export.txt"
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else default_path
    if not path.exists():
        print(f"No such file: {path}\nCreate it with pasted messages, one per line, e.g.:")
        print("[2026-03-01] Really like $NVDA here, looks undervalued after the pullback")
        sys.exit(1)

    db.init_db()
    rows = parse_file(path)
    if rows:
        db.insert_picks(rows)
    for r in rows:
        print(f"{r['symbol']:>6}  {r['call_type'] or '?':<12} {r['raw_text'][:70]}")
    print(f"\nIngested {len(rows)} picks from {path}")


if __name__ == "__main__":
    main()

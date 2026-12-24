import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS positions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    quantity REAL NOT NULL,
    avg_cost REAL,
    current_price REAL,
    market_value REAL,
    pulled_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS picks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,              -- 'assembly' | 'discord'
    symbol TEXT NOT NULL,
    call_type TEXT,                    -- 'buy' | 'sell' | 'trim' | 'idea' | 'undervalued' | 'overbought' ...
    note TEXT,                         -- reason / rationale text
    raw_text TEXT,                     -- original idea/quote text, if any
    pick_date TEXT,                    -- date the call was made, if known
    analyst TEXT,                      -- trader alias, for assembly 'Team moves' data
    price REAL,                        -- stated price at time of call, if known
    asset_type TEXT,                   -- 'stock' | 'option' | ...
    jump_url TEXT,                     -- link back to the original Discord message, if any
    known_at TEXT,                     -- when a subscriber could actually have seen this call
                                        -- (recap published_at for assembly; ~pulled_at for manual
                                        -- discord paste). Distinct from pick_date/trade date to
                                        -- avoid lookahead bias in backtests: weekly recaps report
                                        -- trades days after they happened.
    pulled_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS prices (
    symbol TEXT NOT NULL,
    date TEXT NOT NULL,                -- YYYY-MM-DD, trading day
    close REAL NOT NULL,
    PRIMARY KEY (symbol, date)
);

CREATE TABLE IF NOT EXISTS recommendations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    narrative TEXT NOT NULL,            -- overall reasoning, plain text
    trades_json TEXT NOT NULL,          -- [{symbol, action, size, confidence, reasoning}, ...]
    model TEXT NOT NULL                 -- which model produced this, for the record
);

CREATE TABLE IF NOT EXISTS cash (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    amount REAL,                        -- NULL if that sync couldn't read it
    pulled_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS memory (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    kind TEXT NOT NULL,                 -- 'profile' (newest wins) | 'note'
    content TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_positions_symbol ON positions(symbol);
CREATE INDEX IF NOT EXISTS idx_picks_symbol ON picks(symbol);
CREATE INDEX IF NOT EXISTS idx_picks_source ON picks(source);

-- De-dupe guard: a given (source, symbol, call_type, pick_date, jump_url)
-- combo should only be stored once, even if a sync is re-run. jump_url is
-- often NULL for manually-pasted Discord picks, where SQLite treats each
-- NULL as distinct -- fine, since those are user-curated anyway.
CREATE UNIQUE INDEX IF NOT EXISTS idx_picks_dedupe
    ON picks(source, symbol, call_type, pick_date, jump_url);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with connect() as conn:
        conn.executescript(SCHEMA)


def insert_positions(rows: list[dict]):
    with connect() as conn:
        conn.executemany(
            """INSERT INTO positions (symbol, quantity, avg_cost, current_price, market_value, pulled_at)
               VALUES (:symbol, :quantity, :avg_cost, :current_price, :market_value, :pulled_at)""",
            rows,
        )


def insert_cash(amount: float | None):
    with connect() as conn:
        conn.execute("INSERT INTO cash (amount, pulled_at) VALUES (?, ?)", (amount, now_iso()))


def latest_cash() -> float | None:
    with connect() as conn:
        row = conn.execute("SELECT amount FROM cash ORDER BY id DESC LIMIT 1").fetchone()
    return row["amount"] if row else None


def insert_picks(rows: list[dict]):
    defaults = {
        "analyst": None,
        "price": None,
        "asset_type": None,
        "jump_url": None,
        "note": None,
        "raw_text": None,
        "pick_date": None,
        "call_type": None,
        "known_at": None,
    }
    filled = [{**defaults, **row} for row in rows]
    with connect() as conn:
        conn.executemany(
            """INSERT OR IGNORE INTO picks
               (source, symbol, call_type, note, raw_text, pick_date, analyst, price, asset_type, jump_url, known_at, pulled_at)
               VALUES (:source, :symbol, :call_type, :note, :raw_text, :pick_date, :analyst, :price, :asset_type, :jump_url, :known_at, :pulled_at)""",
            filled,
        )


def insert_prices(rows: list[dict]):
    with connect() as conn:
        conn.executemany(
            "INSERT OR REPLACE INTO prices (symbol, date, close) VALUES (:symbol, :date, :close)",
            rows,
        )


def price_history(symbol: str) -> list[sqlite3.Row]:
    with connect() as conn:
        cur = conn.execute("SELECT date, close FROM prices WHERE symbol = ? ORDER BY date", (symbol,))
        return cur.fetchall()


def latest_positions() -> list[sqlite3.Row]:
    with connect() as conn:
        cur = conn.execute(
            # Only the newest sync: otherwise sold stocks would linger.
            """SELECT * FROM positions
               WHERE pulled_at = (SELECT MAX(pulled_at) FROM positions)
               ORDER BY market_value DESC"""
        )
        return cur.fetchall()


def all_picks() -> list[sqlite3.Row]:
    with connect() as conn:
        cur = conn.execute("SELECT * FROM picks ORDER BY pick_date DESC, pulled_at DESC")
        return cur.fetchall()


def insert_recommendation(narrative: str, trades_json: str, model: str) -> int:
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO recommendations (created_at, narrative, trades_json, model) VALUES (?, ?, ?, ?)",
            (now_iso(), narrative, trades_json, model),
        )
        return cur.lastrowid


def latest_recommendation() -> sqlite3.Row | None:
    with connect() as conn:
        cur = conn.execute("SELECT * FROM recommendations ORDER BY id DESC LIMIT 1")
        return cur.fetchone()


def add_memory(kind: str, content: str):
    with connect() as conn:
        conn.execute(
            "INSERT INTO memory (created_at, kind, content) VALUES (?, ?, ?)",
            (now_iso(), kind, content),
        )


def investor_profile() -> str:
    with connect() as conn:
        row = conn.execute("SELECT content FROM memory WHERE kind = 'profile' ORDER BY id DESC LIMIT 1").fetchone()
    return row["content"] if row else ""


def memory_notes(limit: int = 20) -> list[sqlite3.Row]:
    """Newest first."""
    with connect() as conn:
        return conn.execute("SELECT * FROM memory WHERE kind = 'note' ORDER BY id DESC LIMIT ?", (limit,)).fetchall()


def delete_note(note_id: int):
    with connect() as conn:
        conn.execute("DELETE FROM memory WHERE id = ? AND kind = 'note'", (note_id,))

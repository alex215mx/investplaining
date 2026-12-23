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
    call_type TEXT,                    -- e.g. 'undervalued', 'overbought', 'buy', 'sell'
    note TEXT,
    raw_text TEXT,
    pick_date TEXT,                    -- date the call was made, if known
    pulled_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_positions_symbol ON positions(symbol);
CREATE INDEX IF NOT EXISTS idx_picks_symbol ON picks(symbol);
CREATE INDEX IF NOT EXISTS idx_picks_source ON picks(source);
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


def insert_picks(rows: list[dict]):
    with connect() as conn:
        conn.executemany(
            """INSERT INTO picks (source, symbol, call_type, note, raw_text, pick_date, pulled_at)
               VALUES (:source, :symbol, :call_type, :note, :raw_text, :pick_date, :pulled_at)""",
            rows,
        )


def latest_positions() -> list[sqlite3.Row]:
    with connect() as conn:
        cur = conn.execute(
            """SELECT p.* FROM positions p
               INNER JOIN (
                   SELECT symbol, MAX(pulled_at) AS max_pulled
                   FROM positions GROUP BY symbol
               ) latest ON p.symbol = latest.symbol AND p.pulled_at = latest.max_pulled
               ORDER BY p.market_value DESC"""
        )
        return cur.fetchall()


def all_picks() -> list[sqlite3.Row]:
    with connect() as conn:
        cur = conn.execute("SELECT * FROM picks ORDER BY pulled_at DESC")
        return cur.fetchall()

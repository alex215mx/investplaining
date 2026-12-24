"""Historical daily closing prices, cached in the local db.

Pulled via robin_stocks (same Robinhood login as robinhood.py), so no new
network host or API key is needed. Robinhood's historicals cover US-listed
equities/ETFs; a symbol it doesn't recognize (e.g. BTC, ETH, an options
leg, or a foreign-listed ticker like CSU.TO) is skipped and reported, not
silently zero-filled.
"""

import robin_stocks.robinhood as rh

from . import db
from .robinhood import login, logout


# Broad-market ETFs, synced alongside picks to judge market conditions.
MARKET_SYMBOLS = {"SPY": "S&P 500", "QQQ": "Nasdaq 100"}


def market_trend() -> list[dict]:
    """Where each broad index ETF stands against its own past year."""
    out = []
    for symbol, name in MARKET_SYMBOLS.items():
        history = db.price_history(symbol)
        if len(history) < 200:
            continue
        closes = [row["close"] for row in history][-252:]
        last = closes[-1]

        def versus(reference: float) -> float:
            return round((last / reference - 1) * 100, 1)

        out.append({
            "symbol": symbol,
            "name": name,
            "as_of": history[-1]["date"],
            "close": round(last, 2),
            "change_1m_pct": versus(closes[-22]),
            "vs_50d_avg_pct": versus(sum(closes[-50:]) / 50),
            "vs_200d_avg_pct": versus(sum(closes[-200:]) / 200),
            "below_1y_high_pct": versus(max(closes)),
        })
    return out


def fetch_and_cache(
    symbols: list[str],
    span: str = "year",
    crypto_symbols: set[str] | None = None,
    manage_session: bool = True,
) -> dict[str, int]:
    """Fetch daily closes for each symbol and upsert into the prices table.
    Returns {symbol: rows_fetched} so callers can see what was skipped.
    `crypto_symbols` routes those tickers through Robinhood's crypto
    historicals endpoint instead of the equities one. Pass
    manage_session=False when the caller already holds a Robinhood login
    (e.g. right after syncing positions) -- each login() triggers its own
    2FA device-approval prompt, so stacking them means stacking prompts."""
    symbols = sorted(set(symbols))
    crypto_symbols = crypto_symbols or set()
    counts = {}
    if manage_session:
        login()
    try:
        for symbol in symbols:
            try:
                if symbol in crypto_symbols:
                    historicals = rh.get_crypto_historicals(symbol, interval="day", span=span, bounds="24_7")
                else:
                    historicals = rh.get_stock_historicals([symbol], interval="day", span=span)
            except Exception as e:
                print(f"  {symbol}: fetch failed ({e})")
                counts[symbol] = 0
                continue

            rows = [
                {
                    "symbol": symbol,
                    "date": h["begins_at"][:10],
                    "close": float(h["close_price"]),
                }
                for h in (historicals or [])
                if h and h.get("close_price") is not None
            ]
            if rows:
                db.insert_prices(rows)
            counts[symbol] = len(rows)
    finally:
        if manage_session:
            logout()
    return counts


def get_price_on_or_after(symbol: str, date: str) -> tuple[str, float] | None:
    """First cached close on or after `date` (YYYY-MM-DD) -- i.e. the
    first trading day you could actually have executed at. None if no
    cached price covers that date."""
    history = db.price_history(symbol)
    for row in history:
        if row["date"] >= date:
            return row["date"], row["close"]
    return None


def get_price_on_or_before(symbol: str, date: str) -> tuple[str, float] | None:
    """Last cached close on or before `date` -- used for mark-to-market."""
    history = db.price_history(symbol)
    best = None
    for row in history:
        if row["date"] <= date:
            best = (row["date"], row["close"])
        else:
            break
    return best


def sync_all_pick_symbols(span: str = "year", manage_session: bool = True) -> dict[str, int]:
    """Fetch price history for every symbol that appears in a tradeable
    (non-options, non-idea) pick, routing crypto tickers correctly."""
    picks = db.all_picks()
    stock_symbols = {p["symbol"] for p in picks if p["asset_type"] not in ("option", "crypto") and not (p["call_type"] or "").startswith("options")}
    crypto_symbols = {p["symbol"] for p in picks if p["asset_type"] == "crypto"}
    return fetch_and_cache(stock_symbols | crypto_symbols | set(MARKET_SYMBOLS), span=span, crypto_symbols=crypto_symbols, manage_session=manage_session)


if __name__ == "__main__":
    import sys

    db.init_db()
    symbols = sys.argv[1:]
    if symbols:
        counts = fetch_and_cache(symbols)
    else:
        print("No symbols given -- syncing every symbol referenced in picks...")
        counts = sync_all_pick_symbols()
    for symbol, n in counts.items():
        print(f"{symbol:>8}  {n} daily closes cached")

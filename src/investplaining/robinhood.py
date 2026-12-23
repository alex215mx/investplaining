"""Pull current portfolio positions from Robinhood.

Uses robin_stocks' unofficial Robinhood API client. If ROBINHOOD_TOTP_SECRET
is set, the 2FA code is generated automatically; otherwise robin_stocks will
prompt on the terminal for a manually-entered code.
"""

import pyotp
import robin_stocks.robinhood as rh

from . import config, db


def login():
    mfa_code = None
    if config.ROBINHOOD_TOTP_SECRET:
        mfa_code = pyotp.TOTP(config.ROBINHOOD_TOTP_SECRET).now()

    rh.login(
        username=config.ROBINHOOD_USERNAME,
        password=config.ROBINHOOD_PASSWORD,
        mfa_code=mfa_code,
        store_session=True,
    )


def logout():
    rh.logout()


def fetch_positions() -> list[dict]:
    """Return current open equity positions as plain dicts."""
    holdings = rh.build_holdings()  # {symbol: {quantity, average_buy_price, price, equity, ...}}
    pulled_at = db.now_iso()
    rows = []
    for symbol, info in holdings.items():
        rows.append(
            {
                "symbol": symbol,
                "quantity": float(info.get("quantity", 0) or 0),
                "avg_cost": float(info.get("average_buy_price", 0) or 0),
                "current_price": float(info.get("price", 0) or 0),
                "market_value": float(info.get("equity", 0) or 0),
                "pulled_at": pulled_at,
            }
        )
    return rows


def sync_positions():
    login()
    try:
        rows = fetch_positions()
        if rows:
            db.insert_positions(rows)
        return rows
    finally:
        logout()


if __name__ == "__main__":
    db.init_db()
    rows = sync_positions()
    for r in rows:
        print(f"{r['symbol']:>6}  qty={r['quantity']:<10} value=${r['market_value']:.2f}")

"""Pull current portfolio positions from Robinhood.

Uses robin_stocks' unofficial Robinhood API client. If ROBINHOOD_TOTP_SECRET
is set, the 2FA code is generated automatically; otherwise robin_stocks will
prompt on the terminal for a manually-entered code.
"""

import pyotp
import robin_stocks.robinhood as rh
import robin_stocks.robinhood.authentication as rh_auth
import robin_stocks.robinhood.helper as rh_helper

from . import config, db


def _diagnostic_request_post(url, payload=None, *args, **kwargs):
    """Wrap robin_stocks' request_post for the login call only, to log what
    Robinhood actually returned -- robin_stocks' own login() swallows the
    real response behind a generic 'token_type' KeyError on any rejection.
    """
    data = rh_helper.request_post(url, payload, *args, **kwargs)
    if url == rh_auth.login_url():
        safe_keys = sorted((data or {}).keys())
        print(f"[robinhood login diagnostic] response keys: {safe_keys}")
        if data and "detail" in data:
            print(f"[robinhood login diagnostic] detail: {data['detail']}")
        if data and "verification_workflow" in data:
            print(f"[robinhood login diagnostic] verification_workflow: {data['verification_workflow']}")
    return data


def login():
    mfa_code = None
    if config.ROBINHOOD_TOTP_SECRET:
        mfa_code = pyotp.TOTP(config.ROBINHOOD_TOTP_SECRET).now()

    original_request_post = rh_auth.request_post
    rh_auth.request_post = _diagnostic_request_post
    try:
        rh.login(
            username=config.ROBINHOOD_USERNAME,
            password=config.ROBINHOOD_PASSWORD,
            mfa_code=mfa_code,
            store_session=False,
        )
    finally:
        rh_auth.request_post = original_request_post

    # Don't trust rh.login()'s return value: its own success path only
    # returns data inside "if store_session:" (which we deliberately keep
    # off, to dodge a separate bug where it unconditionally pickles
    # data['token_type'] even on failure). That makes it return None on
    # a fully successful login too. set_login_state(True) + the session's
    # Authorization header, on the other hand, are set correctly on
    # success regardless of store_session, so check that instead.
    # (Note: robin_stocks.robinhood.globals.LOGGED_IN is a stale copy from
    # import time -- helper.py's own module-level LOGGED_IN is the one
    # set_login_state() and @login_required actually read/write.)
    if not rh_helper.LOGGED_IN:
        raise RuntimeError(
            "Robinhood login failed -- see '[robinhood login diagnostic]' log lines above for the real reason."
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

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


def _watch_challenge(original_request_get):
    """Wrap request_get to log which kind of approval Robinhood asks for.
    robin_stocks only handles 'prompt', 'sms' and 'email', and says nothing
    when it gets anything else. Logs types and field names only."""
    last = []

    def watched(url, *args, **kwargs):
        data = original_request_get(url, *args, **kwargs)
        if "/pathfinder/inquiries/" in url:
            context = (data or {}).get("context") or {}
            challenge = context.get("sheriff_challenge") or {}
            seen = (
                f"challenge type={challenge.get('type')} status={challenge.get('status')}"
                if challenge else f"no challenge; reply fields={sorted(data or {})} context fields={sorted(context)}"
            )
            if seen != last[-1:]:
                last[:] = [seen]
                print(f"[robinhood login diagnostic] {seen}", flush=True)
        return data

    return watched


def login():
    mfa_code = None
    if config.ROBINHOOD_TOTP_SECRET:
        mfa_code = pyotp.TOTP(config.ROBINHOOD_TOTP_SECRET).now()

    # Keep the device ID and session next to the db (the persistent volume on
    # Railway). A new ID per login makes every sync look like a new device.
    session_dir = config.DB_PATH.parent
    session_dir.mkdir(parents=True, exist_ok=True)
    device_file = session_dir / "robinhood_device_token"
    # "no" right after a redeploy means this folder isn't on a persistent volume.
    print(
        f"[robinhood session] folder={session_dir} saved device ID: {'yes' if device_file.exists() else 'no'},"
        f" saved session: {'yes' if (session_dir / 'robinhood.pickle').exists() else 'no'}",
        flush=True,
    )
    if not device_file.exists():
        device_file.touch(mode=0o600)
        device_file.write_text(rh_auth.generate_device_token())
    device_token = device_file.read_text().strip()

    originals = rh_auth.request_post, rh_auth.generate_device_token, rh_auth.request_get
    rh_auth.request_post = _diagnostic_request_post
    rh_auth.request_get = _watch_challenge(originals[2])
    rh_auth.generate_device_token = lambda: device_token
    rh_helper.set_login_state(False)
    try:
        # robin_stocks reuses the saved session while Robinhood still accepts it.
        rh.login(
            username=config.ROBINHOOD_USERNAME,
            password=config.ROBINHOOD_PASSWORD,
            mfa_code=mfa_code,
            store_session=True,
            pickle_path=str(session_dir),
        )
    finally:
        rh_auth.request_post, rh_auth.generate_device_token, rh_auth.request_get = originals

    session_file = session_dir / "robinhood.pickle"
    if session_file.exists():
        session_file.chmod(0o600)

    # Check the flag, not rh.login()'s return value: on a failed login it
    # crashes internally and only prints. (helper.LOGGED_IN is the live flag.)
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


def fetch_cash() -> float | None:
    """Uninvested cash, or None if Robinhood didn't give it. build_holdings()
    only covers stock positions."""
    sources = {
        "unified account": lambda: (rh.account.load_phoenix_account() or {})["uninvested_cash"]["amount"],
        "account profile": lambda: rh.profiles.load_account_profile()["portfolio_cash"],
    }
    for name, read in sources.items():
        try:
            return float(read())
        except Exception as e:
            print(f"[robinhood cash] {name} gave no cash figure ({type(e).__name__})", flush=True)
    return None


def sync_positions():
    login()
    try:
        rows = fetch_positions()
        if rows:
            db.insert_positions(rows)
        db.insert_cash(fetch_cash())
        return rows
    finally:
        logout()


if __name__ == "__main__":
    db.init_db()
    rows = sync_positions()
    for r in rows:
        print(f"{r['symbol']:>6}  qty={r['quantity']:<10} value=${r['market_value']:.2f}")

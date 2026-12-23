"""Client for assemblyprivate.com ("The Vault" / "The Assembly: Undervalued
Insights").

The site is a TanStack Start SPA. Auth is a custom JSON endpoint
(POST /api/auth); everything else goes through content-addressed
"server functions" at /_serverFn/<hash>, whose arguments and return values
are encoded with the compact tree format in `seroval.py`.

Known server-function hashes (mapped via scripts/discover_assembly_api.py
-- these are content-addressed, so a site redeploy can change them; re-run
discovery if a call starts 404ing):
    RECAPS_LIST    -- GET,  no args  -> {"recaps": [{id, week_start, week_end, version, published_at}, ...]}
    RECAP_DETAIL   -- GET,  {"data": {"weekStart": "YYYY-MM-DD"}} -> full recap incl. content.analysts[].trades
    HOLDINGS       -- POST, no args  -> {"rows": [...], "totals": {...}}  (holdings entered on the site itself, not Robinhood)
    PROFILE        -- GET,  no args  -> onboarding profile fields
    MODULE_PREFS   -- GET,  no args  -> {"hidden_modules", "pinned_modules", "quant_mode"}
    HOME_FEED      -- POST, no args  -> {"items": [...], "generatedAt", "personalized", "trackedCount"}
    NOTIFICATIONS  -- GET,  no args  -> {"unseen": N}

The "Team moves" trades inside a recap (content.analysts[].trades) are
themselves sourced from a private Discord server -- each trade carries a
`jump_url` back to the original Discord message. If that's the same
Discord group you're already in, this is effectively a second, cleaner
pipe to that same signal.
"""

import httpx

from . import config, db, seroval

BASE_URL = config.ASSEMBLY_BASE_URL

SERVER_FN = {
    "RECAPS_LIST": "1f4e6f4df22d754485247aff65977baec571de0a6ff7051df9ea777000d0072b",
    "RECAP_DETAIL": "4cd28e2b4d0f52f8a54f284725d933122b1cd9bd3c14bccb4b8079094fbef73a",
    "HOLDINGS": "a6117154ac4f3807edcb7a9c03321090d7b136d13c3f4df74bbbbd523a9dda87",
    "PROFILE": "e3e6ba11b7be7741c75d7c8e7773b141dfb3695c9c7fcaf53206dde6c8fa8b7d",
    "MODULE_PREFS": "19718eb6225df91d07a00f3dd911b486d48f4879d098f96ca62d2f45d591dc6b",
    "HOME_FEED": "e9d57cd2e37ae40b59c866d2ff22aacaceb9f92db1d9f7603f5d10520f7bc697",
    "NOTIFICATIONS": "49efccfad663630f3e3151d89c24057246a4ca1c33fa49caf7c0a08efb0fd8fb",
    # Smart Money modules -- used by the advisor for per-symbol context.
    "INSIDER_BUYING": "ab1ddb6ef545d3dd953fcb28ed0aa785e46807e2c606a1d95b93bd28457d65fb",
    "SUPERINVESTORS": "15ecebaf56229d8e1324a65eaf743c6dd38f9d48d850f6a37cde3e73862c9659",
}


def make_client() -> httpx.Client:
    return httpx.Client(base_url=BASE_URL, follow_redirects=True, timeout=30)


def login(client: httpx.Client) -> str:
    """Sign in. Returns the session token and sets it as a header on `client`
    for subsequent /_serverFn calls (mirrors what the SPA does)."""
    resp = client.post(
        "/api/auth",
        json={"action": "sign-in", "data": {"email": config.ASSEMBLY_EMAIL, "password": config.ASSEMBLY_PASSWORD}},
        headers={"Content-Type": "application/json"},
    )
    resp.raise_for_status()
    body = resp.json()
    if not body.get("ok"):
        raise RuntimeError(f"Assembly login failed: {body.get('error')}")
    token = body["sessionToken"]
    client.headers["x-assembly-session"] = token
    client.headers["x-tsr-serverfn"] = "true"
    client.headers["accept"] = "application/x-tss-framed, application/x-ndjson, application/json"
    return token


def call_server_fn(client: httpx.Client, name: str, payload=None, method: str = "GET"):
    """Call a named server function, decoding its seroval-framed response."""
    url = f"/_serverFn/{SERVER_FN[name]}"
    params = None
    json_body = None
    if payload is not None:
        envelope = seroval.encode_payload(payload)
        if method == "GET":
            import json as _json

            params = {"payload": _json.dumps(envelope)}
        else:
            json_body = envelope

    resp = client.request(method, url, params=params, json=json_body)
    resp.raise_for_status()
    decoded = seroval.decode(resp.json())
    if decoded.get("error"):
        raise RuntimeError(f"Assembly server function {name} returned an error: {decoded['error']}")
    return decoded["result"]


def fetch_recaps(client: httpx.Client) -> list[dict]:
    return call_server_fn(client, "RECAPS_LIST")["recaps"]


def fetch_recap_detail(client: httpx.Client, week_start: str) -> dict:
    return call_server_fn(client, "RECAP_DETAIL", {"data": {"weekStart": week_start}})


def recap_to_picks(recap: dict) -> list[dict]:
    """Flatten a recap's content.analysts[] into pick rows for the db."""
    pulled_at = db.now_iso()
    known_at = recap.get("published_at")  # when the recap went live -- see known_at in db.py
    rows = []
    for analyst in recap.get("content", {}).get("analysts", []):
        name = analyst.get("name")

        for trade in analyst.get("trades", []):
            rows.append(
                {
                    "source": "assembly",
                    "symbol": trade.get("ticker"),
                    "call_type": trade.get("action"),
                    "note": trade.get("reason"),
                    "raw_text": None,
                    "pick_date": (trade.get("date") or "")[:10] or None,
                    "analyst": trade.get("analyst") or name,
                    "price": trade.get("price") if trade.get("price") is not False else None,
                    "asset_type": trade.get("asset_type"),
                    "jump_url": trade.get("jump_url"),
                    "known_at": known_at,
                    "pulled_at": pulled_at,
                }
            )

        for idea in analyst.get("ideas", []):
            rows.append(
                {
                    "source": "assembly",
                    "symbol": idea.get("ticker"),
                    "call_type": "idea",
                    "note": None,
                    "raw_text": idea.get("text"),
                    "pick_date": recap.get("week_start"),
                    "analyst": name,
                    "price": None,
                    "asset_type": None,
                    "jump_url": idea.get("jump_url"),
                    "known_at": known_at,
                    "pulled_at": pulled_at,
                }
            )

    return [r for r in rows if r["symbol"]]


def fetch_insider_buying(client: httpx.Client) -> list[dict]:
    """Market-wide SEC insider-transaction filings (thousands of rows,
    all symbols). Callers should filter to the symbols they care about."""
    return call_server_fn(client, "INSIDER_BUYING")["rows"]


def fetch_superinvestors(client: httpx.Client) -> list[dict]:
    """Curated list of well-known institutional investors (13F filers)
    with their top-5 holdings by weight -- useful as a rough "who else
    owns this" signal, not full position lists."""
    payload = {"data": {"page": 1, "query": "", "sort": "default", "aumPreset": False}}
    return call_server_fn(client, "SUPERINVESTORS", payload)["investors"]


def insider_buying_for_symbols(client: httpx.Client, symbols: set[str], days: int = 90) -> dict[str, list[dict]]:
    """Recent insider purchase filings for just the given symbols."""
    from datetime import date, timedelta

    cutoff = (date.today() - timedelta(days=days)).isoformat()
    by_symbol: dict[str, list[dict]] = {s: [] for s in symbols}
    for row in fetch_insider_buying(client):
        symbol = row.get("symbol")
        if symbol in by_symbol and (row.get("transactionDate") or "") >= cutoff:
            by_symbol[symbol].append(row)
    return {s: rows for s, rows in by_symbol.items() if rows}


def superinvestor_holders_of(client: httpx.Client, symbols: set[str]) -> dict[str, list[str]]:
    """Which curated superinvestors hold each symbol in their top-5."""
    holders: dict[str, list[str]] = {}
    for investor in fetch_superinvestors(client):
        for top in investor.get("summary", {}).get("top", []):
            symbol = top.get("symbol")
            if symbol in symbols:
                holders.setdefault(symbol, []).append(investor.get("name"))
    return holders


def sync_recaps(weeks_back: int | None = None) -> int:
    """Pull recap list + detail for each week, store flattened picks.
    weeks_back limits how many of the most recent weeks to pull (None = all)."""
    db.init_db()
    with make_client() as client:
        login(client)
        recaps = fetch_recaps(client)
        if weeks_back is not None:
            recaps = recaps[:weeks_back]

        total = 0
        for summary in recaps:
            detail = fetch_recap_detail(client, summary["week_start"])
            rows = recap_to_picks(detail)
            if rows:
                db.insert_picks(rows)
                total += len(rows)
        return total


if __name__ == "__main__":
    count = sync_recaps()
    print(f"Ingested {count} picks from The Assembly's weekly recaps")

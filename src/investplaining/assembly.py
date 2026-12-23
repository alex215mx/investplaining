"""Client for assemblyprivate.com ("The Assembly: Undervalued Insights").

The site's /enter page calls POST /api/auth with {action, data} and gets back
a session (set via cookie, and/or a sessionToken echoed in the JSON body).
The actual research feed/picks endpoint hasn't been mapped yet -- run
`scripts/discover_assembly_api.py` once with real credentials to find it,
then fill in `fetch_research()` below.
"""

import httpx

from . import config

BASE_URL = config.ASSEMBLY_BASE_URL


def login(client: httpx.Client) -> dict:
    """Sign in and return the parsed JSON body of the sign-in response.

    Cookies set by the server are kept automatically on `client`.
    """
    resp = client.post(
        f"{BASE_URL}/api/auth",
        json={"action": "sign-in", "data": {"email": config.ASSEMBLY_EMAIL, "password": config.ASSEMBLY_PASSWORD}},
        headers={"Content-Type": "application/json"},
    )
    resp.raise_for_status()
    body = resp.json()
    if not body.get("ok"):
        raise RuntimeError(f"Assembly login failed: {body.get('error')}")
    return body


def make_client() -> httpx.Client:
    return httpx.Client(base_url=BASE_URL, follow_redirects=True, timeout=30)


def fetch_research(client: httpx.Client):
    """TODO: not yet mapped. Fill in once discover_assembly_api.py finds the
    real endpoint (likely something like GET /api/research or a Supabase
    PostgREST call to xrrqosxwzijfbckdcnjm.supabase.co)."""
    raise NotImplementedError(
        "Run scripts/discover_assembly_api.py with real credentials first to find the picks endpoint."
    )


if __name__ == "__main__":
    with make_client() as client:
        login(client)
        print("Logged in. Cookies:", dict(client.cookies))

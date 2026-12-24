"""Recent company news per symbol, via Finnhub's free-tier API.

Requires FINNHUB_API_KEY (free sign-up at finnhub.io). Not persisted to
the db -- fetched live when the advisor builds its context, since it's
only useful fresh.
"""

from datetime import date, timedelta

import httpx

from . import config

BASE_URL = "https://finnhub.io/api/v1"


def fetch_company_news(symbol: str, days: int = 7, limit: int = 5) -> list[dict]:
    """Recent headlines for a symbol: [{headline, summary, source, url, datetime}, ...]."""
    if not config.FINNHUB_API_KEY:
        return []

    today = date.today()
    params = {
        "symbol": symbol,
        "from": (today - timedelta(days=days)).isoformat(),
        "to": today.isoformat(),
    }
    try:
        resp = httpx.get(
            f"{BASE_URL}/company-news",
            params=params,
            # Header, not query string: httpx error messages include the URL.
            headers={"X-Finnhub-Token": config.FINNHUB_API_KEY},
            timeout=15,
        )
        resp.raise_for_status()
        articles = resp.json() or []
    except Exception as e:
        print(f"  {symbol}: news fetch failed ({e})")
        return []

    return [
        {
            "headline": a.get("headline"),
            "summary": a.get("summary"),
            "source": a.get("source"),
            "url": a.get("url"),
        }
        for a in articles[:limit]
    ]


def fetch_market_news(limit: int = 10) -> list[dict]:
    """General market headlines, not tied to one company."""
    if not config.FINNHUB_API_KEY:
        return []
    try:
        resp = httpx.get(
            f"{BASE_URL}/news",
            params={"category": "general"},
            headers={"X-Finnhub-Token": config.FINNHUB_API_KEY},
            timeout=15,
        )
        resp.raise_for_status()
        articles = resp.json() or []
    except Exception as e:
        print(f"  market news fetch failed ({e})")
        return []
    return [{"headline": a.get("headline"), "summary": a.get("summary"), "source": a.get("source")} for a in articles[:limit]]


if __name__ == "__main__":
    import sys

    for symbol in sys.argv[1:] or ["AAPL"]:
        print(f"\n{symbol}:")
        for article in fetch_company_news(symbol):
            print(f"  - {article['headline']} ({article['source']})")

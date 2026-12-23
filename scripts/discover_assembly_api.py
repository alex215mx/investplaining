"""One-time discovery helper: logs into assemblyprivate.com with a real
headless browser, records every network request/response made while
loading the member research area, and dumps them to a JSON file so we can
see which endpoints actually carry the picks/research data.

Usage:
    python scripts/discover_assembly_api.py

Requires ASSEMBLY_EMAIL / ASSEMBLY_PASSWORD in .env. Writes
data/assembly_discovery.json (gitignored) with request/response pairs for
anything under /api/ or *.supabase.co.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from playwright.sync_api import sync_playwright

from investplaining import config

OUT_PATH = Path(__file__).resolve().parents[1] / "data" / "assembly_discovery.json"


def interesting(url: str) -> bool:
    return "/api/" in url or "supabase.co" in url


def main():
    if not config.ASSEMBLY_EMAIL or not config.ASSEMBLY_PASSWORD:
        print("Set ASSEMBLY_EMAIL and ASSEMBLY_PASSWORD in .env first.")
        sys.exit(1)

    captured = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
        page = browser.new_page()

        def on_response(resp):
            if interesting(resp.url):
                try:
                    body = resp.json()
                except Exception:
                    body = None
                captured.append(
                    {
                        "method": resp.request.method,
                        "url": resp.url,
                        "status": resp.status,
                        "request_body": resp.request.post_data,
                        "response_body": body,
                    }
                )

        page.on("response", on_response)

        page.goto(f"{config.ASSEMBLY_BASE_URL}/enter")
        page.fill('input[type="email"]', config.ASSEMBLY_EMAIL)
        page.click('button[type="submit"]')
        page.wait_for_timeout(1500)
        page.fill('input[type="password"]', config.ASSEMBLY_PASSWORD)
        page.click('button[type="submit"]')
        page.wait_for_url("**/research", timeout=15000)
        page.wait_for_timeout(3000)  # let the research page's own data calls fire

        browser.close()

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(captured, indent=2, default=str))
    print(f"Captured {len(captured)} relevant requests -> {OUT_PATH}")


if __name__ == "__main__":
    main()

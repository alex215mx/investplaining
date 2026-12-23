"""One-time discovery helper: logs into assemblyprivate.com ("The Vault")
with a real headless browser, clicks through the main research modules, and
records every server-function call made along the way so we can see which
endpoints carry which data.

Usage:
    python scripts/discover_assembly_api.py

Requires ASSEMBLY_EMAIL / ASSEMBLY_PASSWORD in .env. Writes
data/assembly_discovery.json (gitignored), tagged per page visited, plus a
screenshot per page for visual reference.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from playwright.sync_api import sync_playwright

from investplaining import config

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
OUT_PATH = DATA_DIR / "assembly_discovery.json"

NAV_LINKS = [
    "Weekly Recap",
    "Stock Screens",
    "Smart Money",
    "Market Pulse",
    "Positions",
    "Frank's Portfolio",
]


def interesting(url: str) -> bool:
    return "/_serverFn/" in url


def main():
    if not config.ASSEMBLY_EMAIL or not config.ASSEMBLY_PASSWORD:
        print("Set ASSEMBLY_EMAIL and ASSEMBLY_PASSWORD in .env first.")
        sys.exit(1)

    captured = []
    current_page = "login"

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True, args=["--no-sandbox"], executable_path="/opt/pw-browsers/chromium"
        )
        page = browser.new_page()

        def on_response(resp):
            if interesting(resp.url):
                try:
                    body = resp.json()
                except Exception:
                    body = resp.text()[:3000]
                captured.append(
                    {
                        "page": current_page,
                        "method": resp.request.method,
                        "url": resp.url,
                        "status": resp.status,
                        "response_body": body,
                    }
                )

        page.on("response", on_response)

        page.goto(f"{config.ASSEMBLY_BASE_URL}/enter")
        page.fill('input[type="email"]', config.ASSEMBLY_EMAIL)
        page.click('button[type="submit"]')
        page.wait_for_timeout(2000)
        page.fill('input[type="password"]', config.ASSEMBLY_PASSWORD)
        page.click('button[type="submit"]')
        page.wait_for_url("**/research", timeout=15000)
        page.wait_for_timeout(3000)
        page.screenshot(path=str(DATA_DIR / "page_home.png"), full_page=True)

        for link_text in NAV_LINKS:
            current_page = link_text
            try:
                page.click(f"text={link_text}", timeout=5000)
                page.wait_for_timeout(2500)
                # If this looks like a list (recaps, screens), try opening the first item
                page.wait_for_timeout(500)
                safe_name = link_text.lower().replace(" ", "_").replace("'", "")
                page.screenshot(path=str(DATA_DIR / f"page_{safe_name}.png"), full_page=True)
                print(f"Visited: {link_text} -> {page.url}")
            except Exception as e:
                print(f"Could not visit '{link_text}': {e}")

        browser.close()

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(captured, indent=2, default=str))
    print(f"\nCaptured {len(captured)} serverFn calls -> {OUT_PATH}")
    for c in captured:
        print(f"  [{c['page']}] {c['method']} {c['url'].split('/_serverFn/')[-1][:16]}...")


if __name__ == "__main__":
    main()

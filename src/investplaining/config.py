import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

ROOT = Path(__file__).resolve().parents[2]

ROBINHOOD_USERNAME = os.environ.get("ROBINHOOD_USERNAME", "")
ROBINHOOD_PASSWORD = os.environ.get("ROBINHOOD_PASSWORD", "")
ROBINHOOD_TOTP_SECRET = os.environ.get("ROBINHOOD_TOTP_SECRET", "")

ASSEMBLY_EMAIL = os.environ.get("ASSEMBLY_EMAIL", "")
ASSEMBLY_PASSWORD = os.environ.get("ASSEMBLY_PASSWORD", "")
ASSEMBLY_BASE_URL = "https://assemblyprivate.com"

DB_PATH = ROOT / os.environ.get("DB_PATH", "data/investplaining.db")

ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
ADVISOR_MODEL = os.environ.get("ADVISOR_MODEL", "claude-sonnet-4-5")

FINNHUB_API_KEY = os.environ.get("FINNHUB_API_KEY", "")

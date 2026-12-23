# investplaining

Pulls together three sources of investment signal for personal analysis:

1. **Robinhood** — current portfolio positions, via the unofficial
   [`robin_stocks`](https://github.com/jmfernandes/robin_stocks) API.
2. **The Assembly** (assemblyprivate.com) — a paid stock-picks membership
   site, via its login API.
3. **A private Discord group** — manually copied/pasted messages (see
   "Why no Discord bot" below).

All data lands in a local SQLite database (`data/investplaining.db`), and
`analyze.py` cross-references your holdings against the collected picks.

## Setup

```bash
pip install -r requirements.txt
cp .env.example .env
# fill in .env with your own credentials -- it's gitignored, never committed
```

## Usage

```bash
python -m investplaining.robinhood      # pull current positions
python -m investplaining.discord_ingest # ingest data/discord_export.txt
python -m investplaining.analyze        # cross-reference report
```

## Status / known gaps

- **Robinhood**: should work as-is if `ROBINHOOD_TOTP_SECRET` is set
  (the base32 secret behind your authenticator app's QR code, not a
  6-digit code). Untested against a real account yet.
- **The Assembly**: login (`POST /api/auth`) is mapped, but the actual
  research/picks endpoint isn't yet — the site is a Supabase-backed SPA and
  the data call only fires after a real login. Run
  `python scripts/discover_assembly_api.py` once with real credentials in
  `.env`; it logs in with a headless browser, records every `/api/*` and
  `*.supabase.co` network call made while the research page loads, and
  dumps them to `data/assembly_discovery.json`. From that we fill in
  `assembly.fetch_research()` for real.
- **Discord**: no automated login — see below.

## Why no Discord bot/self-automation

Automating your own personal Discord account (reading channels by logging
in as "you" via a script) violates Discord's Terms of Service and risks
the account getting limited or banned. Two ToS-compliant options instead:

- **Add a real bot** to the server with read permission, if you or an
  admin there can do that — then this project can pull messages through
  the bot the normal way.
- **Manual export** (what's implemented now): paste messages you care
  about into `data/discord_export.txt`, one per line, optionally prefixed
  with `[YYYY-MM-DD]`. `discord_ingest.py` extracts `$TICKER` mentions as
  picks.

## Credential handling

Everything lives in a local, gitignored `.env`. Nothing is sent anywhere
except the three services' own login endpoints. Scraping a paid site you
have a legitimate account with is a personal risk/ToS tradeoff — not a
technical restriction — worth keeping in mind, especially if this ever
moves off your own machine onto a hosted scheduler.

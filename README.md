# investplaining

Pulls together investment signal for personal analysis:

1. **Robinhood** — current portfolio positions, via the unofficial
   [`robin_stocks`](https://github.com/jmfernandes/robin_stocks) API.
2. **The Assembly** (assemblyprivate.com, branded "The Vault") — a paid
   research membership site. Its weekly recaps' "Team moves" section is
   itself sourced from a private Discord server (confirmed to be the same
   group this project originally set out to read) and already structures
   each trade: ticker, action, date, price, trader alias, and a link back
   to the original Discord message.
3. **Manual Discord paste** — fallback for anything Assembly's own
   pipeline doesn't pick up (see "Why no Discord bot" below).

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
python -m investplaining.assembly       # sync weekly recaps -> picks
python -m investplaining.discord_ingest # ingest data/discord_export.txt (fallback)
python -m investplaining.analyze        # cross-reference report
```

## Status

Both pipelines are confirmed working end-to-end against real accounts:

- **Robinhood**: logs in, handles the in-app device-approval 2FA flow (or
  TOTP, if `ROBINHOOD_TOTP_SECRET` is set), pulls current positions.
- **The Assembly**: logs in via its custom `/api/auth` endpoint, then
  calls its TanStack Start "server functions" directly (`assembly.py`,
  `seroval.py`). `sync_recaps()` walks every published weekly recap and
  flattens each analyst's trades/ideas into deduped pick rows. The
  server-function hashes in `assembly.py` are content-addressed by the
  site's build — if a sync starts failing, re-run
  `scripts/discover_assembly_api.py` (needs real credentials in `.env`;
  it logs in with a headless browser and records the calls the research
  pages make) and update the hashes.
- **Discord manual paste**: unchanged, still available as a fallback —
  see below.

## Why no Discord bot/self-automation

Automating your own personal Discord account (reading channels by logging
in as "you" via a script) violates Discord's Terms of Service and risks
the account getting limited or banned. Since Assembly's own recap data
already carries structured trades sourced from that same Discord, this
is largely moot for the main signal — but for anything outside what
Assembly surfaces, two ToS-compliant options:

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

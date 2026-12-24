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
python -m investplaining.prices         # cache historical prices for every pick symbol
python -m investplaining.backtest       # paper-trade "follow every call" backtest
python -m investplaining.advisor        # ask Claude for structured rebalancing suggestions
python -m investplaining.news AAPL TSLA # recent headlines for a symbol (Finnhub)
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
- **Prices + backtest**: `prices.py` pulls daily closes (equities via
  Robinhood's own historicals, crypto via its crypto historicals) for
  every symbol referenced in a pick, no extra API/host needed since it
  reuses the Robinhood login. `backtest.py` replays "follow every
  buy/add/sell/trim/short call" as a paper trade per source/analyst —
  **no real orders are ever placed**, it only reads historical prices.
  Confirmed running against real data (91 picks, 24+ symbols).

### Backtest limitations (read before trusting any number it prints)

- **Barely any history yet.** The Assembly only has ~3 published weekly
  recaps so far. Every number out of `backtest.py` right now is
  directional at best, not a verdict — there just isn't enough data for
  statistical significance. This'll improve automatically as more weekly
  recaps publish.
- **Lookahead bias is handled, but only one way.** Trades execute at the
  first price on/after the recap's *publish* time, not the trade's own
  date — realistic for how you'd actually receive this signal weekly.
- **"Sell"/"trim" calls referencing a position opened before our tracking
  started get skipped** (no entry price to pair them with) — currently
  21 of them. This understates how often these analysts correctly exit
  positions, since we can only score entries+exits we've both observed.
- **Options rows aren't simulated** (different payoff structure; would
  need a real options-pricing model, not a flat per-trade P&L).
- A couple of tickers have no Robinhood price history (`CSU.TO`, a
  Toronto-listed stock; `FZROX`, a Fidelity mutual fund) and are skipped.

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

## Portfolio advisor (`investplaining.advisor`)

A Claude-powered agent, triggered on demand from the dashboard, that
reads your holdings, recent Assembly/Discord picks, their backtest track
record (so a poor-performing analyst's call carries less weight), Smart
Money context pulled live from Assembly (insider-buying filings and
which curated institutional investors hold a symbol — ignoring
index-fund "holders" like State Street/Vanguard, which own almost
everything and aren't meaningful signal), and recent news headlines
(Finnhub, optional). It returns a short narrative plus a structured list
of suggested trades (symbol/action/size/confidence/reasoning).

**This only ever produces a suggestion.** Nothing in this codebase places,
modifies or queues a real order — same boundary as the backtest. You
review the output and act on it yourself in Robinhood, or don't.

Needs `ANTHROPIC_API_KEY` (console.anthropic.com → API Keys). Optional:
`ADVISOR_MODEL` (defaults to `claude-sonnet-5-6`) and `FINNHUB_API_KEY`
(finnhub.io free tier) for the news context — the advisor still runs
without it, just with one less input.

## Chat prompt and memory

On the Advisor page, **Copy for chat** builds one prompt from your holdings,
picks, news and saved memory, to paste into claude.ai instead of paying for
an API call. **Memory** is an investor profile plus notes (paste back the
MEMORY NOTE a chat ends with). It is stored in the database and included in
both the chat prompt and API recommendations.

### Live holdings in chat

Instead of syncing, add Robinhood's connector in Claude
(`https://agent.robinhood.com/mcp/trading`) and paste the prompt into a chat
with it turned on. The prompt tells Claude to read only. The connector can
also trade in a separate Agentic account: leave that unfunded and turn trade
approvals on in the Robinhood app.

## Credential handling

The Robinhood session token and device ID are saved beside the database
(`robinhood.pickle`, `robinhood_device_token`) so you aren't asked to
approve every sync. Anyone who can read that volume can use the session;
delete both files to forget it.

Everything lives in a local, gitignored `.env`. Nothing is sent anywhere
except the three services' own login endpoints. Scraping a paid site you
have a legitimate account with is a personal risk/ToS tradeoff — not a
technical restriction — worth keeping in mind, especially if this ever
moves off your own machine onto a hosted scheduler.

## Web dashboard (`investplaining.web.app`)

A single-user dashboard over everything above: holdings, a filterable
picks table, cross-reference, and the backtest — with charts, built with
FastAPI + server-rendered Jinja2 templates (no JS framework). Run it
locally with:

```bash
DASHBOARD_PASSWORD=choose-something uvicorn investplaining.web.app:app --reload
```

then open http://localhost:8000. Leaving `DASHBOARD_PASSWORD` unset
disables the login gate entirely — fine for local-only use, never do
that on a public deployment.

### Deploying to Railway

This holds real brokerage data and a paid subscription's content, so
**access control matters more than usual** here. The design:

- **Assembly syncs automatically** (`APScheduler`, every 24h + once on
  boot) — its login is plain email/password, safe to automate.
- **Robinhood stays manual-trigger only**, via a button on the Overview
  page — its 2FA is an in-app device-approval tap (no TOTP option on
  this account), so it needs you there, phone in hand, when it runs.
  There's no way to script around a human tap; don't try to.
- A single shared password (`DASHBOARD_PASSWORD`) gates the whole app
  via a signed session cookie. This is a personal tool, not a multi-user
  app — that's the entire access model. **Do not deploy without setting
  it** (and a real `SESSION_SECRET`), or anyone with the URL sees your
  real holdings.

Steps (in Railway's own web UI — I can't drive that part, it needs your
Railway login):

1. **New Project → Deploy from GitHub repo**, pick this repo/branch.
   Railway's Railpack builder auto-detects Python from `pyproject.toml`
   + `requirements.txt`; `railpack.json` pins the explicit start command
   (Railpack's own FastAPI auto-detection only looks for a root-level
   `main.py`, which doesn't match this project's `src/` layout).
2. **Add a volume**, mount path `/data`. SQLite needs a persistent disk —
   without this, every redeploy wipes your synced data.
3. **Service → Variables**, set:
   - `DB_PATH=/data/investplaining.db`
   - `DASHBOARD_PASSWORD=<pick something strong>`
   - `SESSION_SECRET=<random string, e.g. `openssl rand -hex 32`>`
   - `ROBINHOOD_USERNAME`, `ROBINHOOD_PASSWORD` (manual-trigger sync only)
   - `ASSEMBLY_EMAIL`, `ASSEMBLY_PASSWORD` (used by the scheduled sync)
   - `ANTHROPIC_API_KEY` (for the portfolio advisor; optional, that page
     just stays disabled without it)
   - `FINNHUB_API_KEY` (optional — adds news context to the advisor)
4. Deploy. First boot primes an Assembly sync automatically; visit the
   Overview page and tap "Sync Robinhood now" once, approving the login
   on your phone, to populate holdings.

**Real tradeoff, not just a formality:** putting live Robinhood and
Assembly passwords on Railway means a third-party host holds credentials
to your brokerage and a paid account, 24/7. That's a materially different
risk profile than everything staying on your own machine/this session,
which was the default until you asked for this. Worth remembering if
Railway (or anyone with access to that project) is ever compromised.

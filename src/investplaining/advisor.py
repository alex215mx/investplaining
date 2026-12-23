"""Portfolio-advisor agent: asks Claude for structured rebalancing
suggestions, given everything else this project already collects.

IMPORTANT: this only ever produces a *suggestion* for a human to review.
Nothing here places, modifies or queues a real trade -- same boundary as
backtest.py. The output is one narrative paragraph plus a list of
proposed trades (symbol/action/size/confidence/reasoning) which the
dashboard displays for you to act on yourself, or not, in Robinhood.
"""

import json
from collections import defaultdict

import anthropic

from . import assembly, backtest, config, db, news

SYSTEM_PROMPT = """You are a careful investment research assistant helping a retail investor \
think through rebalancing their own portfolio. You are given their current Robinhood \
holdings, recent buy/sell/trim calls from a private Discord/newsletter group they \
follow ("The Assembly"), a backtest of how well that group's past calls have performed, \
institutional/insider context, and recent news headlines.

Be concrete and specific. Weigh the backtest track record of each analyst, not just \
their latest call -- an analyst with a poor win rate should carry less weight than one \
with a strong one. Index funds (State Street, Vanguard, Geode, BlackRock) showing up as \
"superinvestor" holders of a mega-cap stock is not meaningful signal (they hold almost \
everything); a concentrated/active manager taking a position is more meaningful. \
Insider buying is a stronger signal than insider selling (which is often routine). \
Don't recommend anything purely because this data exists -- holding/doing nothing is a \
valid recommendation when nothing warrants a change.

This is a suggestion for the user to review, never an instruction that gets executed \
automatically. You are not placing any trades.

Respond with ONLY a JSON object (no markdown fences, no prose outside the JSON) matching \
this shape:
{
  "narrative": "2-4 paragraph plain-English overview of your overall reasoning and the \
state of the portfolio",
  "trades": [
    {
      "symbol": "TICKER",
      "action": "buy" | "add" | "trim" | "sell" | "hold",
      "size": "rough guidance, e.g. 'trim ~25%' or 'small starter position' or 'n/a for hold'",
      "confidence": "low" | "medium" | "high",
      "reasoning": "1-3 sentences specific to this symbol"
    }
  ]
}
"""


def _backtest_context() -> dict:
    """Analyst-level win rate + P&L from the existing backtest engine."""
    result = backtest.run_backtest()
    by_analyst = defaultdict(list)
    for t in result.closed_trades:
        by_analyst[t.analyst or "?"].append(t)

    analyst_stats = {}
    for analyst, trades in by_analyst.items():
        wins = sum(1 for t in trades if t.pnl_pct > 0)
        analyst_stats[analyst] = {
            "closed_trades": len(trades),
            "win_rate": round(wins / len(trades), 2) if trades else None,
            "avg_pnl_pct": round(sum(t.pnl_pct for t in trades) / len(trades) * 100, 1) if trades else None,
        }

    open_positions = backtest.mark_to_market(result)
    return {"analyst_track_record": analyst_stats, "open_backtest_positions": open_positions}


def gather_context(news_days: int = 7) -> dict:
    """Pull together everything the advisor needs to reason about: current
    holdings, active picks, backtest track record, Smart Money context, and
    recent news -- all for the set of symbols that actually matter (held or
    recently picked)."""
    holdings = [dict(r) for r in db.latest_positions()]
    picks = [dict(r) for r in db.all_picks()]
    recent_picks = [p for p in picks if p.get("call_type") != "idea"][:60]

    symbols = {h["symbol"] for h in holdings} | {p["symbol"] for p in recent_picks if p.get("symbol")}

    smart_money = {"insider_buying": {}, "superinvestor_holders": {}}
    try:
        with assembly.make_client() as client:
            assembly.login(client)
            smart_money["insider_buying"] = assembly.insider_buying_for_symbols(client, symbols)
            smart_money["superinvestor_holders"] = assembly.superinvestor_holders_of(client, symbols)
    except Exception as e:
        smart_money["error"] = str(e)

    headlines = {}
    if config.FINNHUB_API_KEY:
        for symbol in symbols:
            articles = news.fetch_company_news(symbol, days=news_days)
            if articles:
                headlines[symbol] = articles

    return {
        "holdings": holdings,
        "recent_picks": recent_picks,
        "backtest": _backtest_context(),
        "smart_money": smart_money,
        "news": headlines,
    }


def build_user_message(context: dict) -> str:
    return (
        "Here is the current data. Use it to produce your JSON recommendation.\n\n"
        f"CURRENT HOLDINGS:\n{json.dumps(context['holdings'], indent=2, default=str)}\n\n"
        f"RECENT PICKS FROM THE ASSEMBLY/DISCORD (most recent first):\n"
        f"{json.dumps(context['recent_picks'], indent=2, default=str)}\n\n"
        f"BACKTEST TRACK RECORD (how these calls have performed historically):\n"
        f"{json.dumps(context['backtest'], indent=2, default=str)}\n\n"
        f"SMART MONEY CONTEXT (insider filings, institutional holders):\n"
        f"{json.dumps(context['smart_money'], indent=2, default=str)}\n\n"
        f"RECENT NEWS HEADLINES:\n{json.dumps(context['news'], indent=2, default=str)}\n"
    )


def generate_recommendation() -> dict:
    """Build context, call Claude, parse + store the result. Returns the
    parsed {narrative, trades} dict."""
    if not config.ANTHROPIC_API_KEY:
        raise RuntimeError("ANTHROPIC_API_KEY is not set.")

    context = gather_context()
    client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)
    response = client.messages.create(
        model=config.ADVISOR_MODEL,
        max_tokens=4096,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": build_user_message(context)}],
    )
    raw = response.content[0].text.strip()
    # Models sometimes wrap JSON in a fence despite instructions -- strip it.
    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]
        raw = raw.strip()

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"Advisor returned non-JSON output: {e}\n\nRaw response:\n{raw[:2000]}")

    db.insert_recommendation(
        narrative=parsed.get("narrative", ""),
        trades_json=json.dumps(parsed.get("trades", [])),
        model=config.ADVISOR_MODEL,
    )
    return parsed


if __name__ == "__main__":
    db.init_db()
    result = generate_recommendation()
    print(result["narrative"])
    print()
    for t in result["trades"]:
        print(f"  {t['symbol']:<6} {t['action']:<5} {t['size']:<20} ({t['confidence']})  {t['reasoning']}")

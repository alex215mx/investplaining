"""Paper-trading backtest: "if I'd followed every buy/sell/trim/short call
from a source, how would that have done?" No real orders are ever placed
here -- this only replays historical picks against historical prices.

Design choices worth knowing about:

- Execution uses `known_at` (when a subscriber could actually have seen the
  call -- the recap's publish time for Assembly), not the trade's own
  date. Assembly publishes weekly, so a Monday buy might not be visible to
  you until the following weekend; pricing the fill off the trade date
  instead would be lookahead bias.
- Each buy/add/short signal opens a fixed-notional "unit" position
  (`capital_per_trade`); sell/trim/short close the oldest open unit for
  that symbol FIFO (signed-net model: buy/add = +1 unit, sell/trim/short
  = -1 unit). This is a simplification -- it doesn't try to size positions
  the way a real trader would, just evaluates "was following this call a
  good idea."
- Options rows (asset_type == 'option', or call_type starting with
  "options") and 'idea' rows (narrative only, not an executed trade) are
  excluded from the equity simulation and reported separately as skipped.
- Fees/slippage are modeled as a flat round-trip bps haircut -- tune via
  `slippage_bps`.

With only a few weeks of recap history so far, treat any numbers from this
as directional, not statistically meaningful -- there just isn't enough
data yet for a real verdict. It'll get more meaningful as more weekly
recaps accumulate.
"""

from collections import defaultdict
from dataclasses import dataclass, field

from . import db, prices

LONG_OPEN = {"buy", "add"}
CLOSE_OR_SHORT = {"sell", "trim", "short"}
EXCLUDED_CALL_TYPES = {"idea"}


@dataclass
class Lot:
    direction: int  # +1 long, -1 short
    entry_date: str
    entry_price: float
    analyst: str | None
    source: str


@dataclass
class ClosedTrade:
    symbol: str
    source: str
    analyst: str | None
    direction: int
    entry_date: str
    entry_price: float
    exit_date: str
    exit_price: float
    pnl_pct: float
    pnl_dollars: float


@dataclass
class BacktestResult:
    closed_trades: list = field(default_factory=list)
    open_lots: dict = field(default_factory=dict)  # symbol -> Lot, still open at end
    skipped: list = field(default_factory=list)  # (reason, pick row) pairs


def _is_tradeable(pick) -> bool:
    if pick["call_type"] in EXCLUDED_CALL_TYPES:
        return False
    if pick["asset_type"] == "option":
        return False
    if (pick["call_type"] or "").startswith("options"):
        return False
    return pick["call_type"] in LONG_OPEN or pick["call_type"] in CLOSE_OR_SHORT


def run_backtest(capital_per_trade: float = 1000.0, slippage_bps: float = 10.0) -> BacktestResult:
    db.init_db()
    all_picks = [p for p in db.all_picks() if _is_tradeable(p)]
    all_picks.sort(key=lambda p: (p["known_at"] or p["pick_date"] or ""))

    result = BacktestResult()
    open_lots: dict[str, list[Lot]] = defaultdict(list)

    for pick in all_picks:
        symbol = pick["symbol"]
        known_date = (pick["known_at"] or pick["pick_date"] or "")[:10]
        if not known_date:
            result.skipped.append(("no date", dict(pick)))
            continue

        fill = prices.get_price_on_or_after(symbol, known_date)
        if fill is None:
            result.skipped.append(("no price data", dict(pick)))
            continue
        fill_date, fill_price = fill

        is_entry = pick["call_type"] in LONG_OPEN
        slip = 1 + (slippage_bps / 10000 if is_entry else -slippage_bps / 10000)
        exec_price = fill_price * slip

        if is_entry:
            open_lots[symbol].append(
                Lot(direction=1, entry_date=fill_date, entry_price=exec_price, analyst=pick["analyst"], source=pick["source"])
            )
        else:
            direction = -1 if pick["call_type"] == "short" and not open_lots[symbol] else None
            if open_lots[symbol]:
                lot = open_lots[symbol].pop(0)
                pnl_pct = (exec_price - lot.entry_price) / lot.entry_price * lot.direction
                result.closed_trades.append(
                    ClosedTrade(
                        symbol=symbol,
                        source=lot.source,
                        analyst=lot.analyst,
                        direction=lot.direction,
                        entry_date=lot.entry_date,
                        entry_price=lot.entry_price,
                        exit_date=fill_date,
                        exit_price=exec_price,
                        pnl_pct=pnl_pct,
                        pnl_dollars=pnl_pct * capital_per_trade,
                    )
                )
            elif pick["call_type"] == "short":
                open_lots[symbol].append(
                    Lot(direction=-1, entry_date=fill_date, entry_price=exec_price, analyst=pick["analyst"], source=pick["source"])
                )
            else:
                result.skipped.append(("sell/trim with no open position", dict(pick)))

    for symbol, lots in open_lots.items():
        for lot in lots:
            result.open_lots[f"{symbol}:{lot.entry_date}"] = lot

    return result


def mark_to_market(result: BacktestResult, capital_per_trade: float = 1000.0) -> list[dict]:
    """Unrealized P&L for lots still open at the end of available price data."""
    rows = []
    for key, lot in result.open_lots.items():
        symbol = key.split(":")[0]
        latest = prices.get_price_on_or_before(symbol, "9999-12-31")
        if latest is None:
            continue
        latest_date, latest_price = latest
        pnl_pct = (latest_price - lot.entry_price) / lot.entry_price * lot.direction
        rows.append(
            {
                "symbol": symbol,
                "analyst": lot.analyst,
                "source": lot.source,
                "entry_date": lot.entry_date,
                "entry_price": lot.entry_price,
                "as_of_date": latest_date,
                "as_of_price": latest_price,
                "pnl_pct": pnl_pct,
                "pnl_dollars": pnl_pct * capital_per_trade,
            }
        )
    return rows


def summarize(result: BacktestResult, capital_per_trade: float = 1000.0):
    trades = result.closed_trades
    print(f"=== Closed trades: {len(trades)} ===")
    if trades:
        wins = [t for t in trades if t.pnl_pct > 0]
        total_pnl = sum(t.pnl_dollars for t in trades)
        avg_pct = sum(t.pnl_pct for t in trades) / len(trades)
        print(f"Win rate: {len(wins)}/{len(trades)} ({100*len(wins)/len(trades):.0f}%)")
        print(f"Avg return per trade: {avg_pct*100:+.2f}%")
        print(f"Total P&L (at ${capital_per_trade:.0f}/trade): ${total_pnl:+,.2f}")

        by_analyst = defaultdict(list)
        for t in trades:
            by_analyst[t.analyst or "?"].append(t)
        print("\n--- By analyst ---")
        for analyst, ts in sorted(by_analyst.items(), key=lambda kv: -sum(t.pnl_dollars for t in kv[1])):
            pnl = sum(t.pnl_dollars for t in ts)
            w = sum(1 for t in ts if t.pnl_pct > 0)
            print(f"  {analyst:<20} {len(ts):>3} trades  win {w}/{len(ts)}  P&L ${pnl:+,.2f}")

        print("\n--- Individual trades ---")
        for t in sorted(trades, key=lambda t: t.exit_date):
            arrow = "long " if t.direction == 1 else "short"
            print(
                f"  {t.symbol:<6} {arrow} {t.entry_date}@${t.entry_price:<8.2f} -> "
                f"{t.exit_date}@${t.exit_price:<8.2f}  {t.pnl_pct*100:+6.2f}%  ({t.analyst})"
            )

    mtm = mark_to_market(result, capital_per_trade)
    if mtm:
        print(f"\n=== Still open (unrealized, marked to latest price): {len(mtm)} ===")
        for r in mtm:
            print(
                f"  {r['symbol']:<6} entered {r['entry_date']}@${r['entry_price']:.2f}, "
                f"now ${r['as_of_price']:.2f} ({r['as_of_date']})  {r['pnl_pct']*100:+.2f}%  ({r['analyst']})"
            )

    if result.skipped:
        print(f"\n=== Skipped: {len(result.skipped)} ===")
        reasons = defaultdict(int)
        for reason, _ in result.skipped:
            reasons[reason] += 1
        for reason, n in reasons.items():
            print(f"  {reason}: {n}")


if __name__ == "__main__":
    result = run_backtest()
    summarize(result)

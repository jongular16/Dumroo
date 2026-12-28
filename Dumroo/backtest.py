"""Reproducible 2023-2025 AMZN development backtest. No reserve access."""
import csv
import json
from collections import defaultdict
from pathlib import Path
from statistics import stdev

from factors import CFG, FACTORS, OUT, build, load, write
from demo import decide, simulate

TRADE_FIELDS = ("trade_id", "entry_date", "exit_date", "status", "additions",
                "shares_purchased", "entry_cost_with_fees", "exit_proceeds_after_fee",
                "net_pnl_or_unrealized", "return_on_cost_pct")


def buy_hold(prices, capital, cost_bps):
    """Whole synthetic adjusted shares, first open purchase, then hold."""
    fee = cost_bps / 10000
    first = prices[0]
    adjusted_open = first["open"] * first["adjusted_close"] / first["close"]
    shares = int(capital / (adjusted_open * (1 + fee)))
    cash = capital - shares * adjusted_open * (1 + fee)
    return [cash + shares * r["adjusted_close"] for r in prices], shares * adjusted_open * fee


def maximum_drawdown(curve, capital):
    peak = capital
    worst = 0
    for value in curve:
        peak = max(peak, value)
        worst = min(worst, 100 * (value / peak - 1))
    return worst


def stats(ledger, cfg):
    capital = cfg["initial_cash"]
    curve = [r["equity"] for r in ledger]
    closed = [r for r in ledger if r["fill_at_open"] == "SELL"]
    exposed = [r for r in ledger if r["shares"]]
    months = defaultdict(list)
    for r in ledger:
        months[r["date"][:7]].append(r)
    daily_returns = [curve[0]/capital-1] + [curve[i]/curve[i-1]-1 for i in range(1,len(curve))]
    volatility = stdev(daily_returns) * 252**0.5 if len(daily_returns)>1 else 0
    return {
        "start": ledger[0]["date"], "end": ledger[-1]["date"],
        "sessions": len(ledger), "ending_equity": round(curve[-1], 2),
        "return_pct": round(100 * (curve[-1] / capital - 1), 4),
        "annualized_return_pct": round(100*((curve[-1]/capital)**(252/len(curve))-1),4),
        "annualized_volatility_pct": round(100*volatility,4),
        "zero_cash_rate_sharpe": round((sum(daily_returns)/len(daily_returns))*252/volatility,4) if volatility else None,
        "worst_day_pct": round(100*min(daily_returns),4),
        "max_drawdown_pct": round(maximum_drawdown(curve, capital), 4),
        "fees_paid": round(sum(r["fee"] for r in ledger), 2),
        "entries": sum(r["fill_at_open"] == "BUY" for r in ledger),
        "additions": sum(r["fill_at_open"] == "ADD" for r in ledger),
        "closed_holdings": len(closed),
        "closed_win_rate_pct": round(100 * sum(r["realized_pnl"] > 0 for r in closed) / len(closed), 4) if closed else None,
        "closed_net_pnl": round(sum(r["realized_pnl"] for r in closed), 2),
        "exposed_sessions_pct": round(100 * len(exposed) / len(ledger), 4),
        "average_exposure_pct": round(sum(100 * r["shares"] * r["close"] / r["equity"] for r in ledger) / len(ledger), 4),
        "peak_exposure_pct": round(max(100 * r["shares"] * r["close"] / r["equity"] for r in ledger), 4),
        "target_months": sum(any(r["target_reached"] for r in rs) for rs in months.values()),
        "loss_limit_months": sum(any(r["month_halt"] for r in rs) for rs in months.values()),
        "portfolio_halt": any(r["portfolio_halt"] for r in ledger),
        "overnight_stop_gaps": sum(r["gap_beyond_stop_pct"] < 0 for r in ledger),
        "open_holding": {"shares": ledger[-1]["shares"],
                         "cost_basis": ledger[-1]["cost_basis"],
                         "marked_value": round(ledger[-1]["shares"] * ledger[-1]["close"], 2),
                         "unrealized_pnl_before_exit_fee": round(ledger[-1]["shares"] * ledger[-1]["close"] - ledger[-1]["cost_basis"], 2)}
    }


def trade_rows(ledger):
    groups = defaultdict(list)
    for row in ledger:
        if row["trade_id"] != "":
            groups[row["trade_id"]].append(row)
    trades = []
    for trade_id, records in groups.items():
        purchases = [r for r in records if r["fill_at_open"] in ("BUY", "ADD")]
        if not purchases:
            raise ValueError("Trade has no opening purchase")
        sale = next((r for r in records if r["fill_at_open"] == "SELL"), None)
        spent = sum(r["units"]*r["open"] + r["fee"] for r in purchases)
        net_pnl = sale["realized_pnl"] if sale else records[-1]["shares"]*records[-1]["close"]-records[-1]["cost_basis"]
        trades.append({"trade_id":trade_id, "entry_date":purchases[0]["date"],
                       "exit_date":sale["date"] if sale else "",
                       "status":"CLOSED" if sale else "OPEN",
                       "additions":sum(r["fill_at_open"]=="ADD" for r in purchases),
                       "shares_purchased":sum(r["units"] for r in purchases),
                       "entry_cost_with_fees":round(spent,2),
                       "exit_proceeds_after_fee":round(sale["units"]*sale["open"]-sale["fee"],2) if sale else "",
                       "net_pnl_or_unrealized":round(net_pnl,2),
                       "return_on_cost_pct":round(100*net_pnl/spent,4)})
    return trades


def monthly_rows(dates, curves, capital):
    monthly = defaultdict(list)
    for i, day in enumerate(dates):
        monthly[day[:7]].append(i)
    result = []
    previous = {name: capital for name in curves}
    for month, indices in monthly.items():
        record = {"month": month, "through": dates[indices[-1]]}
        for name, curve in curves.items():
            final = curve[indices[-1]]
            record[name + "_return_pct"] = round(100 * (final / previous[name] - 1), 4)
            previous[name] = final
        result.append(record)
    return result


def svg_chart(path, dates, curves, title, percent=False):
    width, height = 1000, 350
    values = [v for seq in curves.values() for v in seq]
    low, high = min(values), max(values)
    if high == low:
        high += 1
    colors = ("#116466", "#e09f3e", "#537895", "#777777")
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
             '<rect width="100%" height="100%" fill="white"/>',
             f'<text x="55" y="27" font-family="Arial" font-size="18">{title}</text>',
             '<line x1="55" y1="315" x2="965" y2="315" stroke="#777"/>',
             '<line x1="55" y1="45" x2="55" y2="315" stroke="#777"/>',
             f'<text x="5" y="55" font-family="Arial" font-size="11">{high:.1f}{"%" if percent else ""}</text>',
             f'<text x="5" y="310" font-family="Arial" font-size="11">{low:.1f}{"%" if percent else ""}</text>',
             f'<text x="55" y="340" font-family="Arial" font-size="11">{dates[0]}</text>',
             f'<text x="890" y="340" font-family="Arial" font-size="11">{dates[-1]}</text>']
    for n, (name, curve) in enumerate(curves.items()):
        points = " ".join(f"{55+910*i/max(1,len(curve)-1):.1f},{315-260*(v-low)/(high-low):.1f}"
                          for i, v in enumerate(curve))
        parts.append(f'<polyline points="{points}" fill="none" stroke="{colors[n%len(colors)]}" stroke-width="2"/>')
        parts.append(f'<text x="{120+n*185}" y="45" fill="{colors[n%len(colors)]}" font-family="Arial" font-size="12">{name}</text>')
    parts.append('</svg>')
    path.write_text("\n".join(parts), encoding="utf-8")


def run():
    rows = [r for r in build() if r["symbol"] == "AMZN"]
    if any(abs(r["adjusted_close"] - r["close"]) > 0.001 for r in rows):
        raise ValueError("AMZN corporate actions require explicit cash treatment")
    cfg = CFG["example"]
    capital = cfg["initial_cash"]
    ledger = simulate(rows, cfg)
    dates = [r["date"] for r in rows]
    raw = [r for r in load("prices", "date") if r["symbol"] == "SPY" and r["date"] in set(dates)]
    if [r["date"] for r in raw] != dates:
        raise ValueError("Benchmark calendar mismatch")
    spy = [{k: float(r[k]) if k != "date" else r[k] for k in ("date", "open", "close", "adjusted_close")} for r in raw]
    amzn_curve, amzn_buy_fee = buy_hold(rows, capital, cfg["per_side_cost_bps"])
    spy_curve, spy_buy_fee = buy_hold(spy, capital, cfg["per_side_cost_bps"])
    curves = {"strategy": [r["equity"] for r in ledger], "AMZN_buy_hold": amzn_curve,
              "SPY_buy_hold": spy_curve, "cash": [capital] * len(rows)}
    summary = {"strategy": stats(ledger, cfg), "comparisons": {}}
    for name, curve in curves.items():
        summary["comparisons"][name] = {"ending_equity": round(curve[-1], 2),
            "return_pct": round(100 * (curve[-1] / capital - 1), 4),
            "max_drawdown_pct": round(maximum_drawdown(curve, capital), 4)}
    summary["comparisons"]["AMZN_buy_hold"]["entry_fee"] = round(amzn_buy_fee, 2)
    summary["comparisons"]["SPY_buy_hold"]["entry_fee"] = round(spy_buy_fee, 2)
    ablations = []
    for factor in FACTORS:
        alternate = simulate(rows, cfg, factor)
        measure = stats(alternate, cfg)
        ablations.append({"removed_factor": factor,
                          "observed_days": sum(r[factor] is not None for r in rows),
                          "direct_gate_changes": sum(
                              decide(r, r["shares"]>0, r["added"], r["weak_days"], cfg)[0] !=
                              decide(r, r["shares"]>0, r["added"], r["weak_days"], cfg, factor)[0]
                              for r in ledger),
                          "changed_close_actions": sum(a["decision"] != b["decision"] for a,b in zip(ledger, alternate)),
                          "return_pct": measure["return_pct"],
                          "return_delta_vs_full_pct_points": round(measure["return_pct"] - summary["strategy"]["return_pct"], 4),
                          "max_drawdown_pct": measure["max_drawdown_pct"],
                          "entries": measure["entries"], "additions": measure["additions"]})
    target = OUT / "AMZN" / "development"
    target.mkdir(parents=True, exist_ok=True)
    write(target / "ledger.csv", ledger)
    write(target / "daily_comparison.csv", [dict(date=d, **{k: round(v[i], 4) for k,v in curves.items()}) for i,d in enumerate(dates)])
    monthly = monthly_rows(dates, curves, capital)
    by_month = defaultdict(list)
    for row in ledger:
        by_month[row["date"][:7]].append(row)
    for row in monthly:
        records = by_month[row["month"]]
        row["target_reached_intramonth"] = any(r["target_reached"] for r in records)
        row["loss_limit_hit_intramonth"] = any(r["month_halt"] for r in records)
    write(target / "monthly.csv", monthly)
    write(target / "ablations.csv", ablations)
    write(target / "trades.csv", trade_rows(ledger), fields=TRADE_FIELDS)
    (target / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    svg_chart(target / "equity.svg", dates, curves, "Development equity (USD)")
    drawdowns = {}
    for name, curve in curves.items():
        peak = capital
        seq = []
        for value in curve:
            peak = max(peak, value)
            seq.append(100 * (value / peak - 1))
        drawdowns[name] = seq
    svg_chart(target / "drawdown.svg", dates, drawdowns, "Development drawdown", True)
    s = summary["strategy"]
    lines = ["# AMZN development performance (2023–2025)", "",
             "Historical simulation, USD 10,000 starting cash; no live orders. Signals use the close and fill at the next open. All returns use the same 752 dates.", "",
             "| Portfolio | Ending equity | Return | Maximum drawdown |", "|---|---:|---:|---:|"]
    for name, item in summary["comparisons"].items():
        lines.append(f'| {name} | ${item["ending_equity"]:,.2f} | {item["return_pct"]:.2f}% | {item["max_drawdown_pct"]:.2f}% |')
    lines += ["", f'Fees paid: ${s["fees_paid"]:.2f}. Entries: {s["entries"]}; additions: {s["additions"]}; closed holdings: {s["closed_holdings"]}.',
              f'Closed holding win rate: {s["closed_win_rate_pct"] if s["closed_win_rate_pct"] is not None else "n/a"}%. Exposure: {s["exposed_sessions_pct"]:.2f}% of sessions; average equity exposure: {s["average_exposure_pct"]:.2f}%.',
              f'Annualized return: {s["annualized_return_pct"]:.2f}%; annualized daily volatility: {s["annualized_volatility_pct"]:.2f}%; worst daily portfolio return: {s["worst_day_pct"]:.2f}%.',
              f'Months reaching the 2% target: {s["target_months"]}; months hitting the 4% loss limit: {s["loss_limit_months"]}; permanent portfolio halt: {s["portfolio_halt"]}.',
              f'Open holding: {s["open_holding"]["shares"]} shares; unrealized P&L before an exit fee: ${s["open_holding"]["unrealized_pnl_before_exit_fee"]:,.2f}.',
              "", "## One-factor removal", "", "| Removed factor | Direct gate changes | Full-run action changes | Return | Return change (points) | Drawdown |", "|---|---:|---:|---:|---:|---:|"]
    for a in ablations:
        lines.append(f'| {a["removed_factor"]} | {a["direct_gate_changes"]} | {a["changed_close_actions"]} | {a["return_pct"]:.2f}% | {a["return_delta_vs_full_pct_points"]:+.2f} | {a["max_drawdown_pct"]:.2f}% |')
    lines += ["", "Direct gate changes hold the full strategy's position state fixed; full-run changes rerun the entire portfolio and include downstream effects. ACSI and execution are replaced at their passing floors, news vetoes are removed, Z is set to the dip threshold and SPY trend to zero. The dates and costs stay identical. These counterfactuals show sensitivity, not causal value. News covers only scheduled Fed events; a day without an event has no news observation. See `trades.csv` for holding-level accounting with additions grouped into each holding.",
              "", "## Limits", "", "A close-triggered loss rule fills at the next open, so gaps can exceed the limit. Whole shares and 10 bps per side are modeled; spreads, slippage, taxes and interest are absent. Open holdings are not forced sold. SPY uses adjusted prices as a total-return proxy and pays the same entry fee. Results are selected-sample development evidence, not a return forecast or a final reserve result.", ""]
    (target / "report.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"Development report: {target / 'report.md'}")
    return summary


if __name__ == "__main__":
    run()

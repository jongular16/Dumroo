"""One-time 2026 reserve evaluation after a verified development freeze."""
import csv
import hashlib
import io
import json
import shutil
import tempfile
from pathlib import Path
from zipfile import ZipFile

from backtest import buy_hold, maximum_drawdown, monthly_rows, stats, svg_chart, trade_rows, TRADE_FIELDS
from demo import simulate
from factors import CFG, OUT, ROOT, build, write
from freeze import verify

ARCHIVE = ROOT / "reserve" / "2026_inputs.zip"
TARGET = OUT / "AMZN" / "final_2026"


def archive_rows(archive, name):
    matches = [p for p in archive.namelist() if Path(p).name == name + ".csv"]
    if len(matches) > 1:
        raise ValueError(f"Ambiguous reserve file: {name}")
    if not matches:
        return []
    with archive.open(matches[0]) as stream:
        return list(csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8-sig")))


def merged_inputs(workspace):
    """Merge raw reserve rows with development warm-up in an isolated directory."""
    names = {"prices": ("date", "symbol"), "fed": ("date",),
             "annotations": ("date",), "quarterly": ("released", "symbol"),
             "satisfaction": ("released", "symbol")}
    with ZipFile(ARCHIVE) as archive:
        for name, keys in names.items():
            with (ROOT / "inputs" / (name + ".csv")).open(encoding="utf-8-sig", newline="") as f:
                base = list(csv.DictReader(f))
            added = archive_rows(archive, name)
            date_key = keys[0]
            added = [r for r in added if r[date_key] >= "2026-01-01"]
            if name in ("prices", "quarterly", "satisfaction"):
                base = [r for r in base if r["symbol"] in ("AMZN", "SPY")]
                added = [r for r in added if r["symbol"] in ("AMZN", "SPY")]
            combined = {tuple(r[k] for k in keys): r for r in base}
            for r in added:
                key = tuple(r[k] for k in keys)
                if key in combined:
                    raise ValueError(f"Duplicate reserve {name} row: {key}")
                combined[key] = r
            rows = sorted(combined.values(), key=lambda r: tuple(r[k] for k in keys))
            if name == "prices" and not any(r["date"] >= "2026-01-01" for r in rows):
                raise ValueError("No reserve 2026 price rows")
            path = workspace / (name + ".csv")
            with path.open("w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
    # An unscored new Fed event is an explicit evidence gap, never a neutral rating.
    with (workspace / "fed.csv").open(encoding="utf-8", newline="") as f:
        events = list(csv.DictReader(f))
    with (workspace / "annotations.csv").open(encoding="utf-8", newline="") as f:
        labels = list(csv.DictReader(f))
    known = {r["date"] for r in labels}
    for event in events:
        if event["date"] not in known:
            labels.append({"date": event["date"], "k": "", "ai_note": "No publication-time score supplied"})
    with (workspace / "annotations.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=("date", "k", "ai_note"))
        writer.writeheader()
        writer.writerows(sorted(labels, key=lambda r: r["date"]))


def run():
    verify()
    if TARGET.exists():
        raise ValueError("Final evaluation already exists; reserve run is one-time")
    with tempfile.TemporaryDirectory(prefix="dumroo-final-") as location:
        workspace = Path(location)
        merged_inputs(workspace)
        def reader(name, key):
            with (workspace / (name + ".csv")).open(encoding="utf-8", newline="") as f:
                return sorted(csv.DictReader(f), key=lambda r: r[key])
        factor_rows = build(out_dir=workspace / "derived", data_loader=reader)
        rows = [r for r in factor_rows if r["symbol"] == "AMZN" and r["date"] >= "2026-01-01"]
        if not rows or any(abs(r["adjusted_close"]-r["close"]) > 0.001 for r in rows):
            raise ValueError("Missing AMZN reserve dates or corporate actions need explicit accounting")
        dates = [r["date"] for r in rows]
        raw_spy = [r for r in reader("prices", "date") if r["symbol"] == "SPY" and r["date"] in set(dates)]
        if [r["date"] for r in raw_spy] != dates:
            raise ValueError("Reserve SPY calendar mismatch")
        spy = [{k: float(r[k]) if k != "date" else r[k] for k in ("date", "open", "close", "adjusted_close")} for r in raw_spy]
        cfg = CFG["example"]
        ledger = simulate(rows, cfg)  # Fresh cash and no carried 2025 position.
        capital = cfg["initial_cash"]
        amzn_curve, amzn_fee = buy_hold(rows, capital, cfg["per_side_cost_bps"])
        spy_curve, spy_fee = buy_hold(spy, capital, cfg["per_side_cost_bps"])
        curves = {"strategy": [r["equity"] for r in ledger], "AMZN_buy_hold": amzn_curve,
                  "SPY_buy_hold": spy_curve, "cash": [capital] * len(rows)}
        summary = {"period": {"start": dates[0], "end": dates[-1], "sessions": len(rows)},
                   "reserve_archive_sha256": hashlib.sha256(ARCHIVE.read_bytes()).hexdigest(),
                   "strategy": stats(ledger, cfg), "comparisons": {}}
        for name, curve in curves.items():
            summary["comparisons"][name] = {"ending_equity": round(curve[-1], 2),
                "return_pct": round(100*(curve[-1]/capital-1), 4),
                "max_drawdown_pct": round(maximum_drawdown(curve,capital), 4)}
        summary["comparisons"]["AMZN_buy_hold"]["entry_fee"] = round(amzn_fee, 2)
        summary["comparisons"]["SPY_buy_hold"]["entry_fee"] = round(spy_fee, 2)
        summary["unscored_2026_events"] = sum(bool(r["news_event"] and r["news_impact"] is None) for r in rows)
        result = workspace / "result"
        result.mkdir()
        write(result / "ledger.csv", ledger)
        write(result / "monthly.csv", monthly_rows(dates, curves, capital))
        write(result / "trades.csv", trade_rows(ledger), fields=TRADE_FIELDS)
        write(result / "daily_comparison.csv", [dict(date=d, **{k:round(v[i],4) for k,v in curves.items()}) for i,d in enumerate(dates)])
        (result / "summary.json").write_text(json.dumps(summary, indent=2)+"\n",encoding="utf-8")
        svg_chart(result / "equity.svg", dates, curves, "Frozen 2026 reserve equity (USD)")
        drawdowns = {}
        for name, curve in curves.items():
            peak = capital
            values = []
            for value in curve:
                peak = max(peak, value)
                values.append(100*(value/peak-1))
            drawdowns[name] = values
        svg_chart(result / "drawdown.svg", dates, drawdowns, "Frozen 2026 reserve drawdown", True)
        lines = ["# Frozen 2026 reserve evaluation", "",
                 f'Fresh USD {capital:,.0f} portfolio from {dates[0]} through {dates[-1]} ({len(rows)} sessions). No post-reserve tuning.',
                 "", "| Portfolio | Ending equity | Return | Maximum drawdown |", "|---|---:|---:|---:|"]
        for name, item in summary["comparisons"].items():
            lines.append(f'| {name} | ${item["ending_equity"]:,.2f} | {item["return_pct"]:.2f}% | {item["max_drawdown_pct"]:.2f}% |')
        s = summary["strategy"]
        lines += ["", f'Fees paid: ${s["fees_paid"]:.2f}; entries: {s["entries"]}; additions: {s["additions"]}; closed holdings: {s["closed_holdings"]}.',
                  f'Exposed sessions: {s["exposed_sessions_pct"]:.2f}%; target months: {s["target_months"]}; monthly loss-limit months: {s["loss_limit_months"]}; portfolio halt: {s["portfolio_halt"]}.',
                  f'Open holding: {s["open_holding"]["shares"]} shares, marked to market without forced liquidation.',
                  f'Unscored 2026 Fed events: {summary["unscored_2026_events"]}.',
                  "Reserve inputs were checked for availability during collection, so this is a held-out evaluation, not a pristine blind experiment. The period may be a partial year. Same fee and adjusted SPY conventions as the development report.", ""]
        (result / "report.md").write_text("\n".join(lines),encoding="utf-8")
        TARGET.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(result), str(TARGET))
        print(f"Final reserve report: {TARGET / 'report.md'}")
        return summary


if __name__ == "__main__":
    run()

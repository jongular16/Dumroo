"""Build a portable HTML replay from local simulated trades, with no network access."""
import argparse
import csv
import json
import webbrowser

from demo import simulate
from development import settings
from factors import CFG, OUT, ROOT, build, market_trend, relative_z

PAGE = OUT / "Replay.html"
WEEKLY = OUT / "current" / "weekly"


def sample_run():
    """Exercise the real decision engine without loading market data or reviews."""
    from datetime import date, timedelta
    from math import sin

    cfg = settings()
    rows, gaps = [], []
    price, market = 100.0, [400.0]
    day = date(2024, 6, 3)
    # Generate warm-up and an illustrative dip, addition and company exit.
    for n in range(-200, 40):
        index_return = .0007 + .001 * sin(n)
        market.append(market[-1] * (1 + index_return))
        gap = -.035 if n in (6, 14) else .002 * sin(n / 3) + (.004 if n >= 0 else 0)
        opening = price
        price *= 1 + index_return + gap
        if n >= 0:
            rows.append(dict(date=day.isoformat(), symbol="AMZN", open=opening,
                             close=price, adjusted_close=price, acsi=84 if n < 31 else 78,
                             execution_pct=75, quarters_used=4, news_event=None,
                             news_summary=None, news_impact=None,
                             relative_return_z=relative_z(gap, gaps[-60:]),
                             market_trend_pct=market_trend(market[-200:])))
            day += timedelta(days=3 if day.weekday() == 4 else 1)
        gaps.append(gap)
    return {"label": "Synthetic example", "cfg": cfg, "rows": simulate(rows, cfg),
            "reviews": [], "synthetic": True}


def load_ledger(path):
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    for row in rows:
        for key, value in row.items():
            if value in ("True", "False"):
                row[key] = value == "True"
            elif not value:
                row[key] = None
            else:
                try:
                    row[key] = float(value)
                except ValueError:
                    pass
    return rows


def generate():
    policy = settings()
    rows = [r for r in build(out_dir=OUT / "current" / "inputs") if r["symbol"] == "AMZN"]
    if any(abs(r["close"] - r["adjusted_close"]) > .001 for r in rows):
        raise ValueError("AMZN corporate action accounting required.")
    fixed = simulate(rows, policy)
    runs = [{"label": "Development · 2023–25", "cfg": policy, "rows": fixed, "reviews": []}]
    frozen = OUT / "AMZN" / "final_2026" / "ledger.csv"
    if frozen.exists():
        runs.append({"label": "Frozen test · 2026", "cfg": CFG["example"],
                     "rows": load_ledger(frozen), "reviews": []})
    if (WEEKLY / "summary.json").exists():
        summary = json.loads((WEEKLY / "summary.json").read_text(encoding="utf-8"))
        reviews = [json.loads(line) for line in
                   (WEEKLY / "reviews.jsonl").read_text(encoding="utf-8").splitlines() if line]
        adaptive = load_ledger(WEEKLY / "ledger.csv")
        if ([r["date"] for r in adaptive] != [r["date"] for r in rows[:len(adaptive)]]
                or len(reviews) != summary["weeks_reviewed"]
                or len(adaptive) != summary["adaptive"]["sessions"]):
            raise ValueError("Incomplete weekly results. Resume weekly.py before rebuilding.")
        label = "Weekly AI · " + ("partial" if summary["partial"] else "2023–25")
        # A partial API preview can end before the first trade. Open the full
        # development example first until the adaptive replay is complete.
        runs.insert(1 if summary["partial"] else 0,
                    {"label": label, "cfg": policy, "rows": adaptive, "reviews": reviews})
    return render(runs, PAGE)


def render(runs, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(runs, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    template = (ROOT / "replay" / "index.html").read_text(encoding="utf-8")
    html = template.replace("/*STYLES*/", (ROOT / "replay" / "style.css").read_text(encoding="utf-8"))
    html = html.replace("/*DESIGN_CSS*/", (ROOT / "replay" / "design.css").read_text(encoding="utf-8"))
    html = html.replace("<!--DESIGN-->", (ROOT / "replay" / "design.html").read_text(encoding="utf-8"))
    html = html.replace("/*PLAYER*/", (ROOT / "replay" / "player.js").read_text(encoding="utf-8"))
    destination.write_text(html.replace("/*DATA*/", data.replace("<", "\\u003c")), encoding="utf-8")
    print(f"Replay saved to {destination}")
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--open", action="store_true", help="Open the generated replay in your browser")
    parser.add_argument("--sample", action="store_true", help="Generate a separate synthetic replay without private files")
    args = parser.parse_args()
    if not args.sample and not (ROOT / "inputs" / "prices.csv").exists():
        parser.error("Historical inputs are missing. Run with --sample --open for the offline example.")
    page = render([sample_run()], OUT / "Sample.html") if args.sample else generate()
    if args.open:
        webbrowser.open(page.as_uri())

"""Five point-in-time research factors. Python 3.10+, no network."""
from collections import defaultdict
from datetime import date
from pathlib import Path
from statistics import mean, stdev
import csv
import json
import math

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "outputs"
CFG = json.loads((ROOT / "settings.json").read_text(encoding="utf-8"))
FACTORS = ("acsi", "execution_pct", "news_impact", "relative_return_z", "market_trend_pct")


def load(name, key):
    with (ROOT / "inputs" / (name + ".csv")).open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    if any(r[key] >= "2026-01-01" for r in rows):
        raise ValueError("Development must end in 2025. Keep the reserve isolated.")
    return sorted(rows, key=lambda r: r[key])


def write(path, rows, fields=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields or list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def by_symbol(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row["symbol"]].append(row)
    return groups


def days(a, b):
    return (date.fromisoformat(a) - date.fromisoformat(b)).days


def prior(rows, day, ttl):
    # Only date, no reliable publication time. Wait until the next session.
    for row in reversed(rows):
        if row["released"] < day:
            return row if days(day, row["released"]) <= ttl else {}
    return {}


def satisfaction(releases, day):
    r = prior(releases, day, CFG["acsi_max_days"])
    return (int(r["acsi"]), r["released"]) if r else (None, None)


def execution(reports):
    def midpoint(row):
        return (float(row["next_low_usd_m"]) + float(row["next_high_usd_m"])) / 2
    results = []
    for symbol, seq in by_symbol(reports).items():
        history = []
        for i, row in enumerate(seq):
            if i and not 50 < days(row["released"], seq[i-1]["released"]) < 135:
                raise ValueError(f"Check quarterly sequence for {symbol}")
            if i < 5:
                continue
            target, prior_year = midpoint(seq[i-1]), midpoint(seq[i-5])
            actual = float(row["actual_revenue_usd_m"])
            history.append(int(actual >= target > prior_year))
            sample = history[-CFG["execution_quarters"]:]
            results.append(dict(symbol=symbol, released=row["released"],
                                target_usd_m=target, prior_year_usd_m=prior_year,
                                actual_usd_m=actual, success=history[-1], quarters=len(sample),
                                execution_pct=round(100 * mean(sample), 8)))
    return results


def news(events, annotations, spy, calendar):
    # No trade outcomes or later news are passed to the text scorer.
    labels = {r["date"]: r for r in annotations}
    n, w, flat = CFG["reaction_sessions"], CFG["text_weight"], CFG["flat_return"]
    if not 0 <= w <= 1 or n < 1 or flat < 0:
        raise ValueError("Check the news settings.")
    prior_events, records = [], []
    for event in events:
        d = event["date"]
        i = calendar.index(d)
        if prior_events and i <= prior_events[-1][0]:
            raise ValueError("Supply one chronological record per event day.")
        samples = []
        for j, action in prior_events:
            if action != event["action"] or j + n >= i:
                continue
            first = spy[j + 1]
            start = first["open"] * first["adjusted_close"] / first["close"]
            reaction = spy[j + n]["adjusted_close"] / start - 1
            samples.append(0 if reaction < -flat else 1 if reaction > flat else 0.5)
        raw_k = labels[d]["k"]
        k = float(raw_k) if raw_k not in (None, "") else None
        if k is not None and (not math.isfinite(k) or not 0 <= k <= 1):
            raise ValueError("K must be in [0,1].")
        h = mean(samples) if samples else None
        score = None if k is None else k if h is None else w*k + (1-w)*h
        records.append(dict(**event, k=k, h=h, prior_matches=len(samples),
                            news_impact=round(score, 8) if score is not None else None,
                            ai_note=labels[d]["ai_note"]))
        prior_events.append((i, event["action"]))
    return records


def relative_z(today_gap, earlier_gaps):
    sd = stdev(earlier_gaps)
    return round((today_gap - mean(earlier_gaps))/sd, 8) if sd else None


def market_trend(prices):
    return round(100 * (prices[-1] / mean(prices) - 1), 8)


def build(news_labels=None, out_dir=None, data_loader=None):
    output = Path(out_dir) if out_dir is not None else OUT
    reader = data_loader or load
    prices = by_symbol(reader("prices", "date"))
    for seq in prices.values():
        for r in seq:
            for k in ("open", "close", "adjusted_close"):
                r[k] = float(r[k])
                if r[k] <= 0:
                    raise ValueError("Nonpositive price")
    spy = prices.pop("SPY")
    calendar = [r["date"] for r in spy]
    if len(set(calendar)) != len(calendar):
        raise ValueError("Duplicate trading dates")
    events = news(reader("fed", "date"), news_labels if news_labels is not None else reader("annotations", "date"), spy, calendar)
    write(output/"news.csv", events)
    event_day = {r["date"]:r for r in events}
    exec_rows = execution(reader("quarterly", "released"))
    write(output/"execution.csv", exec_rows)
    reports = by_symbol(exec_rows)
    surveys = by_symbol(reader("satisfaction", "released"))
    lookback, window = CFG["z_days"], CFG["trend_days"]
    def ret(seq, i):
        return seq[i]["adjusted_close"] / seq[i-1]["adjusted_close"] - 1
    sp = [r["adjusted_close"] for r in spy]
    market = {d:market_trend(sp[i+1-window:i+1]) for i,d in enumerate(calendar) if i+1>=window}
    rows = []
    for symbol, seq in sorted(prices.items()):
        if [r["date"] for r in seq] != calendar:
            raise ValueError(f"Unaligned sessions for {symbol}")
        gaps = [None] + [ret(seq,i)-ret(spy,i) for i in range(1,len(seq))]
        for i,d in enumerate(calendar):
            if d < CFG["start"]:
                continue
            if i <= lookback or d not in market:
                raise ValueError("Insufficient price warm-up")
            acsi, release = satisfaction(surveys[symbol], d)
            q = prior(reports[symbol], d, CFG["execution_max_days"])
            event = event_day.get(d, {})
            rows.append(dict(date=d, symbol=symbol, open=seq[i]["open"], close=seq[i]["close"],
                             adjusted_close=seq[i]["adjusted_close"], acsi=acsi,
                             execution_pct=q.get("execution_pct"), news_impact=event.get("news_impact"),
                             relative_return_z=relative_z(gaps[i], gaps[i-lookback:i]),
                             market_trend_pct=market[d], acsi_released=release,
                             execution_released=q.get("released"), quarters_used=q.get("quarters"),
                             news_event=event.get("event"), news_summary=event.get("summary")))
    rows.sort(key=lambda r:(r["date"], r["symbol"]))
    write(output/"five_factors.csv", rows)
    return rows


if __name__ == "__main__":
    print(f"Rebuilt {len(build()):,} stock-days.")

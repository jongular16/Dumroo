"""Reproduce the frozen AMZN decisions from published daily factor observations."""
import csv
import json
from math import isclose

from backtest import stats
from demo import simulate
from factors import CFG, FACTORS, OUT
from freeze import verify

RESULT = OUT / "AMZN" / "final_2026"


def observations(record):
    # Results from the recorded trade are deliberately excluded from the inputs.
    row = {key: record[key] or None for key in
           ("date", "symbol", "news_event", "news_summary", "acsi_released", "execution_released")}
    for key in ("open", "close", "adjusted_close", "quarters_used", *FACTORS):
        row[key] = float(record[key]) if record[key] else None
    return row


def replay():
    verify()
    expected = json.loads((RESULT / "summary.json").read_text(encoding="utf-8"))
    with (RESULT / "ledger.csv").open(encoding="utf-8", newline="") as stream:
        reference = list(csv.DictReader(stream))
    rows = [observations(record) for record in reference]
    dates = [row["date"] for row in rows]
    if (len(rows) != 247 or dates != sorted(set(dates)) or
            dates[0] != "2026-01-02" or dates[-1] != "2026-12-24" or
            any(row["symbol"] != "AMZN" for row in rows)):
        raise ValueError("Expected the published 247 AMZN sessions")
    cfg = CFG["example"]
    ledger = simulate(rows, cfg)
    for actual, saved in zip(ledger, reference, strict=True):
        for key in actual.keys() - rows[0].keys():
            if str(actual[key]) != saved[key]:
                raise ValueError(f"Replay differs on {actual['date']} in {key}")
    summary = stats(ledger, cfg)
    for key, value in summary.items():
        saved = expected["strategy"][key]
        if isinstance(value, float):
            if isclose(value, saved, abs_tol=0.0001):
                continue
        if value != saved:
            raise ValueError(f"Summary differs in {key}")
    return ledger, summary


if __name__ == "__main__":
    book, results = replay()
    print(f"AMZN | {len(book)} sessions matched | {results['start']} to {results['end']}")
    for day in book:
        if day["fill_at_open"]:
            print(f"{day['date']}  {day['fill_at_open']:4}  {day['units']:2} shares"
                  f" at ${day['open']:.2f}  |  signal {day['fill_from']}")
    print(f"Ending equity ${results['ending_equity']:,.2f}  |  return {results['return_pct']:+.2f}%"
          f"  |  maximum drawdown {results['max_drawdown_pct']:.2f}%"
          f"  |  fees ${results['fees_paid']:.2f}")

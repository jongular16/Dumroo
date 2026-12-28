"""Review completed development weeks and apply bounded changes to later closes."""
import argparse
from datetime import date, datetime, timezone
import hashlib
import json
import os

from backtest import stats, trade_rows, TRADE_FIELDS
from demo import simulate
from development import settings
from factors import OUT, ROOT, build, write
from openai_client import OpenAI, ReviewError

TARGET = OUT / "current" / "weekly"
PROMPT = (ROOT / "prompts/weekly_adjustment.md").read_text(encoding="utf-8")
MODEL = os.environ.get("OPENAI_MODEL", "gpt-4.1-mini")
# Step, minimum and maximum. Portfolio controls are outside the model's authority.
BOUNDS = {"dip_z": (0.25, -2.0, -0.75), "news_floor": (0.05, 0.40, 0.65)}


def choices(policy, days):
    options = {"keep": {}}
    for key, (step, low, high) in BOUNDS.items():
        if key == "news_floor" and not any(day["news_impact"] is not None for day in days):
            continue
        for direction, sign in (("up", 1), ("down", -1)):
            value = round(policy[key] + sign * step, 2)
            if low <= value <= high:
                options[f"{key}_{direction}"] = {key: value}
    return options


def request_for(days, policy, prior_equity):
    first, last = days[0], days[-1]
    allowed = choices(policy, days)
    packet = {
        "through": last["date"], "policy": policy, "allowed_adjustments": allowed,
        "stock_move_pct": round(100 * (last["close"] / first["open"] - 1), 4),
        "portfolio_return_pct": round(100 * (last["equity"] / prior_equity - 1), 4),
        "daily": days,
    }
    fields = {
        "evidence_date": {"type": "string", "enum": [day["date"] for day in days]},
        "observation": {"type": "string"},
        "adjustment": {"type": "string", "enum": list(allowed)},
        "reason": {"type": "string"},
    }
    schema = {"type": "object", "properties": fields, "required": list(fields),
              "additionalProperties": False}
    return {"model": MODEL, "store": False, "instructions": PROMPT,
            "input": json.dumps(packet, sort_keys=True, allow_nan=False),
            "max_output_tokens": 450, "tools": [],
            "text": {"format": {"type": "json_schema", "name": "weekly_adjustment",
                                "strict": True, "schema": schema}}}


def validate(answer, request):
    fields = request["text"]["format"]["schema"]["properties"]
    if not isinstance(answer, dict) or answer.keys() != fields.keys():
        raise ReviewError("Unexpected review fields.")
    for key, field in fields.items():
        value = answer[key]
        if not isinstance(value, str) or not value.strip() or len(value) > 1600:
            raise ReviewError(f"Invalid review field {key}.")
        if "enum" in field and value not in field["enum"]:
            raise ReviewError(f"Disallowed {key}.")


def simulate_schedule(rows, base, schedule):
    # The original engine reads cfg while consuming each row. Only close gates
    # vary, so yesterday's pending fill and all position state carry forward.
    cfg = base.copy()

    def sessions():
        for row in rows:
            cfg.update(schedule.get(row["date"], {}))
            yield {**row, "dip_z": cfg["dip_z"], "news_floor": cfg["news_floor"]}

    return simulate(sessions(), cfg)


def review_weeks(rows, base, client, target, max_calls=None):
    dates = [date.fromisoformat(row["date"]) for row in rows]
    if not dates or dates != sorted(set(dates)) or any(
            not 2023 <= d.year <= 2025 or row["symbol"] != "AMZN"
            for d, row in zip(dates, rows)):
        raise ValueError("Expected chronological AMZN development sessions only.")
    cache = target / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    policy, schedule, audit = base.copy(), {}, []
    start = calls = 0
    through = len(rows)
    # A transition identifies a closed ISO week, including holiday Fridays.
    # Match the original demo's exclusion of a partial first week.
    for end in range(1, len(rows)):
        if dates[end].isocalendar()[:2] == dates[start].isocalendar()[:2]:
            continue
        if start == 0 and dates[0].weekday() != 0:
            start = end
            continue
        book = simulate_schedule(rows[:end], base, schedule)
        days = book[start:end]
        previous = book[start - 1]["equity"] if start else base["initial_cash"]
        request = request_for(days, policy, previous)
        digest = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
        path = cache / (digest + ".json")
        if path.exists():
            saved = json.loads(path.read_text(encoding="utf-8"))
            validate(saved["response"], request)
        else:
            if max_calls is not None and calls >= max_calls:
                through = end
                break
            response = client(request)
            calls += 1
            validate(response, request)
            saved = {"response": response, "scored_at": datetime.now(timezone.utc).isoformat()}
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(saved), encoding="utf-8")
            tmp.replace(path)
        answer = saved["response"]
        update = choices(policy, days)[answer["adjustment"]]
        effective = rows[end]["date"]
        schedule[effective] = update
        after = {**policy, **update}
        year, week, _ = dates[start].isocalendar()
        audit.append({"week": f"{year}-W{week:02}", "through": days[-1]["date"],
                      "effective_close": effective, "model": MODEL, "request_sha256": digest,
                      "prompt_sha256": hashlib.sha256(PROMPT.encode()).hexdigest(),
                      "before": {k: policy[k] for k in BOUNDS},
                      "after": {k: after[k] for k in BOUNDS}, **saved})
        print(f"{audit[-1]['week']}  {answer['adjustment']}  effective {effective}", flush=True)
        policy, start = after, end
    if not audit:
        raise ReviewError("No completed reviews available. Run with --max-calls 1 to begin.")
    ledger = simulate_schedule(rows[:through], base, schedule)
    fixed = simulate(rows[:through], base)
    summary = {"model": MODEL, "weeks_reviewed": len(audit),
               "changes": sum(bool(u) for u in schedule.values()),
               "partial": through < len(rows), "adaptive": stats(ledger, base),
               "fixed": stats(fixed, base)}
    write(target / "ledger.csv", ledger)
    write(target / "trades.csv", trade_rows(ledger), fields=TRADE_FIELDS)
    (target / "reviews.jsonl").write_text("".join(json.dumps(item) + "\n" for item in audit),
                                          encoding="utf-8")
    (target / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-calls", type=int, help="Limit new API requests. Use 0 for cache only.")
    args = parser.parse_args()
    if args.max_calls is not None and args.max_calls < 0:
        parser.error("--max-calls must be nonnegative")
    rows = [row for row in build(out_dir=TARGET / "inputs") if row["symbol"] == "AMZN"]
    if any(abs(r["adjusted_close"] - r["close"]) > .001 for r in rows):
        raise ValueError("AMZN corporate actions require explicit accounting.")
    try:
        report = review_weeks(rows, settings(), OpenAI(), TARGET, args.max_calls)
    except ReviewError as exc:
        parser.exit(1, f"Review stopped. {exc} Previous validated responses are cached.\n")
    print(f"{report['weeks_reviewed']} reviews | {report['changes']} adjustments | "
          f"through {report['adaptive']['end']} | partial={report['partial']}")
    print(f"Adaptive {report['adaptive']['return_pct']:+.2f}% | "
          f"fixed {report['fixed']['return_pct']:+.2f}% | {TARGET}")
    from replay_page import generate
    generate()


if __name__ == "__main__":
    main()

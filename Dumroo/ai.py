"""Offline, versioned validation for publication-time scores and weekly audits."""
import argparse
import hashlib
import json
import math
from datetime import date
from pathlib import Path

from factors import OUT, ROOT, load


def prompt_version(name):
    content = (ROOT / "prompts" / name).read_bytes()
    return "sha256:" + hashlib.sha256(content).hexdigest()


def read_jsonl(path):
    with Path(path).open(encoding="utf-8") as f:
        for number, line in enumerate(f, 1):
            if line.strip():
                try:
                    yield json.loads(line)
                except json.JSONDecodeError as e:
                    raise ValueError(f"{path}:{number}: invalid JSON") from e


def response_object(item):
    response = item.get("response")
    if isinstance(response, str):
        response = json.loads(response)
    if not isinstance(response, dict):
        raise ValueError("response must be a JSON object")
    return response


def metadata(item, version):
    if item.get("prompt_version") != version:
        raise ValueError("Prompt version mismatch")
    for field in ("model", "source", "scored_at"):
        if not isinstance(item.get(field), str) or not item[field].strip():
            raise ValueError(f"Missing {field}")
    date.fromisoformat(item["scored_at"][:10])


def load_news_responses(path):
    """Return dated labels for a separate replay, plus auditable model records."""
    events = {r["date"]: r for r in load("fed", "date")}
    version = prompt_version("news_score.md")
    seen, labels, audit = set(), [], []
    for item in read_jsonl(path):
        if not isinstance(item, dict):
            raise ValueError("News envelope must be an object")
        metadata(item, version)
        event_id = item.get("id")
        if event_id not in events or event_id in seen:
            raise ValueError(f"Unknown or duplicate news id: {event_id}")
        seen.add(event_id)
        response = response_object(item)
        if set(response) != {"k", "scope", "mechanism", "duration", "limitation"}:
            raise ValueError("Unexpected news response fields")
        k = response["k"]
        if k is not None and (isinstance(k, bool) or not isinstance(k, (int, float))
                              or not math.isfinite(k) or not 0 <= k <= 1):
            raise ValueError("k must be null or a finite number in [0,1]")
        if response["scope"] not in {"company", "industry", "market", "unrelated"}:
            raise ValueError("Invalid news scope")
        if response["duration"] not in {"temporary", "persistent", "unclear"}:
            raise ValueError("Invalid news duration")
        for field in ("mechanism", "limitation"):
            if not isinstance(response[field], str):
                raise ValueError(f"Invalid {field}")
        if not response["mechanism"].strip():
            raise ValueError("News response must explain the mechanism")
        labels.append({"date": event_id, "k": k, "ai_note": response["mechanism"] +
                       (" Limitation: " + response["limitation"] if response["limitation"] else "")})
        audit.append(item)
    if seen != set(events):
        raise ValueError(f"News replay requires all {len(events)} event responses; missing {sorted(set(events)-seen)}")
    return sorted(labels, key=lambda r: r["date"]), audit


def validate_weekly_responses(path, weeks_path=None):
    weeks_path = Path(weeks_path) if weeks_path else OUT / "AMZN" / "weeks.jsonl"
    packets = {p["week"]: p for p in read_jsonl(weeks_path)}
    version = prompt_version("weekly_review.md")
    seen, audit = set(), []
    for item in read_jsonl(path):
        if not isinstance(item, dict):
            raise ValueError("Review envelope must be an object")
        metadata(item, version)
        week = item.get("id")
        if week not in packets or week in seen:
            raise ValueError(f"Unknown or duplicate week: {week}")
        seen.add(week)
        response = response_object(item)
        if response.get("week") != week or response.get("past_changes_allowed") is not False:
            raise ValueError("Review must match the week and forbid past changes")
        move = response.get("stock_move_pct")
        if isinstance(move, bool) or not isinstance(move, (int, float)) or not math.isfinite(move):
            raise ValueError("Invalid stock move")
        if abs(move - packets[week]["stock_move_pct"]) > 0.01:
            raise ValueError("Stock move does not match the packet")
        decisions = {r["date"]: r["decision"] for r in packets[week]["daily"]}
        observations = response.get("observations")
        if not isinstance(observations, list):
            raise ValueError("Observations must be a list")
        for observation in observations:
            if not isinstance(observation, dict) or observation.get("date") not in decisions:
                raise ValueError("Review refers to a date outside its week")
            if observation.get("action") != decisions[observation["date"]]:
                raise ValueError("Review action does not match the ledger")
            if not isinstance(observation.get("evidence"), str):
                raise ValueError("Review evidence must be text")
        for field in ("unexplained_moves", "risk_notes", "timing_issues"):
            if not isinstance(response.get(field), list):
                raise ValueError(f"{field} must be a list")
        if not isinstance(response.get("future_test"), str):
            raise ValueError("future_test must be text")
        audit.append(item)
    return audit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("news", "reviews"))
    parser.add_argument("responses", type=Path)
    args = parser.parse_args()
    if args.kind == "news":
        _, audit = load_news_responses(args.responses)
        destination = OUT / "AMZN" / "ai_replay" / "news_validated.jsonl"
    else:
        audit = validate_weekly_responses(args.responses)
        destination = OUT / "AMZN" / "weekly_review_log.jsonl"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text("\n".join(json.dumps(r) for r in audit) + "\n", encoding="utf-8")
    print(f"Validated {len(audit)} {args.kind} responses -> {destination}")


if __name__ == "__main__":
    main()

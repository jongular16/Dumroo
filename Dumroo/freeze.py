"""Freeze source, settings, development inputs and results before reserve use."""
import hashlib
import json
from pathlib import Path

from factors import ROOT

MANIFEST = ROOT / "submission" / "freeze.json"
SOURCES = ["AGENTS.md", "HANDOFF.md", "README.md", "settings.json",
           "factors.py", "demo.py", "backtest.py", "ai.py", "final_eval.py", "freeze.py",
           "tests/test_project.py",
           "prompts/news_score.md", "prompts/weekly_review.md",
           "outputs/AMZN/development/summary.json",
           "outputs/AMZN/development/ablations.csv"]
INPUTS = [f"inputs/{name}.csv" for name in
          ("prices", "fed", "annotations", "quarterly", "satisfaction", "price_sources")]


def hashes():
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
            for name in SOURCES + INPUTS}


def freeze():
    if MANIFEST.exists():
        raise ValueError("Freeze already exists; do not overwrite after reserve evaluation")
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps({"purpose": "Frozen development strategy before 2026 reserve",
                                    "files": hashes()}, indent=2) + "\n", encoding="utf-8")
    print(f"Frozen {len(SOURCES)+len(INPUTS)} files: {MANIFEST}")


def verify():
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if hashes() != manifest["files"]:
        raise ValueError("Frozen source, settings, inputs or development results changed")
    return True


if __name__ == "__main__":
    freeze()

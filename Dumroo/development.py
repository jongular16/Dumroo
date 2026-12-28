"""Current AMZN development demo and report. The archived run uses settings.json."""
import json

import backtest
import demo
from factors import CFG, OUT, ROOT


def settings():
    override = json.loads((ROOT / "development.json").read_text(encoding="utf-8"))
    return {**CFG["example"], "dip_z": override["dip_z"]}


if __name__ == "__main__":
    # Configure only this CLI process. Keep frozen baseline files and settings intact.
    policy = settings()
    destination = OUT / "current"
    for module in (demo, backtest):
        module.CFG = {**CFG, "example": policy}
        module.OUT = destination
    print(f"Development only | BUY and ADD require relative Z <= {policy['dip_z']}")
    demo.run()
    results = backtest.run()
    report = destination / "AMZN" / "development" / "report.md"
    heading = f"Development only. BUY and ADD require relative Z <= {policy['dip_z']}."
    content = report.read_text(encoding="utf-8").replace("\n\n", f"\n\n{heading}\n\n", 1)
    report.write_text(content, encoding="utf-8")
    stats = results["strategy"]
    print(f"Return {stats['return_pct']:+.2f}% | maximum drawdown {stats['max_drawdown_pct']:.2f}%")

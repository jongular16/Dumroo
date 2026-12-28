"""Illustrative long-only simulation on AMZN or META. No broker, orders or API calls."""
import argparse
import json
from collections import defaultdict
from datetime import date
from pathlib import Path
from factors import CFG, FACTORS, ROOT, OUT, build, load, write


def decide(row, held, added, weak_days, cfg, without=None):
    """Example gates. Observations at today's close can only affect later fills."""
    if without not in (None, *FACTORS):
        raise ValueError("Unknown factor ablation")
    if without:
        row = dict(row)
        if without == "acsi":
            row["acsi"] = cfg["min_acsi"]
        elif without == "execution_pct":
            row["execution_pct"] = cfg["min_execution"]
            row["quarters_used"] = cfg["min_quarters"]
        elif without == "news_impact":
            row["news_event"] = None
            row["news_impact"] = None
        elif without == "relative_return_z":
            row["relative_return_z"] = cfg["dip_z"]
        elif without == "market_trend_pct":
            row["market_trend_pct"] = 0
            weak_days = 0
    acsi, execution, impact, z, trend = (row[f] for f in FACTORS)
    fallback = "HOLD" if held else "STAY_OUT"
    if weak_days >= cfg["weak_market_days"]:
        return ("SELL" if held else "STAY_OUT"), "Persistent weakness in SPY"
    if acsi is not None and acsi < cfg["min_acsi"]:
        return ("SELL" if held else "STAY_OUT"), "Satisfaction below example floor"
    sufficient = (row["quarters_used"] or 0) >= cfg["min_quarters"]
    if sufficient and execution is not None and execution < cfg["min_execution"]:
        return ("SELL" if held else "STAY_OUT"), "Execution below example floor"
    if None in (acsi, execution, z, trend) or not sufficient:
        return fallback, "Insufficient evidence for new exposure"
    if trend < 0:
        return fallback, "Pause entries while SPY is below trend"
    if row["news_event"] and impact is None:
        return fallback, "Unscored event"
    if impact is not None and impact < cfg["news_floor"]:
        return fallback, "Adverse news pauses entries"
    if z > cfg["dip_z"]:
        return fallback, "No unusual relative decline"
    if held and added:
        return fallback, "One addition already used"
    return ("ADD" if held else "BUY"), "Quality and market checks passed on a relative decline"


def simulate(rows, cfg, without=None):
    """Close signals fill at the next open; open gaps can exceed risk limits."""
    if not 0 < cfg["first_entry_fraction"] <= cfg["max_entry_exposure"] <= 1:
        raise ValueError("Check sizing assumptions")
    if not 0 < cfg["add_fraction"] <= 1 or not 0 <= cfg["per_side_cost_bps"] < 10000:
        raise ValueError("Check addition and cost assumptions")
    if not all(cfg[k] > 0 for k in ("initial_cash", "monthly_profit_target_pct",
                                      "monthly_loss_limit_pct", "per_trade_stop_pct",
                                      "max_portfolio_drawdown_pct", "risk_budget_fraction")):
        raise ValueError("Risk limits must be positive")
    if cfg["per_trade_stop_pct"] >= 100 or cfg["risk_budget_fraction"] > 1:
        raise ValueError("Check risk budget")
    cash = peak = cfg["initial_cash"]
    fee = cfg["per_side_cost_bps"]/10000
    shares = weak = 0
    basis = trade_number = 0
    added = False
    pending = None
    portfolio_halt = month_halt = False
    month = None
    month_start = prev_equity = cfg["initial_cash"]
    ledger = []
    for r in rows:
        if r["date"][:7] != month:
            month = r["date"][:7]
            month_start = prev_equity
            month_halt = False
        fill, units, cost, signal, realized, gap_beyond_stop = "", 0, 0, "", 0, 0
        op = r["open"]
        if pending:
            action, signal, pending_reason, stop_price = pending
            if action == "SELL":
                units = shares
                cost = op*units*fee
                cash += op*units - cost
                realized = op*units - cost - basis
                if stop_price is not None and op < stop_price:
                    gap_beyond_stop = 100*(op/stop_price-1)
                shares, basis, added, fill = 0, 0, False, action
            else:
                fraction = cfg["add_fraction"] if action == "ADD" else cfg["first_entry_fraction"]
                equity = cash + shares*op
                room = max(0, equity*cfg["max_entry_exposure"] - shares*op)
                risk_room = max(0, equity*cfg["risk_budget_fraction"]/
                                (cfg["per_trade_stop_pct"]/100) - shares*op)
                units = int(min(cash, equity*fraction, room, risk_room)/(op*(1+fee)))
                if units:
                    cost = units*op*fee
                    cash -= units*op + cost
                    shares += units
                    basis += units*op + cost
                    if action == "BUY":
                        trade_number += 1
                    added = action == "ADD"
                    fill = action
                else:
                    fill = "SKIP_SIZE"
        equity = cash + shares*r["close"]
        peak = max(peak, equity)
        drawdown = 100*(equity/peak-1)
        month_return = 100*(equity/month_start-1)
        if drawdown <= -cfg["max_portfolio_drawdown_pct"]:
            portfolio_halt = True
        if month_return <= -cfg["monthly_loss_limit_pct"]:
            month_halt = True
        weak = weak+1 if r["market_trend_pct"] < 0 else 0
        factor_weak = 0 if without == "market_trend_pct" else weak
        action, reason = decide(r, shares>0, added, factor_weak, cfg, without)
        stop_price = None
        if portfolio_halt:
            action, reason = ("SELL" if shares else "STAY_OUT"), "Portfolio drawdown limit reached"
        elif month_halt:
            action, reason = ("SELL" if shares else "STAY_OUT"), "Monthly loss limit reached"
        elif shares and r["close"] <= (basis/shares)*(1-cfg["per_trade_stop_pct"]/100):
            action, reason = "SELL", "Holding loss limit reached"
            stop_price = (basis/shares)*(1-cfg["per_trade_stop_pct"]/100)
        elif month_return >= cfg["monthly_profit_target_pct"] and action in ("BUY", "ADD"):
            action, reason = ("HOLD" if shares else "STAY_OUT"), "Monthly profit target reached; pause additions"
        pending = (action, r["date"], reason, stop_price) if action in ("BUY","ADD","SELL") else None
        ledger.append(dict(**r, decision=action, reason=reason, weak_days=weak,
                           fill_from=signal, fill_at_open=fill, units=units, fee=round(cost,4),
                           shares=shares, added=added, cash=round(cash,4), equity=round(equity,4),
                           drawdown_pct=round(drawdown,4), month_return_pct=round(month_return,4),
                           target_reached=month_return>=cfg["monthly_profit_target_pct"],
                           month_halt=month_halt, portfolio_halt=portfolio_halt,
                           cost_basis=round(basis,4), trade_id=trade_number if shares or fill=="SELL" else "",
                           realized_pnl=round(realized,4), gap_beyond_stop_pct=round(gap_beyond_stop,4)))
        prev_equity = equity
    return ledger


def packets(ledger, cfg, target):
    from ai import prompt_version
    review_version = prompt_version("weekly_review.md")
    weeks = defaultdict(list)
    for row in ledger:
        week = date.fromisoformat(row["date"]).isocalendar()
        weeks[(week.year, week.week)].append(row)
    packets = []
    for (year, number), records in weeks.items():
        first, last = records[0], records[-1]
        # Omit partial boundary weeks. Holidays inside a week are fine.
        if first is ledger[0] and date.fromisoformat(first["date"]).weekday()!=0:
            continue
        if last is ledger[-1] and date.fromisoformat(last["date"]).weekday()!=4:
            continue
        change = 100*(last["close"]/first["open"] - 1)
        packets.append(dict(week=f"{year}-W{number:02}", through=last["date"],
                            prompt_version=review_version,
                            stock_move_pct=round(change,4),
                            priority=change>=cfg["review_up_pct"] or change<=cfg["review_down_pct"],
                            daily=records))
    with (target/"weeks.jsonl").open("w",encoding="utf-8") as f:
        for packet in packets:
            f.write(json.dumps(packet)+"\n")
    priority = next((w for w in packets if w["priority"]), packets[0])
    reviews = (ROOT/"prompts"/"weekly_review.md").read_text(encoding="utf-8")
    (target/"sample_weekly_review.md").write_text(reviews+"\n\n"+json.dumps(priority,indent=2),encoding="utf-8")
    scorer = (ROOT/"prompts"/"news_score.md").read_text(encoding="utf-8")
    version = prompt_version("news_score.md")
    with (target/"news_requests.jsonl").open("w",encoding="utf-8") as f:
        for event in load("fed","date"):
            # Deliberately no dates, prices, historical reactions or outcome labels in the model input.
            payload = {"market":event["scope"],"release_text":event["summary"]}
            f.write(json.dumps(dict(id=event["date"],prompt_version=version,
                                    instructions=scorer,input=payload))+"\n")


def run(symbol="AMZN", news_responses=None):
    if symbol != "AMZN":
        raise ValueError("This demo supports AMZN only.")
    target = OUT / symbol / ("ai_replay" if news_responses else "")
    if news_responses:
        from ai import load_news_responses
        labels, audit = load_news_responses(news_responses)
        target.mkdir(parents=True, exist_ok=True)
        (target/"news_validated.jsonl").write_text("\n".join(json.dumps(r) for r in audit)+"\n", encoding="utf-8")
        rows = [r for r in build(news_labels=labels, out_dir=target) if r["symbol"]==symbol]
    else:
        rows = [r for r in build() if r["symbol"]==symbol]
    if any(abs(r["adjusted_close"]-r["close"])>0.001 for r in rows):
        raise ValueError("This price-only demo requires dividend and corporate action handling first.")
    ledger = simulate(rows, CFG["example"])
    target.mkdir(parents=True, exist_ok=True)
    write(target/"ledger.csv",ledger)
    packets(ledger, CFG["example"],target)
    print(f"{symbol} | {len(ledger)} development sessions | example assumptions only")
    print({s:sum(r["fill_at_open"]==s for r in ledger) for s in ("BUY","ADD","SELL")})
    print(f"Review {target/'ledger.csv'} and {target/'sample_weekly_review.md'}")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbol",choices=["AMZN"],default="AMZN")
    parser.add_argument("--news-responses",type=Path,help="Validated offline JSONL replay; never edits source labels")
    args=parser.parse_args()
    run(args.symbol,args.news_responses)

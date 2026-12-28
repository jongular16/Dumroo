import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
from zipfile import ZipFile
import json

import factors as f
from demo import decide, simulate, packets
from backtest import buy_hold, maximum_drawdown, stats
from ai import load_news_responses, prompt_version, validate_weekly_responses
import final_eval


class TestDumroo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.folder = Path(cls.tmp.name)
        with patch.object(f, "OUT", cls.folder):
            cls.rows = f.build()
        cls.amzn = [r for r in cls.rows if r["symbol"]=="AMZN"]
        cls.cfg = f.CFG["example"]

    def test_panel(self):
        self.assertEqual(len(self.rows), 9024)
        self.assertEqual(len({(r["symbol"],r["date"]) for r in self.rows}),9024)
        self.assertTrue(all(r["date"] < "2026" for r in self.rows))
        self.assertEqual(len(f.FACTORS),5)
        self.assertFalse({"margin_of_safety_pct","fair_value_usd","filing_date"} & set(self.rows[0]))
        self.assertEqual(sum(r["news_impact"] is not None for r in self.amzn),24)
        self.assertEqual(sum(r["relative_return_z"]<=-2 for r in self.amzn),14)

    def test_publication_lags(self):
        for r in self.rows:
            for k in ("acsi_released","execution_released"):
                self.assertTrue(r[k] is None or r[k]<r["date"])
        idx={r["date"]:r for r in self.amzn}
        self.assertEqual(idx["2023-02-21"]["acsi"],78)
        self.assertEqual(idx["2023-02-22"]["acsi"],84)

    def test_execution_requires_both_conditions(self):
        example = f.execution(f.load("quarterly","released"))
        lower = next(r for r in example if r["symbol"]=="META" and r["released"]=="2023-04-26")
        self.assertGreater(lower["actual_usd_m"],lower["target_usd_m"])
        self.assertEqual(lower["success"],0)

    def test_history_has_to_be_over(self):
        dates=[f"2025-01-{i:02d}" for i in range(1,10)]
        events=[{"date":dates[i],"action":"raise"} for i in [0,5,6]]
        labels=[{"date":e["date"],"k":0.2,"ai_note":"test"} for e in events]
        bars=[{"open":100,"adjusted_close":110,"close":110} for _ in dates]
        out=f.news(events,labels,bars,dates)
        self.assertIsNone(out[1]["h"])
        self.assertEqual(out[2]["prior_matches"],1)
        self.assertAlmostEqual(out[2]["news_impact"],0.6)

    def test_signal_rules(self):
        row=dict(acsi=84,execution_pct=100,quarters_used=4,news_event="FOMC",news_impact=.75,
                 relative_return_z=-3,market_trend_pct=2)
        self.assertEqual(decide(row,True,False,0,self.cfg)[0],"ADD")
        self.assertEqual(decide(row,True,True,0,self.cfg)[0],"HOLD")
        for field,value in [('acsi',None),('execution_pct',None),('news_impact',0),('news_impact',None)]:
            self.assertEqual(decide({**row,field:value},True,False,0,self.cfg)[0],"HOLD")
        self.assertEqual(decide({**row,'market_trend_pct':-4},True,False,5,self.cfg)[0],"SELL")
        self.assertEqual(decide({**row,'execution_pct':25},True,False,0,self.cfg)[0],"SELL")

    def test_next_open(self):
        book=simulate(self.amzn,self.cfg)
        self.assertTrue(any(r["fill_at_open"]=="ADD" for r in book))
        adds=0
        for i,r in enumerate(book):
            self.assertGreaterEqual(min(r["cash"],r["shares"]),0)
            if r["fill_at_open"]:
                self.assertGreater(i,0)
                self.assertEqual(r["fill_from"],book[i-1]["date"])
                if r["units"]:
                    self.assertEqual(r["fill_at_open"],book[i-1]["decision"])
                    self.assertGreater(r["fee"],0)
            if r["fill_at_open"]=="BUY": adds=0
            if r["fill_at_open"]=="ADD": adds+=1
            self.assertLessEqual(adds,1)

    def test_no_backdating(self):
        orig=f.load
        def truncate(name,key):
            return [r for r in orig(name,key) if r[key]<="2024-09-18"]
        with patch.object(f,"load",truncate),patch.object(f,"OUT",self.folder):
            shorter=f.build()
        self.assertEqual(shorter,self.rows[:len(shorter)])
        sub=[r for r in shorter if r["symbol"]=="AMZN"]
        self.assertEqual(simulate(sub,self.cfg),simulate(self.amzn,self.cfg)[:len(sub)])

    def test_separate_prompts(self):
        packets(simulate(self.amzn,self.cfg),self.cfg,self.folder)
        jobs=(self.folder/"news_requests.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(jobs),24)
        for job in jobs:
            self.assertEqual(set(json.loads(job)["input"]),{"market","release_text"})

    def test_stop_gap_and_cash_accounting(self):
        cfg = {**self.cfg, "monthly_loss_limit_pct": 50, "max_portfolio_drawdown_pct": 50}
        def row(day, op, close, z):
            return dict(date=day, open=op, close=close, acsi=85,
                        execution_pct=100, quarters_used=4, news_event=None,
                        news_impact=None, relative_return_z=z, market_trend_pct=2)
        sample = [row("2025-01-02", 100, 100, -3),
                  row("2025-01-03", 100, 90, 0),
                  row("2025-01-06", 80, 80, 0)]
        book = simulate(sample, cfg)
        self.assertEqual([r["fill_at_open"] for r in book], ["", "BUY", "SELL"])
        self.assertEqual(book[1]["decision"], "SELL")
        self.assertLess(book[2]["gap_beyond_stop_pct"], 0)
        self.assertAlmostEqual(book[2]["equity"], book[2]["cash"], places=3)
        self.assertLess(book[2]["realized_pnl"], 0)
        self.assertGreaterEqual(book[2]["cash"], 0)

    def test_portfolio_halt_prevents_reentry(self):
        cfg = {**self.cfg, "max_portfolio_drawdown_pct": 1,
               "monthly_loss_limit_pct": 50}
        def row(day, close, z):
            return dict(date=day, open=100, close=close, acsi=85,
                        execution_pct=100, quarters_used=4, news_event=None,
                        news_impact=None, relative_return_z=z, market_trend_pct=2)
        book = simulate([row("2025-01-02",100,-3),row("2025-01-03",90,-3),
                         row("2025-01-06",100,-3),row("2025-01-07",100,-3)],cfg)
        self.assertEqual(book[1]["decision"],"SELL")
        self.assertTrue(book[-1]["portfolio_halt"])
        self.assertEqual(book[-1]["decision"],"STAY_OUT")

    def test_benchmark_and_trade_grouping(self):
        book = simulate(self.amzn, self.cfg)
        summary = stats(book, self.cfg)
        self.assertEqual(summary["additions"], 3)
        self.assertEqual(summary["closed_holdings"], 2)
        self.assertAlmostEqual(summary["fees_paid"], sum(r["fee"] for r in book), places=2)
        curve, fee = buy_hold(self.amzn, self.cfg["initial_cash"], self.cfg["per_side_cost_bps"])
        self.assertGreater(fee, 0)
        self.assertLess(maximum_drawdown(curve,self.cfg["initial_cash"]), 0)

    def test_ai_response_is_versioned_and_bounded(self):
        version = prompt_version("news_score.md")
        records = []
        for event in f.load("fed", "date"):
            records.append(dict(id=event["date"], prompt_version=version,
                                model="offline-test", source="test", scored_at="2025-01-01",
                                response={"k":0.5,"scope":"market","mechanism":"test release",
                                          "duration":"unclear","limitation":"short summary"}))
        path = self.folder / "responses.jsonl"
        path.write_text("\n".join(json.dumps(r) for r in records), encoding="utf-8")
        labels, audit = load_news_responses(path)
        self.assertEqual(len(labels),24)
        self.assertEqual(len(audit),24)
        records[0]["response"]["k"] = float("nan")
        path.write_text("\n".join(json.dumps(r) for r in records), encoding="utf-8")
        with self.assertRaises(ValueError):
            load_news_responses(path)

    def test_weekly_review_cannot_change_history(self):
        packets(simulate(self.amzn,self.cfg),self.cfg,self.folder)
        first=json.loads((self.folder/"weeks.jsonl").read_text(encoding="utf-8").splitlines()[0])
        review=dict(id=first["week"], prompt_version=prompt_version("weekly_review.md"),
                    model="offline-test", source="test", scored_at="2025-01-01",
                    response={"week":first["week"],"stock_move_pct":first["stock_move_pct"],
                              "observations":[],"unexplained_moves":[],"risk_notes":[],
                              "timing_issues":[],"future_test":"test", "past_changes_allowed":False})
        path=self.folder/"reviews.jsonl"
        path.write_text(json.dumps(review),encoding="utf-8")
        self.assertEqual(len(validate_weekly_responses(path,self.folder/"weeks.jsonl")),1)
        review["response"]["past_changes_allowed"]=True
        path.write_text(json.dumps(review),encoding="utf-8")
        with self.assertRaises(ValueError):
            validate_weekly_responses(path,self.folder/"weeks.jsonl")

    def test_final_merge_uses_isolated_workspace(self):
        reserve=self.folder/"synthetic_reserve.zip"
        with ZipFile(reserve,"w") as z:
            z.writestr("inputs/prices.csv", "date,symbol,open,close,adjusted_close\n"
                       "2026-01-02,AMZN,100,101,101\n2026-01-02,SPY,500,501,501\n")
        with patch.object(final_eval,"ARCHIVE",reserve), TemporaryDirectory() as folder:
            final_eval.merged_inputs(Path(folder))
            with (Path(folder)/"prices.csv").open(encoding="utf-8") as stream:
                merged=list(__import__("csv").DictReader(stream))
            self.assertEqual(sum(r["date"]=="2026-01-02" for r in merged),2)
        with patch.object(final_eval,"ARCHIVE",reserve), patch.object(final_eval,"verify",return_value=True), TemporaryDirectory() as folder:
            with patch.object(final_eval,"TARGET",Path(folder)/"final_2026"):
                result=final_eval.run()
                self.assertEqual(result["period"]["sessions"],1)
                self.assertTrue((Path(folder)/"final_2026"/"report.md").exists())
        self.assertTrue(all(r["date"]<"2026" for r in f.load("prices","date")))


if __name__=="__main__":
    unittest.main()

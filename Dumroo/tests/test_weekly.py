import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from development import settings
from openai_client import OpenAI, ReviewError
from weekly import choices, review_weeks


def day(d, z):
    return dict(date=d, symbol="AMZN", open=100, close=100, acsi=85,
                execution_pct=100, quarters_used=4, news_event=None,
                news_impact=None, relative_return_z=z, market_trend_pct=2)


class WeeklyReview(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.target = Path(folder.name)
        self.rows = [day("2025-01-06", 0), day("2025-01-10", -1.1),
                     day("2025-01-13", -1.1), day("2025-01-17", -1.4)]
        self.answer = dict(evidence_date="2025-01-10", observation="A purchase is pending.",
                           adjustment="dip_z_down", reason="Test a deeper second dip.")

    def test_next_close_preserves_open_and_offline_replay(self):
        client = Mock(return_value=self.answer)
        report = review_weeks(self.rows, settings(), client, self.target)
        packet = json.loads(client.call_args.args[0]["input"])
        self.assertEqual([d["date"] for d in packet["daily"]], ["2025-01-06", "2025-01-10"])
        self.assertEqual(packet["daily"][-1]["decision"], "BUY")
        self.assertEqual(report["adaptive"]["entries"], 1)
        self.assertEqual(report["adaptive"]["additions"], 0)
        self.assertEqual(report["fixed"]["additions"], 1)
        self.assertEqual(report, review_weeks(self.rows, settings(), client, self.target, 0))
        client.assert_called_once()

    def test_bounds_dates_and_risk_protection(self):
        for bad in ({"adjustment": "news_floor_down"}, {"adjustment": "remove_stop"},
                    {"risk_budget_fraction": 1}, {"evidence_date": "2025-01-13"}):
            with self.subTest(bad=bad), self.assertRaises(ReviewError):
                review_weeks(self.rows, settings(), lambda _: {**self.answer, **bad}, self.target)
        self.assertFalse(list(self.target.glob("cache/*.json")))
        available = choices({**settings(), "dip_z": -2}, [{**self.rows[0], "news_impact": 0.0}])
        self.assertNotIn("dip_z_down", available)
        self.assertIn("news_floor_up", available)
        with self.assertRaises(ValueError):
            review_weeks([day("2026-01-05", 0)], settings(), Mock(), self.target)

    @patch("openai_client.read_key", return_value="test-only")
    @patch("openai_client.HTTPSConnection")
    def test_transport_and_redacted_errors(self, connection, key):
        response = connection.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = json.dumps({"status": "completed", "output": [
            {"type": "message", "content": [{"type": "output_text", "text": json.dumps(self.answer)}]}]})
        client = OpenAI()
        self.assertEqual(client({"store": False}), self.answer)
        self.assertEqual(connection.call_args.args[0], "api.openai.com")
        self.assertEqual(connection.return_value.request.call_args.args[:2], ("POST", "/v1/responses"))
        response.status = 401
        with self.assertRaisesRegex(ReviewError, "401") as error:
            client({})
        self.assertNotIn("test-only", str(error.exception))

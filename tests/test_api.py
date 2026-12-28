"""Unit + end-to-end tests. Run: python -m unittest discover -s tests -v"""
import http.client
import json
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import analytics  # noqa: E402
import server  # noqa: E402
from generate_data import generate  # noqa: E402

ROWS = [
    # customer, date, category, channel, cents, status
    (1, "2026-01-01", "groceries", "card", 10_000, "completed"),
    (1, "2026-01-02", "groceries", "card", 5_000, "completed"),
    (2, "2026-01-02", "travel", "online", 30_000, "completed"),
    (2, "2026-01-03", "travel", "online", 30_000, "failed"),
    (3, "2026-01-03", "groceries", "mobile", 2_500, "pending"),
]


def seeded_conn():
    conn = analytics.init_db(":memory:")
    analytics.insert_transactions(conn, [
        {"customer_id": c, "occurred_at": d, "category": cat,
         "channel": ch, "amount_cents": cents, "status": st}
        for c, d, cat, ch, cents, st in ROWS
    ])
    return conn


class AnalyticsTest(unittest.TestCase):
    def setUp(self):
        self.conn = seeded_conn()

    def test_summary_counts_completed_revenue_only(self):
        s = analytics.summary(self.conn)
        self.assertEqual(s["total_transactions"], 5)
        self.assertEqual(s["completed"], 3)
        self.assertEqual(s["revenue_eur"], 450.00)          # 100 + 50 + 300
        self.assertEqual(s["avg_ticket_eur"], 150.00)
        self.assertEqual(s["unique_customers"], 3)
        self.assertEqual(s["failure_rate_pct"], 20.0)

    def test_category_shares_sum_to_100(self):
        cats = analytics.category_breakdown(self.conn)
        self.assertEqual(cats[0]["category"], "travel")     # 300 > 150
        self.assertAlmostEqual(sum(c["revenue_share_pct"] for c in cats), 100.0, places=1)

    def test_channel_failure_rate(self):
        channels = {c["channel"]: c for c in analytics.channel_breakdown(self.conn)}
        self.assertEqual(channels["online"]["failure_rate_pct"], 50.0)
        self.assertEqual(channels["card"]["failure_rate_pct"], 0.0)

    def test_top_customers_ordered_by_spend(self):
        top = analytics.top_customers(self.conn, 2)
        self.assertEqual([c["customer_id"] for c in top], [2, 1])
        self.assertEqual(top[0]["total_spent_eur"], 300.00)

    def test_daily_volume_chronological(self):
        days = analytics.daily_volume(self.conn, 30)
        self.assertEqual([d["date"] for d in days], ["2026-01-01", "2026-01-02"])
        self.assertEqual(days[1]["revenue_eur"], 350.00)

    def test_pagination_and_filters(self):
        page = analytics.list_transactions(self.conn, category="groceries",
                                           page=1, page_size=2)
        self.assertEqual(page["total"], 3)
        self.assertEqual(page["pages"], 2)
        self.assertEqual(len(page["items"]), 2)
        big = analytics.list_transactions(self.conn, min_amount_eur=100)
        self.assertEqual(big["total"], 3)                   # 100, 300, 300


    def test_list_transactions_rejects_bad_pagination_and_amount(self):
        for kwargs in ({"page": 0}, {"page_size": 0},
                       {"min_amount_eur": float("nan")},
                       {"min_amount_eur": float("inf")},
                       {"min_amount_eur": -1}):
            with self.assertRaises(ValueError, msg=str(kwargs)):
                analytics.list_transactions(self.conn, **kwargs)


class GeneratorTest(unittest.TestCase):
    def test_deterministic_and_plausible(self):
        a, b = generate(2_000), generate(2_000)
        self.assertEqual(a, b)
        statuses = {r["status"] for r in a}
        self.assertEqual(statuses, {"completed", "pending", "failed"})
        self.assertTrue(all(r["amount_cents"] >= 50 for r in a))


class ApiTest(unittest.TestCase):
    """End-to-end over a real socket on an ephemeral port."""

    @classmethod
    def setUpClass(cls):
        import tempfile
        cls.db = Path(tempfile.mkdtemp()) / "test.db"
        conn = analytics.init_db(cls.db)
        analytics.insert_transactions(conn, generate(3_000))
        conn.close()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(cls.db))
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def get(self, path):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request("GET", path)
        resp = c.getresponse()
        return resp.status, json.loads(resp.read())

    def test_health_and_summary(self):
        self.assertEqual(self.get("/health"), (200, {"status": "ok"}))
        code, body = self.get("/api/summary")
        self.assertEqual(code, 200)
        self.assertEqual(body["total_transactions"], 3_000)
        self.assertGreater(body["revenue_eur"], 0)

    def test_transactions_filter(self):
        code, body = self.get("/api/transactions?status=failed&page_size=5")
        self.assertEqual(code, 200)
        self.assertTrue(all(i["status"] == "failed" for i in body["items"]))
        self.assertLessEqual(len(body["items"]), 5)

    def test_bad_params_are_400(self):
        for path in ("/api/transactions?status=bogus",
                     "/api/transactions?page=0",
                     # float() parses nan/inf; they must be 400, not a crash
                     "/api/transactions?min_amount=nan",
                     "/api/transactions?min_amount=inf",
                     "/api/transactions?min_amount=-5",
                     "/api/daily?limit=abc",
                     "/api/top-customers?limit=999"):
            self.assertEqual(self.get(path)[0], 400, path)

    def test_unknown_route_is_404(self):
        self.assertEqual(self.get("/api/nope")[0], 404)


if __name__ == "__main__":
    unittest.main()

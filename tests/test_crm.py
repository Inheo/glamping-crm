import random
import unittest
from pathlib import Path

from crm import connect, daily_report, import_events, read_events

FIXTURE = Path(__file__).resolve().parents[1] / "data" / "events.jsonl"
EXPECTED = {"unique_leads": 3, "first_prepayments": 1, "sold_house_nights": 2}


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.conn = connect(":memory:")
        self.events = read_events(FIXTURE)

    def tearDown(self):
        self.conn.close()

    def report(self, day="2026-12-20"):
        return daily_report(self.conn, day)

    def test_duplicates_and_reimport(self):
        import_events(self.conn, self.events)
        self.assertEqual(self.report(), EXPECTED)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM payments").fetchone()[0], 2)
        import_events(self.conn, self.events)
        self.assertEqual(self.report(), EXPECTED)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM payments").fetchone()[0], 2)

    def test_same_vk_id_different_accounts(self):
        import_events(self.conn, self.events)
        rows = self.conn.execute(
            "SELECT account_id, lead_id FROM leads WHERE source='vk' ORDER BY account_id"
        ).fetchall()
        self.assertEqual(rows, [("1", "42"), ("2", "42")])

    def test_reversed_and_shuffled_incremental_delivery(self):
        for event in reversed(self.events):
            import_events(self.conn, [event])
        self.assertEqual(self.report(), EXPECTED)
        self.conn.close()
        self.conn = connect(":memory:")
        random.Random(42).shuffle(self.events)
        for event in self.events:
            import_events(self.conn, [event])
        self.assertEqual(self.report(), EXPECTED)

    def test_visit_arrives_late(self):
        form, visit = self.events[3:5]
        import_events(self.conn, [form])
        self.assertEqual(self.report()["unique_leads"], 1)
        self.assertEqual(self.conn.execute("SELECT visit_at FROM lead_visits").fetchone(), (None,))
        import_events(self.conn, [visit])
        self.assertIsNotNone(self.conn.execute("SELECT visit_at FROM lead_visits").fetchone()[0])
        self.assertEqual(self.report()["unique_leads"], 1)

    def test_sale_day_is_first_prepayment_day_moscow(self):
        events = [dict(e) for e in self.events]
        for e in events:
            if e.get("payment_id") == "P1":
                e["occurred_at"] = "2026-12-20T21:15:00+00:00"  # Следующий день по Москве.
            elif e.get("payment_id") == "P2":
                e["occurred_at"] = "2026-12-21T08:00:00+00:00"
        import_events(self.conn, events)
        self.assertEqual(self.report(), {"unique_leads": 3, "first_prepayments": 0, "sold_house_nights": 0})
        self.assertEqual(self.report("2026-12-21"), {"unique_leads": 0, "first_prepayments": 1, "sold_house_nights": 2})


if __name__ == "__main__":
    unittest.main()

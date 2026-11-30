import sqlite3
import tempfile
from contextlib import closing
import unittest
from pathlib import Path

import pipeline

ROW = {"ticket_id": "T1", "created_at": "2026-10-03 09:00", "resolved_at": "03/10/2026 09:30",
       "updated_at": "", "channel": " Chat ", "category": "Billing", "agent": "A. Nair", "csat": "4",
       "contacts": "1", "escalated": "no", "notes": "Call +91 98450 12345 or a.b@example.com"}


class CleanTests(unittest.TestCase):
    def test_timestamps_three_formats_and_bad_input(self):
        self.assertEqual(pipeline.parse_ts("2026-10-03T09:00:00Z"), pipeline.parse_ts("03/10/2026 09:00"))
        self.assertIsNone(pipeline.parse_ts("  "))
        with self.assertRaises(ValueError):
            pipeline.parse_ts("Oct 3rd, 9am")

    def test_clean_row_normalises_and_redacts(self):
        row, reason = pipeline.clean_ticket(ROW)
        self.assertIsNone(reason)
        self.assertEqual((row["channel"], row["handle_minutes"], row["escalated"]), ("chat", 30.0, 0))
        self.assertEqual(row["notes"], "Call [NUMBER] or [EMAIL]")

    def test_bad_rows_are_rejected_with_a_reason(self):
        self.assertEqual(pipeline.clean_ticket(dict(ROW, csat="7"))[1], "csat out of range")
        self.assertEqual(pipeline.clean_ticket(dict(ROW, resolved_at="2026-10-02 09:00"))[1], "resolved before created")


class LoadTests(unittest.TestCase):
    def test_rerun_is_idempotent_and_percentiles_are_nearest_rank(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "t.db"
            first, second = pipeline.run(db_path=db), pipeline.run(db_path=db)
            self.assertEqual(first, second)
            with closing(sqlite3.connect(db)) as con:
                self.assertEqual(con.execute("SELECT COUNT(*) FROM tickets").fetchone()[0], first["tickets_loaded"])
                con.execute("DELETE FROM tickets")
                for i, m in enumerate([1, 2, 3, 4, 10]):
                    con.execute("INSERT INTO tickets (ticket_id, created_at, updated_at, channel, contacts, "
                                "escalated, handle_minutes) VALUES (?, 'x', 'x', 'chat', 1, 0, ?)", (f"P{i}", m))
                p50, p90 = con.execute(pipeline.queries()["handle_time_minutes"]).fetchone()[1:]
            self.assertEqual((p50, p90), (3, 10))


if __name__ == "__main__":
    unittest.main()

"""The intraday node can follow the daily verdict, if you turn that on."""

import json
import os
import sqlite3
import tempfile
import unittest


class VerdictGateTests(unittest.TestCase):
    def setUp(self):
        from backend import paper_exits as px

        self.px = px
        fd, self.path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self._old = px.DB_PATH
        px.DB_PATH = self.path
        con = sqlite3.connect(self.path)
        con.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)")
        con.commit()
        con.close()

    def tearDown(self):
        self.px.DB_PATH = self._old
        os.remove(self.path)

    def put(self, key, value):
        con = sqlite3.connect(self.path)
        con.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, value))
        con.commit()
        con.close()

    def test_off_by_default(self):
        self.put("daily_verdict_latest", json.dumps({"date": "2026-12-15", "verdict": "RED"}))
        self.assertFalse(self.px.verdict_blocks_entries("2026-12-15"))

    def test_red_today_blocks_when_on_and_only_today(self):
        self.put("intraday_follow_verdict", "1")
        self.put("daily_verdict_latest", json.dumps({"date": "2026-12-15", "verdict": "RED"}))
        self.assertTrue(self.px.verdict_blocks_entries("2026-12-15"))
        self.assertFalse(self.px.verdict_blocks_entries("2026-12-16"))      # yesterday's verdict doesn't carry over
        self.put("daily_verdict_latest", json.dumps({"date": "2026-12-15", "verdict": "YELLOW"}))
        self.assertFalse(self.px.verdict_blocks_entries("2026-12-15"))


if __name__ == "__main__":
    unittest.main()

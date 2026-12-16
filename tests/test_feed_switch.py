"""Choosing the price feed (Upstox or Kite) from the Settings page. The node restart is injected, so nothing is launched."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from backend import feed_switch


class FeedSwitchTests(unittest.TestCase):
    def setUp(self):
        self.store: dict[str, str] = {}
        self.tmp = tempfile.TemporaryDirectory()
        self.status_file = Path(self.tmp.name) / "live_status.json"
        self.restarts = 0
        patches = [
            mock.patch.object(feed_switch, "get_setting", lambda k: self.store.get(k)),
            mock.patch.object(feed_switch, "set_setting", lambda k, v: self.store.__setitem__(k, v)),
            mock.patch.object(feed_switch, "STATUS_PATH", self.status_file),
            mock.patch.object(feed_switch, "_kite_status", lambda: {"configured": True, "connected_today": True}),
            mock.patch.object(feed_switch, "_upstox_status", lambda: {"configured": True, "expired": False}),
            mock.patch.object(feed_switch, "_groww_status", lambda: {"configured": True}),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def restart(self):
        self.restarts += 1
        return True

    def node(self, provider="upstox", positions=0, age=2.0):
        self.status_file.write_text(json.dumps({"ts": time.time() - age, "feed": {"provider": provider},
                                                "positions": [{"id": f"P{i}"} for i in range(positions)]}))

    def test_default_is_upstox_and_garbage_falls_back_to_it(self):
        self.assertEqual(feed_switch.current(), "upstox")
        self.store["feed_provider"] = "binance"
        self.assertEqual(feed_switch.current(), "upstox")

    def test_state_reports_choice_node_and_tokens(self):
        self.node("upstox", positions=0)
        s = feed_switch.state()
        self.assertEqual(s["provider"], "upstox")
        self.assertEqual(s["node"], {"running": True, "provider": "upstox", "open_positions": 0})
        self.assertTrue(s["kite"]["connected_today"])

    def test_stale_status_file_means_node_not_running(self):
        self.node("upstox", age=600)
        self.assertFalse(feed_switch.state()["node"]["running"])

    def test_switch_saves_and_restarts_the_node(self):
        self.node("upstox")
        out = feed_switch.switch("kite", restart=self.restart)
        self.assertEqual(self.store["feed_provider"], "kite")
        self.assertEqual(self.restarts, 1)
        self.assertTrue(out["restarted"])
        self.assertEqual(out["provider"], "kite")

    def test_choosing_the_current_feed_does_not_restart(self):
        self.store["feed_provider"] = "kite"
        self.node("kite")
        out = feed_switch.switch("kite", restart=self.restart)
        self.assertEqual(self.restarts, 0)
        self.assertFalse(out["restarted"])

    def test_open_positions_block_the_switch_until_confirmed(self):
        self.node("upstox", positions=2)
        with self.assertRaises(feed_switch.FeedError) as raised:
            feed_switch.switch("kite", restart=self.restart)
        self.assertEqual(raised.exception.code, "open_positions")
        self.assertIn("2", str(raised.exception))
        self.assertNotIn("feed_provider", self.store)           # refused: nothing saved, nothing restarted
        self.assertEqual(self.restarts, 0)
        feed_switch.switch("kite", confirm_open_positions=True, restart=self.restart)
        self.assertEqual(self.store["feed_provider"], "kite")
        self.assertEqual(self.restarts, 1)

    def test_groww_is_a_valid_feed_and_state_reports_its_login(self):
        self.node("upstox")
        self.assertTrue(feed_switch.state()["groww"]["configured"])
        out = feed_switch.switch("groww", restart=self.restart)
        self.assertEqual(self.store["feed_provider"], "groww")
        self.assertEqual(out["provider"], "groww")
        self.assertEqual(self.restarts, 1)

    def test_unknown_provider_is_rejected(self):
        with self.assertRaises(feed_switch.FeedError) as raised:
            feed_switch.switch("zerodha", restart=self.restart)
        self.assertEqual(raised.exception.code, "bad_provider")
        self.assertEqual(self.restarts, 0)

    def test_node_not_running_still_saves_the_choice(self):
        # No status file at all: the node is down, so there is nothing to restart and no positions to lose.
        out = feed_switch.switch("kite", restart=self.restart)
        self.assertEqual(self.store["feed_provider"], "kite")
        self.assertEqual(self.restarts, 0)
        self.assertFalse(out["restarted"])

    def test_failed_restart_is_reported_not_hidden(self):
        self.node("upstox")
        out = feed_switch.switch("kite", restart=lambda: False)
        self.assertEqual(self.store["feed_provider"], "kite")
        self.assertFalse(out["restarted"])
        self.assertIn("restart", out["note"].lower())


if __name__ == "__main__":
    unittest.main()

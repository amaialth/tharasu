"""Groww API key and secret: stored in the app's settings, never returned by the API."""

import unittest
from unittest import mock

from backend.brokers import groww


class GrowwCredentialTests(unittest.TestCase):
    def setUp(self):
        self.store: dict[str, str] = {}
        for name, fn in (("get_setting", lambda k: self.store.get(k)),
                         ("set_setting", lambda k, v: self.store.pop(k, None) if not v else self.store.__setitem__(k, v))):
            p = mock.patch.object(groww, name, fn)
            p.start()
            self.addCleanup(p.stop)

    def test_nothing_saved_means_not_configured(self):
        self.assertEqual(groww.status(), {"configured": False, "masked_key": None})

    def test_save_stores_both_and_status_never_reveals_them(self):
        out = groww.save("  key-ABCDEFGH1234  ", "  secret-XYZ9876  ")
        self.assertEqual(self.store["groww_api_key"], "key-ABCDEFGH1234")
        self.assertEqual(self.store["groww_api_secret"], "secret-XYZ9876")
        self.assertTrue(out["configured"])
        self.assertEqual(out["masked_key"], "...1234")
        self.assertNotIn("secret", str(out).lower().replace("configured", ""))
        self.assertNotIn("XYZ9876", str(out))

    def test_both_fields_are_required(self):
        for key, secret in (("", "s"), ("k", ""), ("  ", "  ")):
            with self.assertRaises(groww.GrowwConfigError):
                groww.save(key, secret)
        self.assertEqual(self.store, {})

    def test_clear_removes_both(self):
        groww.save("k1234", "s")
        self.assertEqual(groww.clear(), {"configured": False, "masked_key": None})
        self.assertEqual(self.store, {})


if __name__ == "__main__":
    unittest.main()

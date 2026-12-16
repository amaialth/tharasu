import unittest

from tests._support import IsolatedStateTestCase, csrf_headers, fresh_test_client, login


class WatcherRouterTests(IsolatedStateTestCase, unittest.TestCase):
    def test_off_by_default_and_settings_are_validated(self):
        with fresh_test_client() as client:
            login(client)
            headers = csrf_headers(client)
            state = client.get("/api/watcher/").json()
            self.assertEqual((state["enabled"], state["trade"], state["cap"], state["used"], state["entries"]),
                             (False, False, 10, 0, []))
            for cap in (0, 51):
                self.assertEqual(client.put("/api/watcher/settings", json={"cap": cap}, headers=headers).status_code, 400)
            done = client.put("/api/watcher/settings", json={"enabled": True, "cap": 3}, headers=headers)
            self.assertEqual(done.status_code, 200, done.text)
            self.assertEqual((done.json()["enabled"], done.json()["trade"], done.json()["cap"]), (True, False, 3))

    def test_write_needs_the_csrf_header(self):
        with fresh_test_client() as client:
            login(client)
            self.assertEqual(client.put("/api/watcher/settings", json={"trade": True}).status_code, 403)

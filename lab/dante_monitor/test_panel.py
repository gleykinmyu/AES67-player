import http.client
from contextlib import closing
import json
import unittest
from unittest.mock import patch
from panel import panel


class PanelTests(unittest.TestCase):
    def test_snapshot_only(self):
        with panel(b"<html>monitor</html>", 0) as (publish, port):
            def request(path, method="GET", headers=None):
                with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=3)) as client:
                    client.request(method, path, headers=headers or {})
                    res = client.getresponse()
                    return res.status, res.read()

            self.assertEqual(request("/")[0], 200)
            self.assertEqual(request("/api/status")[0], 503)
            self.assertEqual(request("/api/status", "POST")[0], 501)
            self.assertEqual(request("/other")[0], 404)
            self.assertEqual(request("/", headers={"Host":"example.org"})[0], 403)
            row = {"devices":[{"online":True}]}
            publish(row)
            row["devices"].clear()
            status, body = request("/api/status")
            self.assertEqual(status, 200)
            self.assertTrue(json.loads(body)["devices"][0]["online"])
            with patch("panel.monotonic", return_value=float("inf")):
                self.assertEqual(request("/api/status")[0], 503)

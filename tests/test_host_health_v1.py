import unittest
import ssl
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

from tools import host_health
from player import wait_live


class MonitorTests(unittest.TestCase):
    def probe(self, code=401, error=None):
        with patch.object(host_health, "transport", return_value={"alsa":"RUNNING", "ptp":"locked"}), \
                patch("http.client.HTTPSConnection") as https:
            conn = https.return_value
            conn.getresponse.side_effect = [Mock(status=200), error or Mock(status=code)]
            result = host_health.check_v1(urlsplit("https://localhost:8443"), Mock(), None, None)
            conn.request.assert_called_with("GET", "/api/v1/state")
            conn.close.assert_called_once()
            return result

    def test_only_protected_api_is_ready(self):
        self.assertTrue(self.probe()["ready"])
        for code in [200, 302, 403, 500]:
            self.assertFalse(self.probe(code)["ready"])
        self.assertFalse(self.probe(error=ssl.SSLError())["ready"])

    @patch.dict("os.environ", PLAYER_HOME="state/v1/data")
    @patch("ssl.create_default_context")
    @patch.object(wait_live, "api_ready", return_value=True)
    @patch.object(wait_live, "call")
    @patch("subprocess.run")
    def test_cutover(self, run, status, api, tls):
        run.return_value = Mock(returncode=0, stdout="0\n0\n")
        status.return_value = dict(ready=True, ptp="locked", frame=1, revision=2, degraded=False, fallback=False)
        self.assertTrue(wait_live.wait("engine", "transport"))
        self.assertEqual(run.call_args.args[0][:2], ["docker", "inspect"])
        run.return_value.stdout = "1\n0\n"
        self.assertFalse(wait_live.wait("engine", "transport"))


if __name__ == "__main__":
    unittest.main()

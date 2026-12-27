"""Loopback only. Serve immutable snapshots without invoking device operations."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread
from time import monotonic


@contextmanager
def panel(html, port=9876):
    latest = None

    def publish(row):
        nonlocal latest
        latest = (monotonic(), json.dumps(row, allow_nan=False).encode())

    class View(BaseHTTPRequestHandler):
        timeout = 4

        def log_message(self, *args):
            pass

        def do_GET(self):
            host = self.headers.get("Host", "").split(":")[0]
            if host not in ("localhost", "127.0.0.1"):
                return self.send_error(403)
            path = self.path.split("?", 1)[0]
            if path == "/":
                body, mime = html, "text/html; charset=utf-8"
            elif path == "/api/status":
                frame = latest
                if not frame or monotonic() - frame[0] > 6:
                    return self.send_error(503)
                body, mime = frame[1], "application/json"
            else:
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                             "connect-src 'self'; img-src data:; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", port), View) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield publish, server.server_port
        finally:
            server.shutdown()
            thread.join()

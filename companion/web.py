"""Local web page and JSON API (127.0.0.1 only)."""
from __future__ import annotations

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs

log = logging.getLogger("companion.web")
PAGE = Path(__file__).with_name("page.html")


class WebServer:
    def __init__(self, port: int, routes_get: dict[str, Callable[[dict], Any]],
                 routes_post: dict[str, Callable[[dict], Any]]) -> None:
        self.port = port
        self.routes_get = routes_get
        self.routes_post = routes_post
        self.httpd: ThreadingHTTPServer | None = None

    def start(self) -> None:
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:  # quiet
                log.debug(fmt, *args)

            def _send(self, code: int, body: bytes, ctype: str) -> None:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def _json(self, code: int, obj: Any) -> None:
                self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

            def do_GET(self) -> None:  # noqa: N802
                path, _, qs = self.path.partition("?")
                query = {k: v[0] for k, v in parse_qs(qs).items()}
                if path in ("/", "/index.html"):
                    self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
                    return
                fn = outer.routes_get.get(path)
                if fn is None:
                    self._json(404, {"error": "not found"})
                    return
                try:
                    self._json(200, fn(query))
                except Exception as e:
                    log.exception("GET %s failed", path)
                    self._json(500, {"error": f"{type(e).__name__}: {e}"})

            def do_POST(self) -> None:  # noqa: N802
                path = self.path.split("?", 1)[0]
                fn = outer.routes_post.get(path)
                if fn is None:
                    self._json(404, {"error": "not found"})
                    return
                # Only accept same-origin JSON posts (blocks cross-site form posts from other pages).
                if "application/json" not in (self.headers.get("Content-Type") or ""):
                    self._json(415, {"error": "expected application/json"})
                    return
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    body = json.loads(self.rfile.read(n).decode("utf-8") or "{}") if n else {}
                    self._json(200, fn(body if isinstance(body, dict) else {}))
                except Exception as e:
                    log.exception("POST %s failed", path)
                    self._json(500, {"error": f"{type(e).__name__}: {e}"})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, name="web", daemon=True).start()
        log.info("page at http://127.0.0.1:%d/", self.port)

    def stop(self) -> None:
        if self.httpd is not None:
            self.httpd.shutdown()
            self.httpd.server_close()

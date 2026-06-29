"""Run the R&D regulation review web app.

Usage:
    py -3.8 app.py
"""
from __future__ import annotations

import json
import mimetypes
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from rnd_agent.agent import ReviewAgent
from rnd_agent.config import ROOT_DIR, STATIC_DIR, env
from rnd_agent.rules import serialize_rule_sets


agent = ReviewAgent()


class Handler(BaseHTTPRequestHandler):
    server_version = "RndRegsAgent/0.1"

    def do_GET(self) -> None:  # noqa: N802 - stdlib method name
        parsed = urlparse(self.path)
        if parsed.path == "/":
            return self._send_file(STATIC_DIR / "index.html")
        if parsed.path == "/api/health":
            return self._send_json(agent.health())
        if parsed.path == "/api/rules":
            return self._send_json({"rule_sets": serialize_rule_sets()})
        if parsed.path == "/api/provision":
            params = parse_qs(parsed.query)
            pid = (params.get("id") or [""])[0]
            key = (params.get("lawApiKey") or [""])[0]
            return self._send_json(agent.get_provision(pid, key))
        if parsed.path.startswith("/static/"):
            relative = parsed.path[len("/static/"):]
            return self._send_file((STATIC_DIR / relative).resolve())
        return self._send_json({"ok": False, "errors": [{"code": "not_found", "message": "Not found"}]}, status=404)

    def do_POST(self) -> None:  # noqa: N802 - stdlib method name
        parsed = urlparse(self.path)
        payload = self._read_json()
        if parsed.path == "/api/analyze":
            return self._send_json(agent.analyze(payload))
        if parsed.path == "/api/search":
            return self._send_json(agent.search(payload.get("query", ""), payload.get("lawApiKey", "")))
        return self._send_json({"ok": False, "errors": [{"code": "not_found", "message": "Not found"}]}, status=404)

    def log_message(self, fmt: str, *args) -> None:
        # Keep request logs compact and avoid echoing query strings that may contain temporary keys.
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        raw = self.rfile.read(min(length, 2_000_000))
        try:
            return json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            return {}

    def _send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path) -> None:
        try:
            # Only serve files inside the app root.
            path = path.resolve()
            if not str(path).startswith(str(ROOT_DIR.resolve())) or not path.is_file():
                raise FileNotFoundError
            body = path.read_bytes()
        except FileNotFoundError:
            return self._send_json({"ok": False, "errors": [{"code": "not_found", "message": "File not found"}]}, status=404)
        content_type = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        if path.suffix == ".svg":
            content_type = "image/svg+xml"
        elif path.suffix in (".html", ".css", ".js"):
            content_type = f"{content_type}; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    settings = env()
    host = settings["HOST"]
    port = int(settings["PORT"])
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"R&D regulation agent running at http://{host}:{port}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping server.")
    finally:
        server.server_close()


if __name__ == "__main__":
    os.chdir(Path(__file__).resolve().parent)
    main()

"""Run the R&D regulation review web app.

Usage:
    py -3.8 app.py
"""
from __future__ import annotations

import json
import mimetypes
import os
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional, Tuple
from urllib.parse import parse_qs, unquote, urlparse

from rnd_agent.agent import ReviewAgent
from rnd_agent.config import STATIC_DIR, env
from rnd_agent.rules import serialize_rule_sets


STATIC_ROOT = STATIC_DIR.resolve()
MAX_BODY_BYTES = 2_000_000
_SENSITIVE_QS_PATTERN = re.compile(r"([?&](?:lawApiKey|OC|api_key|key|token)=)([^&\s]+)", re.IGNORECASE)

agent = ReviewAgent()


def resolve_static_path(relative_path: str, static_root: Path = STATIC_ROOT) -> Optional[Path]:
    """Resolve a user-supplied static subpath strictly inside static_root.

    Prevents path traversal (e.g. /static/../.env, URL-encoded %2e%2e, backslashes,
    or sibling prefix tricks).
    """
    decoded = unquote(relative_path or "")
    if not decoded or "\x00" in decoded or "\\" in decoded or decoded.startswith("/"):
        return None
    base = static_root.resolve()
    try:
        candidate = (base / decoded).resolve()
        candidate.relative_to(base)
    except (OSError, ValueError):
        return None
    if not candidate.is_file():
        return None
    return candidate


def sanitize_log_text(text: str) -> str:
    """Redact sensitive query parameters from HTTP access logs."""
    return _SENSITIVE_QS_PATTERN.sub(r"\1[REDACTED]", text)


class Handler(BaseHTTPRequestHandler):
    server_version = "RndRegsAgent/0.2"

    def _extract_law_key(self, payload: Optional[dict] = None, params: Optional[dict] = None) -> str:
        header_key = (self.headers.get("X-Law-Api-Key") or "").strip()
        if header_key:
            return header_key
        if payload and isinstance(payload.get("lawApiKey"), str):
            body_key = payload["lawApiKey"].strip()
            if body_key:
                return body_key
        if params:
            qs_key = (params.get("lawApiKey") or [""])[0].strip()
            if qs_key:
                return qs_key
        return ""

    def do_GET(self) -> None:  # noqa: N802 - stdlib method name
        parsed = urlparse(self.path)
        if parsed.path == "/":
            return self._send_static_file("index.html")
        if parsed.path == "/api/health":
            return self._send_json(agent.health())
        if parsed.path == "/api/rules":
            rules = serialize_rule_sets()
            return self._send_json({"count": len(rules), "rule_sets": rules})
        if parsed.path == "/api/provision":
            params = parse_qs(parsed.query)
            pid = (params.get("id") or [""])[0]
            key = self._extract_law_key(params=params)
            return self._send_json(agent.get_provision(pid, key))
        if parsed.path.startswith("/static/"):
            relative = parsed.path[len("/static/"):]
            return self._send_static_file(relative)
        return self._send_json({"ok": False, "errors": [{"code": "not_found", "message": "Not found"}]}, status=404)

    def do_POST(self) -> None:  # noqa: N802 - stdlib method name
        parsed = urlparse(self.path)
        payload, err = self._read_json()
        if err is not None:
            return self._send_json({"ok": False, "errors": [{"code": "invalid_json", "message": err}]}, status=400)
        if parsed.path == "/api/analyze":
            enriched = dict(payload)
            header_key = self._extract_law_key(payload=payload)
            if header_key:
                enriched["lawApiKey"] = header_key
            return self._send_json(agent.analyze(enriched))
        if parsed.path == "/api/search":
            key = self._extract_law_key(payload=payload)
            rule_set_ids = payload.get("ruleSetIds")
            if not isinstance(rule_set_ids, list):
                rule_set_ids = None
            include_all = bool(payload.get("includeAll", True))
            return self._send_json(
                agent.search(
                    payload.get("query", ""),
                    law_api_key=key,
                    rule_set_ids=rule_set_ids,
                    include_all=include_all,
                )
            )
        if parsed.path == "/api/provision":
            pid = str(payload.get("id") or payload.get("provisionId") or "").strip()
            key = self._extract_law_key(payload=payload)
            return self._send_json(agent.get_provision(pid, key))
        return self._send_json({"ok": False, "errors": [{"code": "not_found", "message": "Not found"}]}, status=404)

    def log_message(self, fmt: str, *args) -> None:
        # Keep request logs compact and redact query strings that may contain temporary keys.
        rendered = sanitize_log_text(fmt % args)
        sys.stderr.write("%s - %s\n" % (self.address_string(), rendered))

    def _read_json(self) -> Tuple[dict, Optional[str]]:
        raw_length = (self.headers.get("Content-Length") or "0").strip()
        try:
            length = int(raw_length)
        except ValueError:
            return {}, "유효하지 않은 Content-Length 헤더입니다."
        if length < 0:
            return {}, "유효하지 않은 Content-Length 헤더입니다."
        if length == 0:
            return {}, None
        if length > MAX_BODY_BYTES:
            return {}, "요청 본문이 허용 크기를 초과했습니다."
        raw = self.rfile.read(length)
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return {}, "JSON 본문을 해석할 수 없습니다."
        if not isinstance(parsed, dict):
            return {}, "JSON 객체 형식이어야 합니다."
        return parsed, None

    def _write_security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")

    def _send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self._write_security_headers()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_static_file(self, relative_path: str) -> None:
        path = resolve_static_path(relative_path)
        if path is None:
            return self._send_json({"ok": False, "errors": [{"code": "not_found", "message": "File not found"}]}, status=404)
        try:
            body = path.read_bytes()
        except OSError:
            return self._send_json({"ok": False, "errors": [{"code": "not_found", "message": "File not found"}]}, status=404)
        content_type = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        if path.suffix == ".svg":
            content_type = "image/svg+xml"
        elif path.suffix in (".html", ".css", ".js"):
            content_type = f"{content_type}; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self._write_security_headers()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def create_server(host: str = "", port: Optional[int] = None) -> ThreadingHTTPServer:
    settings = env()
    bind_host = host or settings["HOST"]
    bind_port = int(settings["PORT"]) if port is None else port
    return ThreadingHTTPServer((bind_host, bind_port), Handler)


def main() -> None:
    settings = env()
    host = settings["HOST"]
    port = int(settings["PORT"])
    server = create_server(host, port)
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

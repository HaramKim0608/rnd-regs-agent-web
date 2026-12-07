import http.client
import json
import threading
import unittest
from pathlib import Path

from app import create_server, resolve_static_path, sanitize_log_text
from rnd_agent.agent import ReviewAgent
from rnd_agent.law_api import clear_client_pool


class SecurityHelpersTests(unittest.TestCase):
    def test_resolve_static_path_blocks_traversal_and_env_leak(self) -> None:
        self.assertIsNotNone(resolve_static_path("index.html"))
        self.assertIsNotNone(resolve_static_path("app.js"))
        # Path traversal attempts must all be blocked
        self.assertIsNone(resolve_static_path("../.env"))
        self.assertIsNone(resolve_static_path("../.env.example"))
        self.assertIsNone(resolve_static_path("../app.py"))
        self.assertIsNone(resolve_static_path("..%2fapp.py"))
        self.assertIsNone(resolve_static_path("..%2F.env.example"))
        self.assertIsNone(resolve_static_path("..\\app.py"))
        self.assertIsNone(resolve_static_path("/etc/passwd"))
        self.assertIsNone(resolve_static_path("index.html\x00.png"))

    def test_sanitize_log_text_redacts_sensitive_query_params(self) -> None:
        line = '"GET /api/provision?id=law:260807:JO0011&lawApiKey=MY_SECRET_OC HTTP/1.1" 200 -'
        redacted = sanitize_log_text(line)
        self.assertNotIn("MY_SECRET_OC", redacted)
        self.assertIn("lawApiKey=[REDACTED]", redacted)


class HttpServerIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = create_server("127.0.0.1", 0)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        clear_client_pool()

    def _request(self, method: str, path: str, body: dict = None, headers: dict = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        req_headers = dict(headers or {})
        payload = None
        if body is not None:
            payload = json.dumps(body).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")
        conn.request(method, path, body=payload, headers=req_headers)
        resp = conn.getresponse()
        raw = resp.read()
        resp_headers = dict(resp.getheaders())
        conn.close()
        return resp.status, resp_headers, raw

    def test_blocks_path_traversal_over_http(self) -> None:
        for bad_path in ("/static/../app.py", "/static/../.env.example", "/static/..%2fapp.py"):
            status, headers, _raw = self._request("GET", bad_path)
            self.assertEqual(404, status, f"Expected 404 for {bad_path}")
            self.assertEqual("nosniff", headers.get("X-Content-Type-Options"))
            self.assertEqual("DENY", headers.get("X-Frame-Options"))

    def test_serves_health_rules_and_index(self) -> None:
        status, _h, body = self._request("GET", "/api/health")
        self.assertEqual(200, status)
        data = json.loads(body.decode("utf-8"))
        self.assertEqual("ok", data["status"])
        self.assertEqual(16, data["rule_count"])
        self.assertIn("cache", data)

        status, _h, body = self._request("GET", "/api/rules")
        self.assertEqual(200, status)
        rules_data = json.loads(body.decode("utf-8"))
        self.assertEqual(16, rules_data["count"])
        self.assertEqual(16, len(rules_data["rule_sets"]))

        status, headers, body = self._request("GET", "/")
        self.assertEqual(200, status)
        self.assertIn("text/html", headers.get("Content-Type", ""))
        self.assertIn("국가 R&amp;D 규정 검토", body.decode("utf-8"))

    def test_analyze_offline_fallback_returns_scoped_rules(self) -> None:
        agent = ReviewAgent(settings_override={"LAW_API_KEY": "", "LAW_API_URL": "https://www.law.go.kr/DRF", "OPENAI_API_KEY": "", "OPENAI_MODEL": "gpt-5.5"})
        res = agent.analyze({"question": "주관연구개발기관 연구개발비 협약변경 승인 여부 검토"})
        self.assertTrue(res["ok"])
        self.assertFalse(res["used_ai"])
        self.assertEqual("원문 조회 필요", res["result"]["decision"]["label"])
        selected_ids = {r["id"] for r in res["retrieval"]["suggested"]["selected_rule_sets"]}
        self.assertIn("innovation_act", selected_ids)
        self.assertNotIn("sector_kt_act", selected_ids)

    def test_invalid_json_returns_400(self) -> None:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("POST", "/api/analyze", body=b"{broken-json", headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        resp.read()
        conn.close()
        self.assertEqual(400, resp.status)

    def test_search_and_provision_post_endpoints_validate_input(self) -> None:
        status, _h, body = self._request("POST", "/api/search", body={"query": "가"})
        self.assertEqual(200, status)
        data = json.loads(body.decode("utf-8"))
        self.assertEqual("invalid_query", data["errors"][0]["code"])

        status, _h, body = self._request(
            "POST",
            "/api/provision",
            body={"provisionId": "bad-format"},
            headers={"X-Law-Api-Key": "temp-header-key"},
        )
        self.assertEqual(200, status)
        prov_data = json.loads(body.decode("utf-8"))
        self.assertEqual("invalid_provision_id", prov_data["errors"][0]["code"])


if __name__ == "__main__":
    unittest.main()

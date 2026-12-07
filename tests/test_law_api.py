import threading
import time
import unittest
from unittest.mock import patch

from requests import Response

from rnd_agent.law_api import (
    ERROR_AUTH_FAILED,
    ERROR_PARSE_FAILED,
    LawApiClient,
    LawApiError,
    TimedCache,
    _parse_xml,
    clear_client_pool,
    format_unit_id,
    get_law_api_client,
)


def make_response(content: str, status_code: int = 200) -> Response:
    response = Response()
    response.status_code = status_code
    response.encoding = "utf-8"
    response._content = content.encode("utf-8")
    return response


class ParseXmlTests(unittest.TestCase):
    def test_reports_unapproved_api_access_as_auth_failure(self) -> None:
        response = make_response(
            "<html><body><h2>미신청된 목록/본문에 대한 접근입니다.</h2></body></html>"
        )
        with self.assertRaises(LawApiError) as context:
            _parse_xml(response)
        self.assertEqual(ERROR_AUTH_FAILED, context.exception.code)

    def test_reports_other_html_as_parse_failure(self) -> None:
        response = make_response("<html><body>unexpected response</body></html>")
        with self.assertRaises(LawApiError) as context:
            _parse_xml(response)
        self.assertEqual(ERROR_PARSE_FAILED, context.exception.code)

    def test_parses_xml_response(self) -> None:
        root = _parse_xml(make_response("<LawSearch><totalCnt>1</totalCnt></LawSearch>"))
        self.assertEqual("LawSearch", root.tag)


class BranchArticleAndAnnexTests(unittest.TestCase):
    def test_format_unit_id_supports_gaji(self) -> None:
        self.assertEqual("JO0011", format_unit_id("JO", "11"))
        self.assertEqual("JO0011_02", format_unit_id("JO", "11", "2"))
        self.assertEqual("BP0001_03", format_unit_id("BP", "1", "3"))

    def test_get_law_detail_parses_branch_articles_and_annexes(self) -> None:
        xml_body = """
        <법령>
          <기본정보>
            <법령명_한글>국가연구개발혁신법 시행령</법령명_한글>
            <시행일자>20260506</시행일자>
          </기본정보>
          <조문>
            <조문단위>
              <조문번호>11</조문번호>
              <조문여부>조문</조문여부>
              <조문제목>협약의 변경</조문제목>
              <조문내용>제11조(협약의 변경) 협약을 변경하려는 경우 승인을 받아야 한다.</조문내용>
              <항>
                <항번호>①</항번호>
                <항내용>① 중요한 변경은 사전 승인을 받아야 한다.</항내용>
                <호>
                  <호번호>1.</호번호>
                  <호내용>1. 주관연구개발기관의 변경</호내용>
                </호>
              </항>
            </조문단위>
            <조문단위>
              <조문번호>11</조문번호>
              <조문가지번호>2</조문가지번호>
              <조문여부>조문</조문여부>
              <조문제목>경미한 협약의 변경</조문제목>
              <조문내용>제11조의2(경미한 협약의 변경) 경미한 사항은 통보로 갈음할 수 있다.</조문내용>
            </조문단위>
          </조문>
          <별표>
            <별표단위>
              <별표번호>2</별표번호>
              <별표제목>연구개발비 계상기준</별표제목>
              <별표내용>직접비 및 간접비 계상 기준 표</별표내용>
              <별표서식파일링크>https://www.law.go.kr/annex2.pdf</별표서식파일링크>
            </별표단위>
          </별표>
        </법령>
        """
        client = LawApiClient(api_key="demo-key")
        with patch("rnd_agent.law_api._request_with_retry", return_value=make_response(xml_body)):
            detail = client.get_law_detail("285767")

        self.assertEqual(2, len(detail["articles"]))
        self.assertEqual("", detail["articles"][0]["조문가지번호"])
        self.assertEqual("2", detail["articles"][1]["조문가지번호"])
        self.assertEqual("경미한 협약의 변경", detail["articles"][1]["조문제목"])
        self.assertEqual(1, len(detail["annexes"]))
        self.assertEqual("2", detail["annexes"][0]["별표번호"])

    def test_get_admin_rule_detail_parses_flat_branch_articles(self) -> None:
        xml_body = """
        <AdmRulService>
          <행정규칙기본정보>
            <행정규칙명>국가연구개발사업 연구개발비 사용 기준</행정규칙명>
            <시행일자>20260506</시행일자>
          </행정규칙기본정보>
          <조문내용>제73조의2(간접비 사용 변경) 간접비 증액은 사전 승인을 받아야 한다.</조문내용>
        </AdmRulService>
        """
        client = LawApiClient(api_key="demo-key")
        with patch("rnd_agent.law_api._request_with_retry", return_value=make_response(xml_body)):
            detail = client.get_admin_rule_detail("2100000278740")

        self.assertEqual(1, len(detail["articles"]))
        self.assertEqual("73", detail["articles"][0]["조문번호"])
        self.assertEqual("2", detail["articles"][0]["조문가지번호"])
        self.assertEqual("간접비 사용 변경", detail["articles"][0]["조문제목"])


class CacheAndPoolTests(unittest.TestCase):
    def tearDown(self) -> None:
        clear_client_pool()

    def test_timed_cache_lru_ttl_and_thread_safety(self) -> None:
        cache = TimedCache(ttl_seconds=1, max_entries=2)
        cache.set(("a",), 1)
        cache.set(("b",), 2)
        self.assertEqual(1, cache.get(("a",)))  # moves 'a' to MRU
        cache.set(("c",), 3)  # evicts 'b'
        self.assertIsNone(cache.get(("b",)))
        self.assertEqual(1, cache.get(("a",)))
        self.assertEqual(3, cache.get(("c",)))

        errors = []

        def worker(idx: int) -> None:
            try:
                for step in range(20):
                    cache.set((idx, step), step)
                    cache.get((idx, step))
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual([], errors)

    def test_client_pool_reuses_same_client_across_requests(self) -> None:
        c1 = get_law_api_client(api_key="secret-oc-1")
        c2 = get_law_api_client(api_key="secret-oc-1")
        c3 = get_law_api_client(api_key="secret-oc-2")
        self.assertIs(c1, c2)
        self.assertIsNot(c1, c3)


if __name__ == "__main__":
    unittest.main()

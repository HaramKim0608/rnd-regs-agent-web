import unittest

from requests import Response

from rnd_agent.law_api import (
    ERROR_AUTH_FAILED,
    ERROR_PARSE_FAILED,
    LawApiError,
    _parse_xml,
)


def make_response(content: str) -> Response:
    response = Response()
    response.status_code = 200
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


if __name__ == "__main__":
    unittest.main()

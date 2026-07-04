"""National Law Information Center client.

This module borrows the core pattern from korean-rnd-regs-mcp: retrieve the
official XML at runtime, rebuild article text from the XML hierarchy, and keep
only short-lived in-memory caches. It deliberately does not persist full legal
texts, which keeps the service easier to operate and refresh.
"""
from __future__ import annotations

import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

import requests


ERROR_AUTH_FAILED = "auth_failed"
ERROR_RATE_LIMITED = "rate_limited"
ERROR_PARSE_FAILED = "parse_failed"
ERROR_NOT_FOUND = "not_found"

DEFAULT_LAW_API_URL = "https://www.law.go.kr/DRF"
_FLAT_ARTICLE_PATTERN = re.compile(r"제(\d+)조(?:의(\d+))?\s*\((.+?)\)\s*(.*)", re.DOTALL)


class LawApiError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"[{code}] {message}")
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ResolvedDocId:
    doc_id: str
    effective_date: str
    is_updated: bool
    manifest_doc_id: str


class TimedCache:
    def __init__(self, ttl_seconds: int = 60 * 60 * 24) -> None:
        self.ttl_seconds = ttl_seconds
        self._values: Dict[Tuple[Any, ...], Tuple[float, Any]] = {}

    def get(self, key: Tuple[Any, ...]) -> Any | None:
        value = self._values.get(key)
        if value is None:
            return None
        created, payload = value
        if time.time() - created > self.ttl_seconds:
            self._values.pop(key, None)
            return None
        return payload

    def set(self, key: Tuple[Any, ...], value: Any) -> None:
        self._values[key] = (time.time(), value)


def _request_with_retry(url: str, params: dict, timeout: int = 30) -> requests.Response:
    backoff = 1.0
    last_error = "Unknown"
    for attempt in range(3):
        try:
            response = requests.get(url, params=params, timeout=timeout)
            if response.status_code == 429 or 500 <= response.status_code < 600:
                if attempt < 2:
                    time.sleep(backoff)
                    backoff *= 2
                    continue
                code = ERROR_RATE_LIMITED if response.status_code == 429 else ERROR_PARSE_FAILED
                raise LawApiError(code, f"HTTP {response.status_code} after retry")
            if response.status_code in (401, 403):
                raise LawApiError(ERROR_AUTH_FAILED, "국가법령정보센터 OC 키를 확인하십시오.")
            if 400 <= response.status_code < 500:
                raise LawApiError(ERROR_PARSE_FAILED, f"HTTP {response.status_code}")
            return response
        except requests.exceptions.RequestException as exc:
            last_error = type(exc).__name__
            if attempt < 2:
                time.sleep(backoff)
                backoff *= 2
                continue
    raise LawApiError(ERROR_PARSE_FAILED, f"네트워크 오류: {last_error}")


def _parse_xml(response: requests.Response) -> ET.Element:
    content = response.content
    decoded = content.decode(response.encoding or "utf-8", errors="replace")
    if "<html" in decoded[:2000].lower():
        if "미신청된 목록/본문" in decoded:
            raise LawApiError(
                ERROR_AUTH_FAILED,
                "국가법령정보센터에서 법령·행정규칙의 목록/본문 API 이용권한을 확인하십시오.",
            )
        raise LawApiError(
            ERROR_PARSE_FAILED,
            "국가법령정보센터가 XML이 아닌 HTML 응답을 반환했습니다.",
        )
    try:
        root = ET.fromstring(content)
    except ET.ParseError as exc:
        raise LawApiError(ERROR_PARSE_FAILED, f"XML 파싱 실패: {type(exc).__name__}") from exc
    err = root.findtext(".//message") or root.findtext(".//error")
    if err and "정상" not in err:
        raise LawApiError(ERROR_PARSE_FAILED, err[:180])
    return root


def _build_article_content(article_elem: ET.Element) -> str:
    parts: list[str] = []
    intro = (article_elem.findtext("조문내용") or "").strip()
    if intro:
        parts.append(intro)
    for paragraph in article_elem.findall("항"):
        text = (paragraph.findtext("항내용") or "").strip()
        if text:
            parts.append(text)
        for sub in paragraph.findall("호"):
            sub_text = (sub.findtext("호내용") or "").strip()
            if sub_text:
                parts.append("  " + sub_text)
    return "\n".join(parts)


def _build_subparagraph(ho_elem: ET.Element) -> dict:
    number = (ho_elem.findtext("호번호") or "").strip()
    source_text = (ho_elem.findtext("호내용") or "").strip()
    text = source_text[len(number):].lstrip() if number and source_text.startswith(number) else source_text
    return {"number": number, "text": text, "source_text": source_text}


def _build_paragraph(hang_elem: ET.Element) -> dict:
    number = (hang_elem.findtext("항번호") or "").strip()
    source_text = (hang_elem.findtext("항내용") or "").strip()
    text = source_text[len(number):].lstrip() if number and source_text.startswith(number) else source_text
    return {
        "number": number,
        "text": text,
        "source_text": source_text,
        "subparagraphs": [_build_subparagraph(ho) for ho in hang_elem.findall("호")],
    }


def _build_article_structure(article_elem: ET.Element) -> dict:
    return {
        "title": (article_elem.findtext("조문내용") or "").strip(),
        "paragraphs": [_build_paragraph(h) for h in article_elem.findall("항")],
    }


def _parse_flat_article(elem: ET.Element) -> Optional[dict]:
    text = (elem.text or "").strip()
    if not text:
        return None
    match = _FLAT_ARTICLE_PATTERN.match(text)
    if not match:
        return None
    no, gaji, title, _body = match.groups()
    if gaji:
        return None
    return {
        "조문번호": no,
        "조문제목": title or "",
        "조문내용": text,
        "structured": {"title": text.split("\n", 1)[0], "paragraphs": []},
    }


class LawApiClient:
    def __init__(self, api_key: str = "", base_url: str = DEFAULT_LAW_API_URL) -> None:
        self.api_key = (api_key or "").strip()
        self.base_url = base_url.rstrip("/")
        self._detail_cache = TimedCache()
        self._search_cache = TimedCache(ttl_seconds=60 * 60 * 6)
        self._resolve_cache = TimedCache(ttl_seconds=60 * 60 * 24)

    def _require_key(self) -> None:
        if not self.api_key:
            raise LawApiError(ERROR_AUTH_FAILED, "LAW_API_KEY 또는 화면의 OC 키가 필요합니다.")

    def search_laws(self, query: str, page_size: int = 5) -> list[dict]:
        self._require_key()
        key = ("search_laws", query, page_size)
        cached = self._search_cache.get(key)
        if cached is not None:
            return cached
        params = {
            "OC": self.api_key,
            "target": "law",
            "type": "XML",
            "query": query,
            "display": min(page_size, 50),
            "page": 1,
        }
        root = _parse_xml(_request_with_retry(f"{self.base_url}/lawSearch.do", params))
        items = []
        for elem in root.findall(".//law"):
            items.append({
                "doc_type": "law",
                "doc_id": elem.findtext("법령일련번호", "") or elem.findtext("법령ID", ""),
                "title": elem.findtext("법령명한글", ""),
                "effective_date": _format_date(elem.findtext("시행일자", "")),
            })
        if not items:
            raise LawApiError(ERROR_NOT_FOUND, f"법령 검색 결과가 없습니다: {query}")
        self._search_cache.set(key, items)
        return items

    def search_admin_rules(self, query: str, page_size: int = 5) -> list[dict]:
        self._require_key()
        key = ("search_admin_rules", query, page_size)
        cached = self._search_cache.get(key)
        if cached is not None:
            return cached
        params = {
            "OC": self.api_key,
            "target": "admrul",
            "type": "XML",
            "query": query,
            "display": min(page_size, 50),
            "page": 1,
        }
        root = _parse_xml(_request_with_retry(f"{self.base_url}/lawSearch.do", params))
        items = []
        for elem in root.findall(".//admrul"):
            items.append({
                "doc_type": "admrul",
                "doc_id": elem.findtext("행정규칙일련번호", ""),
                "title": elem.findtext("행정규칙명", ""),
                "effective_date": _format_date(elem.findtext("시행일자", "")),
            })
        if not items:
            raise LawApiError(ERROR_NOT_FOUND, f"행정규칙 검색 결과가 없습니다: {query}")
        self._search_cache.set(key, items)
        return items

    def get_law_detail(self, mst: str) -> dict:
        self._require_key()
        key = ("get_law_detail", mst)
        cached = self._detail_cache.get(key)
        if cached is not None:
            return cached
        params = {"OC": self.api_key, "target": "law", "type": "XML", "MST": mst}
        root = _parse_xml(_request_with_retry(f"{self.base_url}/lawService.do", params))
        articles = [
            {
                "조문번호": item.findtext("조문번호", ""),
                "조문제목": item.findtext("조문제목", ""),
                "조문내용": _build_article_content(item),
                "structured": _build_article_structure(item),
            }
            for item in root.findall(".//조문단위")
            if (item.findtext("조문여부") or "").strip() == "조문"
            and not (item.findtext("조문가지번호") or "").strip()
        ]
        result = {
            "doc_type": "law",
            "doc_id": mst,
            "title": root.findtext(".//법령명_한글", ""),
            "effective_date": _format_date(root.findtext(".//시행일자", "")),
            "articles": articles,
            "annexes": [],
        }
        if not articles and not result["title"]:
            raise LawApiError(ERROR_NOT_FOUND, f"법령 상세 결과가 없습니다: MST={mst}")
        self._detail_cache.set(key, result)
        return result

    def get_admin_rule_detail(self, admrul_id: str) -> dict:
        self._require_key()
        key = ("get_admin_rule_detail", admrul_id)
        cached = self._detail_cache.get(key)
        if cached is not None:
            return cached
        params = {"OC": self.api_key, "target": "admrul", "type": "XML", "ID": admrul_id}
        root = _parse_xml(_request_with_retry(f"{self.base_url}/lawService.do", params))
        articles = [
            {
                "조문번호": item.findtext("조문번호", ""),
                "조문제목": item.findtext("조문제목", ""),
                "조문내용": _build_article_content(item),
                "structured": _build_article_structure(item),
            }
            for item in root.findall(".//조문단위")
            if (item.findtext("조문여부") or "").strip() == "조문"
            and not (item.findtext("조문가지번호") or "").strip()
        ]
        if not articles:
            articles = [
                parsed
                for elem in root.findall("./조문내용")
                if (parsed := _parse_flat_article(elem)) is not None
            ]
        annexes = [
            {
                "별표번호": item.findtext("별표번호", ""),
                "별표제목": item.findtext("별표제목", ""),
                "별표내용": item.findtext("별표내용", ""),
                "별표서식파일링크": item.findtext("별표서식파일링크", ""),
            }
            for item in root.findall(".//별표단위")
        ]
        result = {
            "doc_type": "admrul",
            "doc_id": admrul_id,
            "title": root.findtext(".//행정규칙명", ""),
            "effective_date": _format_date(root.findtext(".//시행일자", "")),
            "articles": articles,
            "annexes": annexes,
        }
        if not articles and not annexes:
            raise LawApiError(ERROR_NOT_FOUND, f"행정규칙 상세 결과가 없습니다: ID={admrul_id}")
        self._detail_cache.set(key, result)
        return result

    def resolve_latest_doc_id(self, title: str, api_target: str, manifest_doc_id: str) -> ResolvedDocId:
        key = ("resolve", api_target, title, manifest_doc_id)
        cached = self._resolve_cache.get(key)
        if cached is not None:
            return cached
        fallback = ResolvedDocId(manifest_doc_id, "", False, manifest_doc_id)
        try:
            items = self.search_laws(title) if api_target == "law" else self.search_admin_rules(title)
        except LawApiError:
            self._resolve_cache.set(key, fallback)
            return fallback
        normalized_title = _normalize_title(title)
        matches = [item for item in items if _normalize_title(item["title"]) == normalized_title]
        if not matches:
            self._resolve_cache.set(key, fallback)
            return fallback
        selected = max(matches, key=lambda item: item.get("effective_date", ""))
        result = ResolvedDocId(
            doc_id=selected["doc_id"] or manifest_doc_id,
            effective_date=selected.get("effective_date", ""),
            is_updated=(selected["doc_id"] != manifest_doc_id),
            manifest_doc_id=manifest_doc_id,
        )
        self._resolve_cache.set(key, result)
        return result


def _normalize_title(title: str) -> str:
    return re.sub(r"\s+", "", title or "").replace("ㆍ", "·")


def _format_date(raw: str) -> str:
    raw = (raw or "").strip()
    if len(raw) == 8 and raw.isdigit():
        return f"{raw[:4]}-{raw[4:6]}-{raw[6:8]}"
    return raw

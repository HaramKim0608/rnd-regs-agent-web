"""National Law Information Center client.

Retrieves official XML at runtime, rebuilds article/annex structures (including
branch articles such as 제11조의2 and statutory annexes), and keeps bounded,
thread-safe in-memory caches shared across requests without persisting full
legal texts to disk.
"""
from __future__ import annotations

import hashlib
import re
import threading
import time
import xml.etree.ElementTree as ET
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import requests


ERROR_AUTH_FAILED = "auth_failed"
ERROR_RATE_LIMITED = "rate_limited"
ERROR_PARSE_FAILED = "parse_failed"
ERROR_NOT_FOUND = "not_found"

DEFAULT_LAW_API_URL = "https://www.law.go.kr/DRF"
_FLAT_ARTICLE_PATTERN = re.compile(r"제(\d+)조(?:의(\d+))?\s*\((.+?)\)\s*(.*)", re.DOTALL)
_FLAT_ARTICLE_NO_TITLE_PATTERN = re.compile(r"제(\d+)조(?:의(\d+))?\s+(.*)", re.DOTALL)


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
    """Thread-safe bounded LRU cache with per-entry TTL."""

    def __init__(self, ttl_seconds: int = 60 * 60 * 24, max_entries: int = 512) -> None:
        self.ttl_seconds = ttl_seconds
        self.max_entries = max(1, max_entries)
        self._values: "OrderedDict[Tuple[Any, ...], Tuple[float, Any]]" = OrderedDict()
        self._lock = threading.RLock()
        self._hits = 0
        self._misses = 0

    def get(self, key: Tuple[Any, ...]) -> Any:
        now = time.time()
        with self._lock:
            value = self._values.get(key)
            if value is None:
                self._misses += 1
                return None
            created, payload = value
            if now - created > self.ttl_seconds:
                self._values.pop(key, None)
                self._misses += 1
                return None
            self._values.move_to_end(key)
            self._hits += 1
            return payload

    def set(self, key: Tuple[Any, ...], value: Any) -> None:
        now = time.time()
        with self._lock:
            self._values[key] = (now, value)
            self._values.move_to_end(key)
            while len(self._values) > self.max_entries:
                self._values.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._values.clear()
            self._hits = 0
            self._misses = 0

    def stats(self) -> Dict[str, int]:
        with self._lock:
            return {
                "entries": len(self._values),
                "hits": self._hits,
                "misses": self._misses,
            }


def format_unit_id(prefix: str, number: str, gaji: str = "") -> str:
    """Format canonical unit_id such as JO0011, JO0011_02, BP0001, BP0001_02."""
    base = f"{prefix}{int(number):04d}"
    gaji_clean = (gaji or "").strip()
    if gaji_clean.isdigit() and int(gaji_clean) > 0:
        return f"{base}_{int(gaji_clean):02d}"
    return base


def _request_with_retry(
    url: str,
    params: dict,
    timeout: int = 30,
    session: Optional[requests.Session] = None,
) -> requests.Response:
    backoff = 1.0
    last_error = "Unknown"
    requester = session.get if session is not None else requests.get
    for attempt in range(3):
        try:
            response = requester(url, params=params, timeout=timeout)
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
    parts: List[str] = []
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
            for item in sub.findall("목"):
                item_text = (item.findtext("목내용") or "").strip()
                if item_text:
                    parts.append("    " + item_text)
    return "\n".join(parts)


def _build_subparagraph(ho_elem: ET.Element) -> dict:
    number = (ho_elem.findtext("호번호") or "").strip()
    source_text = (ho_elem.findtext("호내용") or "").strip()
    text = source_text[len(number):].lstrip() if number and source_text.startswith(number) else source_text
    items = []
    for mok in ho_elem.findall("목"):
        mok_no = (mok.findtext("목번호") or "").strip()
        mok_src = (mok.findtext("목내용") or "").strip()
        mok_text = mok_src[len(mok_no):].lstrip() if mok_no and mok_src.startswith(mok_no) else mok_src
        items.append({"number": mok_no, "text": mok_text, "source_text": mok_src})
    result = {"number": number, "text": text, "source_text": source_text}
    if items:
        result["items"] = items
    return result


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


def _parse_structured_articles(root: ET.Element) -> List[dict]:
    articles: List[dict] = []
    for item in root.findall(".//조문단위"):
        if (item.findtext("조문여부") or "").strip() != "조문":
            continue
        no = (item.findtext("조문번호") or "").strip()
        gaji = (item.findtext("조문가지번호") or "").strip()
        if not no.isdigit():
            continue
        articles.append({
            "조문번호": no,
            "조문가지번호": gaji if gaji.isdigit() and int(gaji) > 0 else "",
            "조문제목": (item.findtext("조문제목") or "").strip(),
            "조문내용": _build_article_content(item),
            "structured": _build_article_structure(item),
        })
    return articles


def _parse_flat_article(elem: ET.Element) -> Optional[dict]:
    text = (elem.text or "").strip()
    if not text:
        return None
    match = _FLAT_ARTICLE_PATTERN.match(text)
    if match:
        no, gaji, title, _body = match.groups()
    else:
        fallback = _FLAT_ARTICLE_NO_TITLE_PATTERN.match(text)
        if not fallback:
            return None
        no, gaji, _body = fallback.groups()
        title = ""
    return {
        "조문번호": no,
        "조문가지번호": (gaji or "").strip(),
        "조문제목": (title or "").strip(),
        "조문내용": text,
        "structured": {"title": text.split("\n", 1)[0], "paragraphs": []},
    }


def _parse_annexes(root: ET.Element) -> List[dict]:
    annexes: List[dict] = []
    for item in root.findall(".//별표단위"):
        no = (item.findtext("별표번호") or "").strip()
        gaji = (item.findtext("별표가지번호") or "").strip()
        if not no.isdigit():
            continue
        annexes.append({
            "별표번호": no,
            "별표가지번호": gaji if gaji.isdigit() and int(gaji) > 0 else "",
            "별표제목": (item.findtext("별표제목") or "").strip(),
            "별표내용": (item.findtext("별표내용") or "").strip(),
            "별표서식파일링크": (item.findtext("별표서식파일링크") or "").strip(),
        })
    return annexes


class LawApiClient:
    def __init__(
        self,
        api_key: str = "",
        base_url: str = DEFAULT_LAW_API_URL,
        detail_ttl: int = 60 * 60 * 24,
        search_ttl: int = 60 * 60 * 6,
        resolve_ttl: int = 60 * 60 * 24,
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.base_url = base_url.rstrip("/")
        self._detail_cache = TimedCache(ttl_seconds=detail_ttl, max_entries=128)
        self._search_cache = TimedCache(ttl_seconds=search_ttl, max_entries=256)
        self._resolve_cache = TimedCache(ttl_seconds=resolve_ttl, max_entries=256)
        self._thread_local = threading.local()

    def _session(self) -> requests.Session:
        session = getattr(self._thread_local, "session", None)
        if session is None:
            session = requests.Session()
            self._thread_local.session = session
        return session

    def _require_key(self) -> None:
        if not self.api_key:
            raise LawApiError(ERROR_AUTH_FAILED, "LAW_API_KEY 또는 화면의 OC 키가 필요합니다.")

    def cache_stats(self) -> Dict[str, Dict[str, int]]:
        return {
            "detail": self._detail_cache.stats(),
            "search": self._search_cache.stats(),
            "resolve": self._resolve_cache.stats(),
        }

    def search_laws(self, query: str, page_size: int = 5) -> List[dict]:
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
        root = _parse_xml(_request_with_retry(f"{self.base_url}/lawSearch.do", params, session=self._session()))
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

    def search_admin_rules(self, query: str, page_size: int = 5) -> List[dict]:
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
        root = _parse_xml(_request_with_retry(f"{self.base_url}/lawSearch.do", params, session=self._session()))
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
        root = _parse_xml(_request_with_retry(f"{self.base_url}/lawService.do", params, session=self._session()))
        articles = _parse_structured_articles(root)
        annexes = _parse_annexes(root)
        result = {
            "doc_type": "law",
            "doc_id": mst,
            "title": root.findtext(".//법령명_한글", ""),
            "effective_date": _format_date(root.findtext(".//시행일자", "")),
            "articles": articles,
            "annexes": annexes,
        }
        if not articles and not annexes and not result["title"]:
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
        root = _parse_xml(_request_with_retry(f"{self.base_url}/lawService.do", params, session=self._session()))
        articles = _parse_structured_articles(root)
        if not articles:
            articles = [
                parsed
                for elem in root.findall("./조문내용")
                if (parsed := _parse_flat_article(elem)) is not None
            ]
        annexes = _parse_annexes(root)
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
        except LawApiError as exc:
            # Do not permanently cache transient auth/rate/network failures for 24h.
            if exc.code == ERROR_NOT_FOUND:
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


_CLIENT_POOL_LOCK = threading.RLock()
_CLIENT_POOL: "OrderedDict[Tuple[str, str], LawApiClient]" = OrderedDict()
_CLIENT_POOL_MAX = 16


def _client_pool_key(api_key: str, base_url: str) -> Tuple[str, str]:
    normalized_url = (base_url or DEFAULT_LAW_API_URL).rstrip("/")
    digest = hashlib.sha256((api_key or "").strip().encode("utf-8")).hexdigest()
    return (normalized_url, digest)


def get_law_api_client(
    api_key: str = "",
    base_url: str = DEFAULT_LAW_API_URL,
    detail_ttl: int = 60 * 60 * 24,
    search_ttl: int = 60 * 60 * 6,
    resolve_ttl: int = 60 * 60 * 24,
) -> LawApiClient:
    """Return a shared, thread-safe LawApiClient so caches survive across HTTP requests."""
    pool_key = _client_pool_key(api_key, base_url)
    with _CLIENT_POOL_LOCK:
        client = _CLIENT_POOL.get(pool_key)
        if client is not None:
            _CLIENT_POOL.move_to_end(pool_key)
            return client
        client = LawApiClient(
            api_key=api_key,
            base_url=base_url,
            detail_ttl=detail_ttl,
            search_ttl=search_ttl,
            resolve_ttl=resolve_ttl,
        )
        _CLIENT_POOL[pool_key] = client
        while len(_CLIENT_POOL) > _CLIENT_POOL_MAX:
            _CLIENT_POOL.popitem(last=False)
        return client


def clear_client_pool() -> None:
    with _CLIENT_POOL_LOCK:
        _CLIENT_POOL.clear()


def pool_cache_summary() -> Dict[str, int]:
    with _CLIENT_POOL_LOCK:
        detail_entries = 0
        detail_hits = 0
        detail_misses = 0
        for client in _CLIENT_POOL.values():
            st = client.cache_stats()["detail"]
            detail_entries += st["entries"]
            detail_hits += st["hits"]
            detail_misses += st["misses"]
        return {
            "active_clients": len(_CLIENT_POOL),
            "detail_entries": detail_entries,
            "detail_hits": detail_hits,
            "detail_misses": detail_misses,
        }


def _normalize_title(title: str) -> str:
    return re.sub(r"\s+", "", title or "").replace("ㆍ", "·")


def _format_date(raw: str) -> str:
    raw = (raw or "").strip()
    if len(raw) == 8 and raw.isdigit():
        return f"{raw[:4]}-{raw[4:6]}-{raw[6:8]}"
    return raw

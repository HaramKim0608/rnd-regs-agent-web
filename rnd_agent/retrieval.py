"""Search, topic-based rule scoping, relevance scoring, and balanced evidence assembly."""
from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

from .config import env, runtime_limits
from .law_api import (
    LawApiClient,
    LawApiError,
    ResolvedDocId,
    format_unit_id,
    get_law_api_client,
)
from .rules import RANK_NAMES, RULE_SETS, RuleSet, get_rule_set, serialize_rule_sets


DISCLAIMER = "본 결과는 법률 자문이 아니라 검토 보조 자료입니다. 최종 판단 전 원문과 기관 지침을 확인하십시오."
RESULTS_MAX = 40
SUGGEST_MAX = 16
DETAIL_MAX = 8

_UNIT_ID_PATTERN = re.compile(r"^(JO|BP)(\d{1,5})(?:_(\d{1,3}))?$")

PARTICLES = (
    "에서는", "에서도", "으로는", "에게는",
    "에서", "으로", "에게", "한테", "까지", "부터", "조차", "마저",
    "와의", "과의",
    "을", "를", "은", "는", "과", "와", "의",
)

STOPWORDS = {
    "대해", "관련", "관해", "관하여", "경우", "에서", "으로", "에게",
    "있는", "있을", "있나요", "있는지", "있습니까", "있습니다",
    "하는", "하면", "하려면", "해야", "한다", "합니다", "되는", "된다",
    "어떻게", "무엇", "어떤", "어디서", "언제", "왜", "얼마", "몇",
    "대한", "이번", "이전", "이후", "그리고", "그래서", "해당", "여부",
    "필요", "필요한가요", "알려달라", "가능한지", "해야하는데",
}

SYNONYM_GROUPS: Tuple[Tuple[str, ...], ...] = (
    ("정출금", "정부지원연구개발비", "출연금", "정부출연금"),
    ("기관부담연구개발비", "기관부담금"),
    ("협약변경", "협약 변경", "협약의 변경", "협약을 변경"),
    ("사전승인", "사전 승인", "승인"),
    ("통보", "보고", "알림"),
    ("연구장비", "연구시설", "연구시설·장비"),
    ("동시수행", "동시 수행", "과제 수 제한"),
)

ISSUE_KEYWORDS = {
    "contract_change": ("협약 변경", "협약변경", "사전 승인", "통보", "연구개발과제협약", "중앙행정기관", "전문기관"),
    "budget": ("연구개발비", "정부지원연구개발비", "비목", "계상", "사용용도", "정산"),
    "institution": ("연구개발기관", "주관연구개발기관", "공동연구개발기관", "기관 변경", "이관"),
    "period": ("연구개발기간", "단계", "기간 변경", "협약 변경"),
    "personnel": ("연구책임자", "참여연구자", "인건비", "학생인건비"),
    "equipment": ("연구시설", "연구장비", "시설 장비", "등록", "관리"),
    "misconduct": ("제재처분", "연구부정행위", "부정청탁", "부패행위", "공익신고"),
    "research_note": ("연구노트", "전자연구노트", "기록", "보관"),
    "simultaneous": ("동시수행", "연구개발과제 수", "연구책임자", "참여연구자"),
}

_HIERARCHY_BONUS = {
    1: 4.0,
    2: 3.5,
    3: 3.0,
    4: 2.5,
    5: 1.5,
    6: 1.0,
}


@dataclass(frozen=True)
class ProvisionId:
    doc_type: str
    doc_id: str
    unit_id: Optional[str] = None

    @classmethod
    def parse(cls, value: str) -> "ProvisionId":
        parts = (value or "").strip().split(":")
        if len(parts) not in (2, 3):
            raise ValueError(
                "provision_id 형식은 law:260807:JO0011, law:260807:JO0011_02 또는 admrul:...:BP0001 입니다."
            )
        if parts[0] not in ("law", "admrul"):
            raise ValueError("doc_type은 law 또는 admrul이어야 합니다.")
        if not parts[1]:
            raise ValueError("doc_id가 비어 있습니다.")
        unit = parts[2] if len(parts) == 3 and parts[2] else None
        if unit is not None and not _UNIT_ID_PATTERN.match(unit):
            raise ValueError(f"유효하지 않은 unit_id 형식입니다: {unit}")
        return cls(parts[0], parts[1], unit)

    def __str__(self) -> str:
        if self.unit_id:
            return f"{self.doc_type}:{self.doc_id}:{self.unit_id}"
        return f"{self.doc_type}:{self.doc_id}"


def parse_unit_id(unit_id: Optional[str]) -> Optional[Tuple[str, int, int]]:
    if not unit_id:
        return None
    match = _UNIT_ID_PATTERN.match(unit_id)
    if not match:
        return None
    prefix, main_no, gaji_no = match.groups()
    return prefix, int(main_no), int(gaji_no) if gaji_no else 0


def _unit_label(unit_id: Optional[str]) -> str:
    parsed = parse_unit_id(unit_id)
    if not parsed:
        return unit_id or ""
    prefix, main_no, gaji_no = parsed
    if prefix == "JO":
        return f"제{main_no}조의{gaji_no}" if gaji_no else f"제{main_no}조"
    if prefix == "BP":
        return f"별표 {main_no}의{gaji_no}" if gaji_no else f"별표 {main_no}"
    return unit_id or ""


def strip_particle(word: str) -> str:
    for particle in PARTICLES:
        if word.endswith(particle) and len(word) - len(particle) >= 2:
            return word[: -len(particle)]
    return word


def extract_keywords(question: str, max_count: int = 10) -> List[str]:
    raw = re.findall(r"[가-힣A-Za-z0-9·ㆍ]{2,}", question or "")
    stripped = [strip_particle(token.strip()) for token in raw]
    keywords: List[str] = []
    seen = set()
    for token in stripped:
        if len(token) < 2 or token in STOPWORDS or token in seen:
            continue
        seen.add(token)
        keywords.append(token)
        if len(keywords) >= max_count:
            break
    return keywords


def infer_issue_keywords(question: str, max_count: int = 12) -> List[str]:
    text = question or ""
    candidates: List[str] = []

    def add_many(items: Iterable[str]) -> None:
        for item in items:
            if item not in candidates:
                candidates.append(item)

    if any(term in text for term in ("협약", "변경", "승인", "불승인", "이관", "목표", "기간")):
        add_many(ISSUE_KEYWORDS["contract_change"])
    if any(term in text for term in ("비용", "예산", "연구개발비", "비목", "정산", "집행", "인건비", "직접비", "간접비")):
        add_many(ISSUE_KEYWORDS["budget"])
    if any(term in text for term in ("기관", "주관", "공동", "이관", "위탁")):
        add_many(ISSUE_KEYWORDS["institution"])
    if any(term in text for term in ("기간", "연장", "단계", "종료")):
        add_many(ISSUE_KEYWORDS["period"])
    if any(term in text for term in ("책임자", "참여연구자", "인건비", "학생")):
        add_many(ISSUE_KEYWORDS["personnel"])
    if any(term in text for term in ("장비", "시설", "기자재")):
        add_many(ISSUE_KEYWORDS["equipment"])
    if any(term in text for term in ("부정", "제재", "환수", "신고", "청탁", "포상", "부패", "금품")):
        add_many(ISSUE_KEYWORDS["misconduct"])
    if any(term in text for term in ("연구노트", "실험노트", "전자연구노트")):
        add_many(ISSUE_KEYWORDS["research_note"])
    if any(term in text for term in ("동시수행", "동시 수행", "과제수", "과제 수", "3책5공")):
        add_many(ISSUE_KEYWORDS["simultaneous"])

    add_many(extract_keywords(text, max_count=8))
    return candidates[:max_count]


def build_search_terms(keywords: Iterable[str], max_terms: int = 20) -> List[Tuple[str, str]]:
    synonym_lookup: Dict[str, Tuple[str, ...]] = {}
    for group in SYNONYM_GROUPS:
        for term in group:
            synonym_lookup[term] = tuple(item for item in group if item != term)
    pairs: List[Tuple[str, str]] = []
    seen = set()
    for keyword in keywords:
        for term in (keyword, *synonym_lookup.get(keyword, ())):
            term = (term or "").strip()
            if len(term.replace(" ", "")) < 2 or term in seen:
                continue
            seen.add(term)
            pairs.append((term, keyword))
            if len(pairs) >= max_terms:
                return pairs
    return pairs


def select_rule_sets(
    question: str = "",
    keywords: Optional[Iterable[str]] = None,
    rule_set_ids: Optional[Iterable[str]] = None,
    include_sector_kt: bool = False,
    include_all: bool = False,
) -> List[RuleSet]:
    """Select applicable rule sets for the given question and keywords.

    - Always includes Tier 1 core laws (국가연구개발혁신법/시행령/시행규칙).
    - Includes Tier 2 / Supplementary rules when topic triggers match.
    - Includes Sector (국토교통) rules ONLY when sector triggers match or explicitly enabled.
    """
    if rule_set_ids:
        requested = {rid.strip() for rid in rule_set_ids if isinstance(rid, str) and rid.strip()}
        selected = [rule for rule in RULE_SETS if rule.id in requested]
        if selected:
            return sorted(selected, key=lambda r: (r.hierarchy_rank, r.id))

    if include_all:
        return list(RULE_SETS)

    combined = " ".join([question or "", *(keywords or [])])
    combined_compact = re.sub(r"\s+", "", combined).lower()

    def matches_any(triggers: Iterable[str]) -> bool:
        for trigger in triggers:
            t_compact = re.sub(r"\s+", "", trigger).lower()
            if t_compact and t_compact in combined_compact:
                return True
        return False

    selected: List[RuleSet] = []
    topic_matched_count = 0

    for rule in RULE_SETS:
        if rule.scope_policy == "always":
            selected.append(rule)
            continue
        if rule.scope_policy == "sector_kt":
            if include_sector_kt or matches_any(rule.scope_triggers) or matches_any(rule.queries):
                selected.append(rule)
                topic_matched_count += 1
            continue
        if rule.scope_policy == "topic":
            if matches_any(rule.scope_triggers) or matches_any(rule.queries):
                selected.append(rule)
                topic_matched_count += 1
            continue
        if rule.scope_policy == "default_or_topic":
            if matches_any(rule.scope_triggers) or matches_any(rule.queries):
                selected.append(rule)

    # For general questions without specific topic triggers, include 연구개발비 사용 기준 by default.
    funding_rule = get_rule_set("rnd_funding_standard")
    if funding_rule and funding_rule not in selected and topic_matched_count == 0:
        selected.append(funding_rule)

    selected.sort(key=lambda r: (r.hierarchy_rank, r.id))
    return selected


def make_snippet(content: str, query: str, size: int = 520) -> str:
    content = re.sub(r"\s+", " ", (content or "").strip())
    if not content:
        return ""
    index = content.find(query)
    if index < 0:
        for token in query.split():
            index = content.find(token)
            if index >= 0:
                break
    if index < 0:
        return content[:size] + ("..." if len(content) > size else "")
    start = max(0, index - size // 3)
    end = min(len(content), start + size)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(content) else ""
    return prefix + content[start:end] + suffix


def _tokens_for(query: str) -> List[str]:
    tokens = [token for token in (query or "").split() if len(token) >= 2]
    return tokens if len(tokens) >= 2 else [query]


def _match_signals(title: str, content: str, query: str) -> Tuple[bool, bool, int]:
    """Return (matched, title_matched, occurrence_count)."""
    tokens = _tokens_for(query)
    if not all((token in title) or (token in content) for token in tokens):
        return False, False, 0
    title_matched = all(token in title for token in tokens) or (query in title)
    occurrences = sum(title.count(token) * 2 + content.count(token) for token in tokens)
    return True, title_matched, min(occurrences, 10)


def _hierarchy_bucket(rank: int) -> str:
    if rank == 1:
        return "law"
    if rank in (2, 3):
        return "decree_rule"
    if rank == 4:
        return "admin_rule"
    return "supplementary"


def _compute_relevance_score(item: dict) -> float:
    matched_kw_count = len(item.get("matched_keywords", []))
    title_hits = int(item.get("title_match_count", 0))
    term_hits = int(item.get("term_hit_count", 1))
    rank = int(item.get("hierarchy_rank", 4))
    bonus = _HIERARCHY_BONUS.get(rank, 1.0)
    score = (
        matched_kw_count * 10.0
        + min(title_hits, 4) * 12.0
        + min(term_hits, 8) * 1.5
        + bonus
    )
    return round(score, 2)


def select_balanced_candidates(candidates: List[dict], limit: int) -> List[dict]:
    """Stratified selection ensuring lower tiers (시행령/시행규칙/행정규칙) are not
    crowded out by Rank-1 statute articles while still presenting final items in
    legal hierarchy order.
    """
    if not candidates or limit <= 0:
        return []

    scored: List[dict] = []
    for item in candidates:
        enriched = dict(item)
        enriched["relevance_score"] = _compute_relevance_score(enriched)
        scored.append(enriched)

    if limit >= 14:
        quotas = {"law": 3, "decree_rule": 4, "admin_rule": 4, "supplementary": 2}
    else:
        quotas = {"law": 2, "decree_rule": 2, "admin_rule": 2, "supplementary": 1}

    buckets: Dict[str, List[dict]] = {key: [] for key in quotas}
    for item in scored:
        buckets[_hierarchy_bucket(item["hierarchy_rank"])].append(item)

    for bucket_items in buckets.values():
        bucket_items.sort(key=lambda x: (-x["relevance_score"], x["hierarchy_rank"], x["provision_id"]))

    chosen: List[dict] = []
    chosen_ids = set()

    for bucket_name in ("law", "decree_rule", "admin_rule", "supplementary"):
        quota = quotas[bucket_name]
        for item in buckets[bucket_name][:quota]:
            if len(chosen) >= limit:
                break
            if item["provision_id"] not in chosen_ids:
                chosen.append(item)
                chosen_ids.add(item["provision_id"])

    remaining = sorted(
        (item for item in scored if item["provision_id"] not in chosen_ids),
        key=lambda x: (-x["relevance_score"], x["hierarchy_rank"], x["provision_id"]),
    )
    for item in remaining:
        if len(chosen) >= limit:
            break
        chosen.append(item)
        chosen_ids.add(item["provision_id"])

    chosen.sort(key=lambda x: (x["hierarchy_rank"], -x["relevance_score"], x["provision_id"]))
    return chosen


class RegulationRetriever:
    def __init__(self, law_api_key: str = "", client: Optional[LawApiClient] = None) -> None:
        settings = env()
        limits = runtime_limits()
        self.law_api_key = (law_api_key or settings["LAW_API_KEY"]).strip()
        self.max_workers = limits["max_fetch_workers"]
        if client is not None:
            self.client = client
        else:
            self.client = get_law_api_client(
                api_key=self.law_api_key,
                base_url=settings["LAW_API_URL"],
                detail_ttl=limits["detail_cache_ttl"],
                search_ttl=limits["search_cache_ttl"],
                resolve_ttl=limits["resolve_cache_ttl"],
            )

    @staticmethod
    def list_rule_sets() -> List[dict]:
        return serialize_rule_sets()

    def _resolve(self, rule: RuleSet) -> ResolvedDocId:
        return self.client.resolve_latest_doc_id(rule.title, rule.api_target, rule.api_doc_id)

    def _load_detail(self, rule: RuleSet, resolved: ResolvedDocId) -> dict:
        if rule.api_target == "law":
            return self.client.get_law_detail(resolved.doc_id)
        return self.client.get_admin_rule_detail(resolved.doc_id)

    def _fetch_single_rule(self, rule: RuleSet) -> Tuple[RuleSet, Optional[ResolvedDocId], Optional[dict], Optional[dict]]:
        try:
            resolved = self._resolve(rule)
            detail = self._load_detail(rule, resolved)
            return rule, resolved, detail, None
        except LawApiError as exc:
            return rule, None, None, {"rule_set_id": rule.id, "code": exc.code, "message": exc.message}

    def _load_rules_parallel(
        self, rules: List[RuleSet]
    ) -> Tuple[List[Tuple[RuleSet, ResolvedDocId, dict]], List[dict]]:
        if not rules:
            return [], []
        if not self.law_api_key:
            return [], [{
                "rule_set_id": rules[0].id,
                "code": "auth_failed",
                "message": "LAW_API_KEY 또는 화면의 OC 키가 필요합니다.",
            }]

        results_by_id: Dict[str, Tuple[RuleSet, Optional[ResolvedDocId], Optional[dict], Optional[dict]]] = {}
        worker_count = min(self.max_workers, max(1, len(rules)))
        if worker_count == 1:
            for rule in rules:
                results_by_id[rule.id] = self._fetch_single_rule(rule)
        else:
            with ThreadPoolExecutor(max_workers=worker_count) as executor:
                future_map = {executor.submit(self._fetch_single_rule, rule): rule.id for rule in rules}
                for future in as_completed(future_map):
                    rule_id = future_map[future]
                    results_by_id[rule_id] = future.result()

        loaded: List[Tuple[RuleSet, ResolvedDocId, dict]] = []
        errors: List[dict] = []
        auth_error_added = False
        for rule in rules:
            _, resolved, detail, error = results_by_id[rule.id]
            if error is not None:
                if error.get("code") == "auth_failed":
                    if not auth_error_added:
                        errors.append(error)
                        auth_error_added = True
                else:
                    errors.append(error)
                continue
            if resolved is not None and detail is not None:
                loaded.append((rule, resolved, detail))
        return loaded, errors

    def _scan_loaded_rules(
        self,
        loaded: List[Tuple[RuleSet, ResolvedDocId, dict]],
        query: str,
    ) -> List[dict]:
        matches: List[dict] = []
        for rule, resolved, detail in loaded:
            if rule.unit_types in ("article", "both"):
                for article in detail.get("articles", []):
                    title = (article.get("조문제목") or "").strip()
                    content = (article.get("조문내용") or "").strip()
                    no = (article.get("조문번호") or "").strip()
                    gaji = (article.get("조문가지번호") or "").strip()
                    if not no.isdigit():
                        continue
                    ok, title_hit, occ = _match_signals(title, content, query)
                    if ok:
                        unit_id = format_unit_id("JO", no, gaji)
                        item = self._match(rule, resolved, unit_id, "article", title, content, query)
                        item["title_match_count"] = 1 if title_hit else 0
                        item["term_hit_count"] = occ
                        matches.append(item)
            if rule.unit_types in ("annex", "both"):
                for annex in detail.get("annexes", []):
                    title = (annex.get("별표제목") or "").strip()
                    content = (annex.get("별표내용") or "").strip()
                    no = (annex.get("별표번호") or "").strip()
                    gaji = (annex.get("별표가지번호") or "").strip()
                    if not no.isdigit():
                        continue
                    ok, title_hit, occ = _match_signals(title, content, query)
                    if ok:
                        unit_id = format_unit_id("BP", no, gaji)
                        item = self._match(rule, resolved, unit_id, "annex", title, content, query)
                        item["title_match_count"] = 1 if title_hit else 0
                        item["term_hit_count"] = occ
                        matches.append(item)
        return matches

    def search_provision(
        self,
        query: str,
        rule_set_ids: Optional[List[str]] = None,
        include_all: bool = True,
    ) -> dict:
        started = time.perf_counter()
        query = (query or "").strip()
        if len(query.replace(" ", "")) < 2:
            return {
                "query": query,
                "total": 0,
                "returned": 0,
                "results": [],
                "errors": [{"code": "invalid_query", "message": "검색어는 2자 이상이어야 합니다."}],
                "disclaimer": DISCLAIMER,
            }

        target_rules = select_rule_sets(
            question=query,
            keywords=[query],
            rule_set_ids=rule_set_ids,
            include_all=include_all,
        )
        loaded, errors = self._load_rules_parallel(target_rules)
        results = self._scan_loaded_rules(loaded, query)
        for item in results:
            item["matched_keywords"] = [query]
            item["relevance_score"] = _compute_relevance_score(item)

        results.sort(key=lambda item: (-item["relevance_score"], item["hierarchy_rank"], item["provision_id"]))
        limited = results[:RESULTS_MAX]
        response = {
            "query": query,
            "total": len(results),
            "returned": len(limited),
            "truncated": len(results) > len(limited),
            "searched_rule_sets": [{"id": r.id, "title": r.title, "tier": r.tier} for r in target_rules],
            "results": limited,
            "elapsed_ms": int((time.perf_counter() - started) * 1000),
            "disclaimer": DISCLAIMER,
        }
        if errors:
            response["errors"] = errors
        return response

    def suggest_review_sources(
        self,
        question: str,
        keywords: Optional[List[str]] = None,
        rule_set_ids: Optional[List[str]] = None,
        include_sector_kt: bool = False,
        include_all_rules: bool = False,
    ) -> dict:
        started = time.perf_counter()
        used = [kw.strip() for kw in (keywords or []) if isinstance(kw, str) and len(kw.strip()) >= 2]
        keyword_source = "client" if used else "inferred"
        if not used:
            used = infer_issue_keywords(question)

        selected_rules = select_rule_sets(
            question=question,
            keywords=used,
            rule_set_ids=rule_set_ids,
            include_sector_kt=include_sector_kt,
            include_all=include_all_rules,
        )
        loaded, errors = self._load_rules_parallel(selected_rules)

        all_matches: Dict[str, dict] = {}
        for term, origin in build_search_terms(used):
            for match in self._scan_loaded_rules(loaded, term):
                existing = all_matches.get(match["provision_id"])
                if existing:
                    if origin not in existing["matched_keywords"]:
                        existing["matched_keywords"].append(origin)
                    existing["title_match_count"] += match.get("title_match_count", 0)
                    existing["term_hit_count"] += match.get("term_hit_count", 1)
                else:
                    all_matches[match["provision_id"]] = {
                        **match,
                        "matched_keywords": [origin],
                    }

        candidates_raw = list(all_matches.values())
        returned = select_balanced_candidates(candidates_raw, SUGGEST_MAX)

        response = {
            "question": question,
            "keywords": used,
            "keyword_source": keyword_source,
            "total": len(candidates_raw),
            "returned": len(returned),
            "truncated": len(candidates_raw) > len(returned),
            "selected_rule_sets": [
                {
                    "id": r.id,
                    "title": r.title,
                    "tier": r.tier,
                    "rank_name": RANK_NAMES.get(r.hierarchy_rank, "기타"),
                }
                for r in selected_rules
            ],
            "recommended_review_order": self._review_order(returned, selected_rules),
            "candidates": returned,
            "offline_source_hints": serialize_rule_sets(selected_rules),
            "elapsed_ms": int((time.perf_counter() - started) * 1000),
            "cache_stats": self.client.cache_stats(),
            "disclaimer": DISCLAIMER,
        }
        if errors:
            response["errors"] = errors[:20]
        if not self.law_api_key:
            response["note"] = "국가법령정보센터 OC 키가 없어 원문 검색을 수행하지 못했습니다. LAW_API_KEY를 설정하거나 화면의 OC 키를 입력하십시오."
        elif any(error.get("code") == "auth_failed" for error in errors):
            response["note"] = "국가법령정보센터가 원문 조회를 거부했습니다. OPEN API 신청내역에서 법령·행정규칙의 목록 조회와 본문 조회가 모두 승인됐는지 확인하십시오."
        return response

    def get_provision_detail(self, provision_id: str) -> dict:
        try:
            pid = ProvisionId.parse(provision_id)
        except ValueError as exc:
            return {"errors": [{"code": "invalid_provision_id", "message": str(exc)}], "disclaimer": DISCLAIMER}

        rule = next((item for item in RULE_SETS if item.api_doc_id == pid.doc_id and item.api_target == pid.doc_type), None)
        if rule is None:
            for item in RULE_SETS:
                if item.api_target != pid.doc_type:
                    continue
                try:
                    resolved = self._resolve(item)
                except LawApiError:
                    continue
                if resolved.doc_id == pid.doc_id:
                    rule = item
                    break
        if rule is None:
            return {"errors": [{"code": "not_found", "message": "manifest에서 문서를 찾지 못했습니다."}], "disclaimer": DISCLAIMER}

        try:
            resolved = self._resolve(rule)
            detail = self._load_detail(rule, resolved)
        except LawApiError as exc:
            return {"errors": [{"code": exc.code, "message": exc.message}], "disclaimer": DISCLAIMER}

        effective_date = detail.get("effective_date") or resolved.effective_date or rule.effective_date

        if not pid.unit_id:
            return {
                "provision_id": str(pid),
                "document_title": rule.title,
                "effective_date": effective_date,
                "source_url": rule.source_url,
                "article_count": len(detail.get("articles", [])),
                "annex_count": len(detail.get("annexes", [])),
                "disclaimer": DISCLAIMER,
            }

        parsed_unit = parse_unit_id(pid.unit_id)
        if parsed_unit is None:
            return {"errors": [{"code": "invalid_provision_id", "message": f"지원하지 않는 unit_id: {pid.unit_id}"}], "disclaimer": DISCLAIMER}
        prefix, target_no, target_gaji = parsed_unit

        if prefix == "JO":
            for article in detail.get("articles", []):
                no = (article.get("조문번호") or "").strip()
                gaji = (article.get("조문가지번호") or "").strip()
                art_gaji = int(gaji) if gaji.isdigit() else 0
                if no.isdigit() and int(no) == target_no and art_gaji == target_gaji:
                    return {
                        "provision_id": str(pid),
                        "document_title": rule.title,
                        "document_source_url": rule.source_url,
                        "hierarchy_rank": rule.hierarchy_rank,
                        "rank_name": RANK_NAMES.get(rule.hierarchy_rank, "기타"),
                        "unit_type": "article",
                        "unit_label": _unit_label(pid.unit_id),
                        "title": (article.get("조문제목") or "").strip(),
                        "content": (article.get("조문내용") or "").strip(),
                        "article_structure": article.get("structured"),
                        "effective_date": effective_date,
                        "warnings": list(rule.known_limitations),
                        "disclaimer": DISCLAIMER,
                    }
        if prefix == "BP":
            for annex in detail.get("annexes", []):
                no = (annex.get("별표번호") or "").strip()
                gaji = (annex.get("별표가지번호") or "").strip()
                annex_gaji = int(gaji) if gaji.isdigit() else 0
                if no.isdigit() and int(no) == target_no and annex_gaji == target_gaji:
                    return {
                        "provision_id": str(pid),
                        "document_title": rule.title,
                        "document_source_url": rule.source_url,
                        "hierarchy_rank": rule.hierarchy_rank,
                        "rank_name": RANK_NAMES.get(rule.hierarchy_rank, "기타"),
                        "unit_type": "annex",
                        "unit_label": _unit_label(pid.unit_id),
                        "title": (annex.get("별표제목") or "").strip(),
                        "content": (annex.get("별표내용") or "").strip(),
                        "attached_file_url": annex.get("별표서식파일링크") or None,
                        "effective_date": effective_date,
                        "warnings": list(rule.known_limitations),
                        "disclaimer": DISCLAIMER,
                    }
        return {"errors": [{"code": "not_found", "message": f"{provision_id} 원문을 찾지 못했습니다."}], "disclaimer": DISCLAIMER}

    def collect_evidence(
        self,
        question: str,
        keywords: Optional[List[str]] = None,
        max_items: int = DETAIL_MAX,
        rule_set_ids: Optional[List[str]] = None,
        include_sector_kt: bool = False,
        include_all_rules: bool = False,
    ) -> dict:
        suggested = self.suggest_review_sources(
            question,
            keywords,
            rule_set_ids=rule_set_ids,
            include_sector_kt=include_sector_kt,
            include_all_rules=include_all_rules,
        )
        balanced_top = select_balanced_candidates(suggested.get("candidates", []), max_items)
        details: List[dict] = []
        detail_errors: List[dict] = []
        for candidate in balanced_top:
            detail = self.get_provision_detail(candidate["provision_id"])
            if detail.get("errors"):
                detail_errors.append({"provision_id": candidate["provision_id"], "errors": detail["errors"]})
                continue
            details.append({
                **detail,
                "matched_keywords": candidate.get("matched_keywords", []),
                "relevance_score": candidate.get("relevance_score", 0.0),
                "snippet": candidate.get("snippet", ""),
            })
        return {"suggested": suggested, "details": details, "detail_errors": detail_errors}

    @staticmethod
    def _match(
        rule: RuleSet,
        resolved: ResolvedDocId,
        unit_id: str,
        unit_type: str,
        title: str,
        content: str,
        query: str,
    ) -> dict:
        doc_id = resolved.doc_id or rule.api_doc_id
        return {
            "rule_set_id": rule.id,
            "document_title": rule.title,
            "hierarchy_rank": rule.hierarchy_rank,
            "rank_name": RANK_NAMES.get(rule.hierarchy_rank, "기타"),
            "unit_type": unit_type,
            "unit_id": unit_id,
            "unit_label": _unit_label(unit_id),
            "title": title,
            "snippet": make_snippet(content, query),
            "provision_id": f"{rule.api_target}:{doc_id}:{unit_id}",
            "source_url": rule.source_url,
            "effective_date": resolved.effective_date or rule.effective_date,
            "warnings": list(rule.known_limitations),
        }

    @staticmethod
    def _review_order(candidates: List[dict], selected_rules: List[RuleSet]) -> List[dict]:
        seen = set()
        order: List[dict] = []
        for item in candidates:
            key = item["document_title"]
            if key in seen:
                continue
            seen.add(key)
            order.append({
                "rank": item["hierarchy_rank"],
                "rank_name": item["rank_name"],
                "document": item["document_title"],
            })
        if order:
            return order
        return [
            {
                "rank": rule.hierarchy_rank,
                "rank_name": RANK_NAMES.get(rule.hierarchy_rank, "기타"),
                "document": rule.title,
            }
            for rule in selected_rules[:8]
        ]

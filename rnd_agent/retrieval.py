"""Search and evidence assembly for regulation review."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

from .config import env
from .law_api import LawApiClient, LawApiError, ResolvedDocId
from .rules import RANK_NAMES, RULE_SETS, RuleSet, get_rule_set, serialize_rule_sets


DISCLAIMER = "본 결과는 법률 자문이 아니라 검토 보조 자료입니다. 최종 판단 전 원문과 기관 지침을 확인하십시오."
RESULTS_MAX = 36
SUGGEST_MAX = 14
DETAIL_MAX = 7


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
)

ISSUE_KEYWORDS = {
    "contract_change": ("협약 변경", "협약변경", "사전 승인", "통보", "연구개발과제협약", "중앙행정기관", "전문기관"),
    "budget": ("연구개발비", "정부지원연구개발비", "비목", "계상", "사용용도", "정산"),
    "institution": ("연구개발기관", "주관연구개발기관", "공동연구개발기관", "기관 변경", "이관"),
    "period": ("연구개발기간", "단계", "기간 변경", "협약 변경"),
    "personnel": ("연구책임자", "참여연구자", "인건비", "학생인건비"),
    "equipment": ("연구시설", "연구장비", "시설 장비", "등록", "관리"),
    "misconduct": ("제재처분", "연구부정행위", "부정청탁", "부패행위", "공익신고"),
}


@dataclass(frozen=True)
class ProvisionId:
    doc_type: str
    doc_id: str
    unit_id: Optional[str] = None

    @classmethod
    def parse(cls, value: str) -> "ProvisionId":
        parts = (value or "").split(":")
        if len(parts) not in (2, 3):
            raise ValueError("provision_id 형식은 law:260807:JO0011 또는 admrul:...:BP0001 입니다.")
        if parts[0] not in ("law", "admrul"):
            raise ValueError("doc_type은 law 또는 admrul이어야 합니다.")
        unit = parts[2] if len(parts) == 3 else None
        return cls(parts[0], parts[1], unit)

    def __str__(self) -> str:
        if self.unit_id:
            return f"{self.doc_type}:{self.doc_id}:{self.unit_id}"
        return f"{self.doc_type}:{self.doc_id}"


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
    if any(term in text for term in ("비용", "예산", "연구개발비", "비목", "정산", "집행")):
        add_many(ISSUE_KEYWORDS["budget"])
    if any(term in text for term in ("기관", "주관", "공동", "이관", "위탁")):
        add_many(ISSUE_KEYWORDS["institution"])
    if any(term in text for term in ("기간", "연장", "단계", "종료")):
        add_many(ISSUE_KEYWORDS["period"])
    if any(term in text for term in ("책임자", "참여연구자", "인건비", "학생")):
        add_many(ISSUE_KEYWORDS["personnel"])
    if any(term in text for term in ("장비", "시설", "기자재")):
        add_many(ISSUE_KEYWORDS["equipment"])
    if any(term in text for term in ("부정", "제재", "환수", "신고", "청탁", "포상")):
        add_many(ISSUE_KEYWORDS["misconduct"])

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


def _matches(title: str, content: str, query: str) -> bool:
    tokens = _tokens_for(query)
    return all((token in title) or (token in content) for token in tokens)


def _unit_label(unit_id: Optional[str]) -> str:
    if not unit_id:
        return ""
    if unit_id.startswith("JO") and unit_id[2:].isdigit():
        return f"제{int(unit_id[2:])}조"
    if unit_id.startswith("BP") and unit_id[2:].isdigit():
        return f"별표 {int(unit_id[2:])}"
    return unit_id


class RegulationRetriever:
    def __init__(self, law_api_key: str = "") -> None:
        settings = env()
        self.law_api_key = law_api_key or settings["LAW_API_KEY"]
        self.client = LawApiClient(self.law_api_key, settings["LAW_API_URL"])

    @staticmethod
    def list_rule_sets() -> list[dict]:
        return serialize_rule_sets()

    def _resolve(self, rule: RuleSet) -> ResolvedDocId:
        return self.client.resolve_latest_doc_id(rule.title, rule.api_target, rule.api_doc_id)

    def _load_detail(self, rule: RuleSet, resolved: ResolvedDocId) -> dict:
        if rule.api_target == "law":
            return self.client.get_law_detail(resolved.doc_id)
        return self.client.get_admin_rule_detail(resolved.doc_id)

    def search_provision(self, query: str) -> dict:
        query = (query or "").strip()
        if len(query.replace(" ", "")) < 2:
            return {
                "query": query,
                "total": 0,
                "results": [],
                "errors": [{"code": "invalid_query", "message": "검색어는 2자 이상이어야 합니다."}],
                "disclaimer": DISCLAIMER,
            }

        results: List[dict] = []
        errors: List[dict] = []
        for rule in RULE_SETS:
            try:
                resolved = self._resolve(rule)
                detail = self._load_detail(rule, resolved)
            except LawApiError as exc:
                errors.append({"rule_set_id": rule.id, "code": exc.code, "message": exc.message})
                continue
            if rule.unit_types in ("article", "both"):
                for article in detail.get("articles", []):
                    title = (article.get("조문제목") or "").strip()
                    content = (article.get("조문내용") or "").strip()
                    no = (article.get("조문번호") or "").strip()
                    if no.isdigit() and _matches(title, content, query):
                        results.append(self._match(rule, resolved, f"JO{int(no):04d}", "article", title, content, query))
            if rule.unit_types in ("annex", "both"):
                for annex in detail.get("annexes", []):
                    title = (annex.get("별표제목") or "").strip()
                    content = (annex.get("별표내용") or "").strip()
                    no = (annex.get("별표번호") or "").strip()
                    if no.isdigit() and _matches(title, content, query):
                        results.append(self._match(rule, resolved, f"BP{int(no):04d}", "annex", title, content, query))

        results.sort(key=lambda item: (item["hierarchy_rank"], item["provision_id"]))
        limited = results[:RESULTS_MAX]
        response = {
            "query": query,
            "total": len(results),
            "returned": len(limited),
            "truncated": len(results) > len(limited),
            "results": limited,
            "disclaimer": DISCLAIMER,
        }
        if errors:
            response["errors"] = errors
        return response

    def suggest_review_sources(self, question: str, keywords: Optional[List[str]] = None) -> dict:
        used = [kw.strip() for kw in (keywords or []) if isinstance(kw, str) and len(kw.strip()) >= 2]
        keyword_source = "client" if used else "inferred"
        if not used:
            used = infer_issue_keywords(question)
        all_matches: Dict[str, dict] = {}
        errors: List[dict] = []
        for term, origin in build_search_terms(used):
            response = self.search_provision(term)
            for error in response.get("errors", []):
                if error.get("code") == "auth_failed":
                    if not any(item.get("code") == "auth_failed" for item in errors):
                        errors.append({**error, "keyword": origin})
                    continue
                errors.append({**error, "keyword": origin})
            for match in response.get("results", []):
                existing = all_matches.get(match["provision_id"])
                if existing:
                    if origin not in existing["matched_keywords"]:
                        existing["matched_keywords"].append(origin)
                else:
                    all_matches[match["provision_id"]] = {**match, "matched_keywords": [origin]}

        candidates = sorted(all_matches.values(), key=lambda item: (item["hierarchy_rank"], -len(item["matched_keywords"]), item["provision_id"]))
        returned = candidates[:SUGGEST_MAX]
        response = {
            "question": question,
            "keywords": used,
            "keyword_source": keyword_source,
            "total": len(candidates),
            "returned": len(returned),
            "truncated": len(candidates) > len(returned),
            "recommended_review_order": self._review_order(candidates, used),
            "candidates": returned,
            "offline_source_hints": self._offline_source_hints(question, used),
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
            # Resolved latest IDs can differ from the manifest; find by attempting resolution.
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

        if not pid.unit_id:
            return {
                "provision_id": str(pid),
                "document_title": rule.title,
                "effective_date": detail.get("effective_date") or resolved.effective_date or rule.effective_date,
                "source_url": rule.source_url,
                "article_count": len(detail.get("articles", [])),
                "annex_count": len(detail.get("annexes", [])),
                "disclaimer": DISCLAIMER,
            }
        if pid.unit_id.startswith("JO"):
            target = int(pid.unit_id[2:])
            for article in detail.get("articles", []):
                no = (article.get("조문번호") or "").strip()
                if no.isdigit() and int(no) == target:
                    return {
                        "provision_id": str(pid),
                        "document_title": rule.title,
                        "document_source_url": rule.source_url,
                        "unit_type": "article",
                        "unit_label": _unit_label(pid.unit_id),
                        "title": (article.get("조문제목") or "").strip(),
                        "content": (article.get("조문내용") or "").strip(),
                        "article_structure": article.get("structured"),
                        "effective_date": detail.get("effective_date") or resolved.effective_date or rule.effective_date,
                        "warnings": list(rule.known_limitations),
                        "disclaimer": DISCLAIMER,
                    }
        if pid.unit_id.startswith("BP"):
            target = int(pid.unit_id[2:])
            for annex in detail.get("annexes", []):
                no = (annex.get("별표번호") or "").strip()
                if no.isdigit() and int(no) == target:
                    return {
                        "provision_id": str(pid),
                        "document_title": rule.title,
                        "document_source_url": rule.source_url,
                        "unit_type": "annex",
                        "unit_label": _unit_label(pid.unit_id),
                        "title": (annex.get("별표제목") or "").strip(),
                        "content": (annex.get("별표내용") or "").strip(),
                        "attached_file_url": annex.get("별표서식파일링크") or None,
                        "effective_date": detail.get("effective_date") or resolved.effective_date or rule.effective_date,
                        "warnings": list(rule.known_limitations),
                        "disclaimer": DISCLAIMER,
                    }
        return {"errors": [{"code": "not_found", "message": f"{provision_id} 원문을 찾지 못했습니다."}], "disclaimer": DISCLAIMER}

    def collect_evidence(self, question: str, keywords: Optional[List[str]] = None, max_items: int = DETAIL_MAX) -> dict:
        suggested = self.suggest_review_sources(question, keywords)
        details: List[dict] = []
        detail_errors: List[dict] = []
        for candidate in suggested.get("candidates", [])[:max_items]:
            detail = self.get_provision_detail(candidate["provision_id"])
            if detail.get("errors"):
                detail_errors.append({"provision_id": candidate["provision_id"], "errors": detail["errors"]})
                continue
            details.append({**detail, "matched_keywords": candidate.get("matched_keywords", []), "snippet": candidate.get("snippet", "")})
        return {"suggested": suggested, "details": details, "detail_errors": detail_errors}

    @staticmethod
    def _match(rule: RuleSet, resolved: ResolvedDocId, unit_id: str, unit_type: str, title: str, content: str, query: str) -> dict:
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
    def _review_order(candidates: List[dict], keywords: List[str]) -> List[dict]:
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
        hints = RegulationRetriever._offline_source_hints("", keywords)
        return [
            {"rank": hint["hierarchy_rank"], "rank_name": RANK_NAMES.get(hint["hierarchy_rank"], "기타"), "document": hint["title"]}
            for hint in hints[:6]
        ]

    @staticmethod
    def _offline_source_hints(question: str, keywords: List[str]) -> List[dict]:
        text = " ".join([question or "", *keywords])
        selected: List[RuleSet] = []

        def add(rule_id: str) -> None:
            rule = get_rule_set(rule_id)
            if rule and rule not in selected:
                selected.append(rule)

        for rule_id in ("innovation_act", "innovation_decree", "innovation_rule"):
            add(rule_id)
        if any(term in text for term in ("연구개발비", "비목", "정산", "인건비", "정부지원연구개발비", "예산", "비용")):
            add("rnd_funding_standard")
        if any(term in text for term in ("장비", "시설", "기자재")):
            add("facility_equipment_standard")
        if any(term in text for term in ("연구노트", "실험노트")):
            add("research_note_guideline")
        if any(term in text for term in ("동시수행", "동시 수행", "과제수 제한", "과제 수 제한")):
            add("simultaneous_research_limit")
        if any(term in text for term in ("국토", "국토교통")):
            add("sector_kt_act")
            add("sector_kt_decree")
            add("kt_rnd_operations")
        if any(term in text for term in ("부정", "청탁", "부패", "신고", "포상", "금품")):
            for rule_id in ("anti_corruption_act", "improper_solicitation_act", "public_interest_whistleblower_act"):
                add(rule_id)
        selected.sort(key=lambda rule: (rule.hierarchy_rank, rule.id))
        return serialize_rule_sets(selected)

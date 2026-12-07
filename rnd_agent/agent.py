"""Decision-support agent for National R&D regulation questions."""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

import requests

from .config import env, public_status
from .law_api import pool_cache_summary
from .prompts import SYSTEM_PROMPT, build_user_prompt
from .retrieval import DISCLAIMER, RegulationRetriever, infer_issue_keywords
from .rules import RULE_SET_COUNT


class ReviewAgent:
    def __init__(self, settings_override: Optional[Dict[str, str]] = None) -> None:
        self._settings_override = settings_override

    def _settings(self) -> Dict[str, str]:
        if self._settings_override is not None:
            return dict(self._settings_override)
        return env()

    def health(self) -> dict:
        return {
            "status": "ok",
            "service": "rnd-regs-agent-web",
            "version": "0.2",
            "rule_count": RULE_SET_COUNT,
            "cache": pool_cache_summary(),
            **public_status(),
        }

    def analyze(self, payload: dict) -> dict:
        question = (payload.get("question") or "").strip()
        if len(question) < 5:
            return {
                "ok": False,
                "errors": [{"code": "invalid_question", "message": "검토할 상황을 조금 더 구체적으로 입력하십시오."}],
            }

        law_api_key = (payload.get("lawApiKey") or "").strip()
        raw_keywords = payload.get("keywords") or []
        keywords = [item.strip() for item in raw_keywords if isinstance(item, str) and item.strip()]
        if not keywords:
            keywords = infer_issue_keywords(question)

        include_sector_kt = bool(payload.get("includeSectorKt", False))
        include_all_rules = bool(payload.get("includeAllRules", False))
        raw_rule_ids = payload.get("ruleSetIds")
        rule_set_ids = [r.strip() for r in raw_rule_ids if isinstance(r, str) and r.strip()] if isinstance(raw_rule_ids, list) else None

        retriever = RegulationRetriever(law_api_key=law_api_key)
        evidence_bundle = retriever.collect_evidence(
            question,
            keywords,
            rule_set_ids=rule_set_ids,
            include_sector_kt=include_sector_kt,
            include_all_rules=include_all_rules,
        )
        heuristic = self._heuristic_review(question, keywords, evidence_bundle)

        settings = self._settings()
        ai_result = None
        ai_error = None
        if settings.get("OPENAI_API_KEY") and evidence_bundle.get("details"):
            try:
                ai_result = self._call_openai(question, keywords, evidence_bundle, settings)
            except Exception as exc:  # keep service usable if the model endpoint is unavailable
                ai_error = {"code": "ai_call_failed", "message": type(exc).__name__}

        result = ai_result or heuristic
        return {
            "ok": True,
            "question": question,
            "keywords": keywords,
            "used_ai": bool(ai_result),
            "ai_error": ai_error,
            "result": result,
            "retrieval": evidence_bundle,
            "service_status": public_status(),
        }

    def search(
        self,
        query: str,
        law_api_key: str = "",
        rule_set_ids: Optional[List[str]] = None,
        include_all: bool = True,
    ) -> dict:
        return RegulationRetriever(law_api_key=law_api_key).search_provision(
            query,
            rule_set_ids=rule_set_ids,
            include_all=include_all,
        )

    def get_provision(self, provision_id: str, law_api_key: str = "") -> dict:
        return RegulationRetriever(law_api_key=law_api_key).get_provision_detail(provision_id)

    def _call_openai(self, question: str, keywords: List[str], bundle: dict, settings: Dict[str, str]) -> dict:
        prompt = build_user_prompt(question, keywords, bundle.get("details", []), bundle.get("suggested", {}))
        response = requests.post(
            "https://api.openai.com/v1/responses",
            headers={
                "Authorization": f"Bearer {settings['OPENAI_API_KEY']}",
                "Content-Type": "application/json",
            },
            json={
                "model": settings.get("OPENAI_MODEL") or "gpt-5.5",
                "input": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
                "max_output_tokens": 2200,
            },
            timeout=60,
        )
        if response.status_code >= 400:
            raise RuntimeError(f"OpenAI HTTP {response.status_code}")
        text = _extract_response_text(response.json())
        parsed = _parse_json_object(text)
        if parsed is None:
            return {
                "summary": "AI 응답을 JSON으로 해석하지 못했습니다.",
                "decision": {"label": "추가 확인 필요", "confidence": "낮음", "rationale": text[:1200]},
                "reviewed_rules": [],
                "evidence": [],
                "hierarchy_review": "AI 응답 원문 확인 필요",
                "gaps": ["AI 응답 형식 오류"],
                "recommended_actions": ["근거 조문 원문을 직접 확인하십시오."],
                "flow": [],
                "disclaimer": DISCLAIMER,
            }
        parsed.setdefault("disclaimer", DISCLAIMER)
        return parsed

    @staticmethod
    def _heuristic_review(question: str, keywords: List[str], bundle: dict) -> dict:
        details = bundle.get("details", [])
        suggested = bundle.get("suggested", {})
        if not details:
            hints = suggested.get("offline_source_hints", [])
            return {
                "summary": "원문 조회가 수행되지 않아 결론을 단정할 수 없습니다.",
                "decision": {
                    "label": "원문 조회 필요",
                    "confidence": "낮음",
                    "rationale": suggested.get("note") or "국가법령정보센터 원문 조문을 가져온 뒤 승인/불승인 요건을 판단해야 합니다.",
                },
                "reviewed_rules": [item["title"] for item in hints],
                "evidence": [],
                "hierarchy_review": "법률, 시행령, 시행규칙, 행정규칙 순서로 검토해야 합니다.",
                "gaps": [
                    "LAW_API_KEY 또는 OC 키가 없거나 검색 결과가 없습니다.",
                    "기관별 운영규정·협약서 특약·전문기관 지침은 별도 확인이 필요할 수 있습니다.",
                ],
                "recommended_actions": [
                    "국가법령정보센터 OC 키를 설정한 뒤 다시 분석하십시오.",
                    "협약 변경 사유, 변경 대상, 금액·기간·기관 변경 여부를 함께 입력하십시오.",
                ],
                "flow": [],
                "disclaimer": DISCLAIMER,
            }

        combined = "\n".join(item.get("content", "") for item in details)
        label = "추가 확인 필요"
        confidence = "중간"
        rationale = "조회된 조문을 기준으로 사실관계와 요건을 대조해야 합니다."
        if ("사전 승인" in combined or "승인" in combined) and any(term in combined for term in ("협약", "변경", "연구개발과제협약")):
            label = "승인 필요 가능성 높음"
            rationale = "협약 변경 및 승인 관련 조문 후보가 확인되었습니다. 변경 사유가 조문상 승인 대상인지 대조해야 합니다."
        elif "통보" in combined or "보고" in combined:
            label = "보고/통보 필요 가능성"
            rationale = "승인보다 보고·통보 절차와 관련된 조문 후보가 확인되었습니다."
        elif "할 수 없다" in combined or "제한" in combined:
            label = "불승인 또는 제한 가능성"
            rationale = "제한·금지 표현이 포함된 조문 후보가 확인되었습니다."

        evidence = []
        for item in details[:6]:
            quote = (item.get("content") or "").strip()
            if len(quote) > 900:
                quote = quote[:900] + "\n..."
            evidence.append({
                "document_title": item.get("document_title"),
                "unit_label": item.get("unit_label"),
                "provision_id": item.get("provision_id"),
                "source_url": item.get("document_source_url"),
                "quote": quote,
                "application": "사용자 사실관계와 조문 요건을 추가 대조해야 합니다.",
                "expression_type": _expression_type(item.get("content", "")),
            })

        reviewed = []
        ranks_seen = []
        for item in details:
            title = item.get("document_title")
            rank_name = item.get("rank_name")
            if title and title not in reviewed:
                reviewed.append(title)
            if rank_name and rank_name not in ranks_seen:
                ranks_seen.append(rank_name)

        hierarchy_summary = (
            f"위계 균형 선별을 통해 {' → '.join(ranks_seen)} 순으로 검토 후보를 확보했습니다. "
            "하위 행정규칙은 상위 법령과 충돌하지 않는 범위에서 적용해야 합니다."
            if ranks_seen
            else "상위 규정부터 확인한 후보입니다. 하위 행정규칙은 상위 규정과 충돌하지 않는 범위에서 적용해야 합니다."
        )

        return {
            "summary": question[:180] + ("..." if len(question) > 180 else ""),
            "decision": {"label": label, "confidence": confidence, "rationale": rationale},
            "reviewed_rules": reviewed,
            "evidence": evidence,
            "hierarchy_review": hierarchy_summary,
            "gaps": [
                "협약서 특약, 사업 공고문, 전문기관 세부지침은 본 원문 검색 범위 밖일 수 있습니다.",
                "변경 대상이 목표·기간·기관·연구개발비 중 무엇인지에 따라 승인/통보 요건이 달라질 수 있습니다.",
            ],
            "recommended_actions": [
                "변경 전후 내용, 변경 사유, 금액·기간 영향, 주관/공동기관 변경 여부를 문서화하십시오.",
                "근거 조문 원문을 확인한 뒤 승인 신청 또는 보고·통보 절차를 선택하십시오.",
            ],
            "flow": [
                "1. 변경 사실 특정 → 2. 협약 변경 대상 여부 확인 → 3. 승인/보고/통보 요건 대조 → 4. 전문기관 또는 중앙행정기관 절차 진행"
            ],
            "disclaimer": DISCLAIMER,
        }


def _expression_type(content: str) -> str:
    text = content or ""
    if "하여야 한다" in text or "해야 한다" in text:
        return "의무"
    if "할 수 있다" in text:
        return "재량"
    if "할 수 없다" in text or "금지" in text:
        return "금지/제한"
    if "제외" in text or "다만" in text:
        return "예외 가능"
    return "확인 필요"


def _extract_response_text(data: dict) -> str:
    if isinstance(data.get("output_text"), str):
        return data["output_text"]
    chunks: List[str] = []
    for item in data.get("output", []) or []:
        for part in item.get("content", []) or []:
            if isinstance(part.get("text"), str):
                chunks.append(part["text"])
            elif isinstance(part.get("content"), str):
                chunks.append(part["content"])
    return "\n".join(chunks).strip()


def _parse_json_object(text: str) -> Optional[Dict[str, Any]]:
    if not text:
        return None
    cleaned = text.strip()
    match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if match:
        cleaned = match.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start >= 0 and end > start:
            cleaned = cleaned[start:end + 1]
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None

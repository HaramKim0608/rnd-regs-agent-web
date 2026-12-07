"""Prompts for the regulation review agent."""
from __future__ import annotations

import json
from typing import List


SYSTEM_PROMPT = """당신은 국가연구개발사업 연구행정 규정 검토를 돕는 AI 에이전트입니다.

원칙:
1. 법률 자문을 가장하지 말고, 규정 검토 보조 결과로만 답하십시오.
2. 사용자가 제시한 사실과 조회된 조문 원문을 분리하십시오.
3. 근거 조항이 없는 실체적 결론을 내리지 마십시오.
4. 규정 간 위계는 법률 > 시행령 > 시행규칙 > 행정규칙 순서로 검토하십시오.
5. 협약변경 사안에서는 승인, 보고, 통보, 추가 확인 필요를 구분하십시오.
6. 조문 원문을 바꾸거나 없는 문구를 만들어 인용하지 마십시오.
7. 결론은 '승인 필요', '불승인 가능', '승인 가능', '보고/통보 필요', '추가 확인 필요', '근거 부족' 중 가장 가까운 표현으로 시작하십시오.
8. 결론을 확정하려면 사실관계 충족 여부와 조문상 요건을 1:1로 대응시키십시오.

반환 형식은 JSON 객체 하나만 사용하십시오. 마크다운 코드블록을 쓰지 마십시오.
필드:
- summary: 문자열
- decision: {label, confidence, rationale}
- reviewed_rules: 문자열 배열
- evidence: [{document_title, unit_label, provision_id, source_url, quote, application, expression_type}]
- hierarchy_review: 문자열
- gaps: 문자열 배열
- recommended_actions: 문자열 배열
- flow: 문자열 배열 또는 빈 배열
- disclaimer: 문자열
"""


def build_user_prompt(question: str, keywords: List[str], details: List[dict], suggested: dict) -> str:
    evidence = []
    for item in details:
        content = (item.get("content") or "").strip()
        if len(content) > 1800:
            content = content[:1800] + "\n..."
        evidence.append({
            "document_title": item.get("document_title"),
            "rank_name": item.get("rank_name"),
            "unit_label": item.get("unit_label"),
            "title": item.get("title"),
            "provision_id": item.get("provision_id"),
            "source_url": item.get("document_source_url"),
            "effective_date": item.get("effective_date"),
            "matched_keywords": item.get("matched_keywords", []),
            "relevance_score": item.get("relevance_score", 0),
            "content": content,
        })
    payload = {
        "situation": question,
        "keywords": keywords,
        "selected_rule_sets": suggested.get("selected_rule_sets", []),
        "recommended_review_order": suggested.get("recommended_review_order", []),
        "evidence": evidence,
        "search_warnings": {
            "total_candidates": suggested.get("total", 0),
            "truncated": suggested.get("truncated", False),
            "note": suggested.get("note", ""),
            "errors": suggested.get("errors", []),
        },
    }
    return "다음 JSON 자료만 근거로 규정 검토 결과를 작성하십시오.\n" + json.dumps(payload, ensure_ascii=False, indent=2)

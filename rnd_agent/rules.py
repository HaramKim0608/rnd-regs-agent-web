"""Curated regulation manifest.

The structure follows the referenced korean-rnd-regs-mcp project: each rule set
knows its hierarchy, official source URL, National Law Information Center API
target, and source document ID. The client resolves the newest ID at runtime
when a LAW_API_KEY is configured.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List


@dataclass(frozen=True)
class RuleSet:
    id: str
    title: str
    tier: str
    hierarchy_rank: int
    api_target: str
    api_doc_id: str
    unit_types: str
    queries: tuple[str, ...]
    source_url: str
    effective_date: str
    known_limitations: tuple[str, ...] = ()


RANK_NAMES = {
    1: "법률",
    2: "시행령",
    3: "시행규칙",
    4: "행정규칙",
    5: "보충 법률",
    6: "보충 시행령",
}


RULE_SETS: List[RuleSet] = [
    RuleSet(
        id="innovation_act",
        title="국가연구개발혁신법",
        tier="Tier 1",
        hierarchy_rank=1,
        api_target="law",
        api_doc_id="260807",
        unit_types="article",
        queries=("국가연구개발혁신법", "혁신법"),
        source_url="https://www.law.go.kr/법령/국가연구개발혁신법",
        effective_date="2025-02-28",
        known_limitations=("가지조문은 검색·상세조회에서 누락될 수 있습니다.",),
    ),
    RuleSet(
        id="innovation_decree",
        title="국가연구개발혁신법 시행령",
        tier="Tier 1",
        hierarchy_rank=2,
        api_target="law",
        api_doc_id="285767",
        unit_types="article",
        queries=("국가연구개발혁신법 시행령", "혁신법 시행령"),
        source_url="https://www.law.go.kr/법령/국가연구개발혁신법시행령",
        effective_date="2026-05-06",
        known_limitations=("시행령 별표 검색은 본 MVP에서 제외했습니다.", "가지조문은 누락될 수 있습니다."),
    ),
    RuleSet(
        id="innovation_rule",
        title="국가연구개발혁신법 시행규칙",
        tier="Tier 1",
        hierarchy_rank=3,
        api_target="law",
        api_doc_id="285043",
        unit_types="article",
        queries=("국가연구개발혁신법 시행규칙", "혁신법 시행규칙"),
        source_url="https://www.law.go.kr/법령/국가연구개발혁신법시행규칙",
        effective_date="2026-03-25",
        known_limitations=("가지조문은 누락될 수 있습니다.",),
    ),
    RuleSet(
        id="rnd_funding_standard",
        title="국가연구개발사업 연구개발비 사용 기준",
        tier="Tier 2",
        hierarchy_rank=4,
        api_target="admrul",
        api_doc_id="2100000278740",
        unit_types="both",
        queries=("국가연구개발사업 연구개발비 사용 기준", "연구개발비 사용 기준", "연구개발비 사용기준"),
        source_url="https://www.law.go.kr/행정규칙/국가연구개발사업연구개발비사용기준",
        effective_date="2026-05-06",
        known_limitations=("일부 별표는 HWP/PDF 첨부파일 확인이 필요할 수 있습니다.", "가지조문은 누락될 수 있습니다."),
    ),
    RuleSet(
        id="simultaneous_research_limit",
        title="국가연구개발사업 동시수행 연구개발과제 수 제한 기준",
        tier="Tier 2",
        hierarchy_rank=4,
        api_target="admrul",
        api_doc_id="2100000196149",
        unit_types="article",
        queries=("동시수행 연구개발과제 수 제한", "동시수행 과제 수 제한", "동시수행"),
        source_url="https://www.law.go.kr/행정규칙/국가연구개발사업동시수행연구개발과제수제한기준",
        effective_date="2021-01-01",
    ),
    RuleSet(
        id="facility_equipment_standard",
        title="국가연구개발 시설·장비의 관리 등에 관한 표준지침",
        tier="Tier 2",
        hierarchy_rank=4,
        api_target="admrul",
        api_doc_id="2100000278230",
        unit_types="both",
        queries=("국가연구개발 시설 장비 관리", "시설 장비 표준지침", "연구시설 연구장비"),
        source_url="https://www.law.go.kr/행정규칙/국가연구개발시설ㆍ장비의관리등에관한표준지침",
        effective_date="2026-04-23",
    ),
    RuleSet(
        id="research_note_guideline",
        title="국가연구개발사업 연구노트 지침",
        tier="Tier 2",
        hierarchy_rank=4,
        api_target="admrul",
        api_doc_id="2100000207982",
        unit_types="article",
        queries=("국가연구개발사업 연구노트 지침", "연구노트 지침", "연구노트"),
        source_url="https://www.law.go.kr/행정규칙/국가연구개발사업연구노트지침",
        effective_date="2022-01-01",
    ),
    RuleSet(
        id="anti_corruption_act",
        title="부패방지 및 국민권익위원회의 설치와 운영에 관한 법률",
        tier="Supplementary",
        hierarchy_rank=5,
        api_target="law",
        api_doc_id="268657",
        unit_types="article",
        queries=("부패방지 및 국민권익위원회", "부패방지법", "국민권익위원회"),
        source_url="https://www.law.go.kr/법령/부패방지및국민권익위원회의설치와운영에관한법률",
        effective_date="2025-01-21",
    ),
    RuleSet(
        id="anti_corruption_decree",
        title="부패방지 및 국민권익위원회의 설치와 운영에 관한 법률 시행령",
        tier="Supplementary",
        hierarchy_rank=6,
        api_target="law",
        api_doc_id="283781",
        unit_types="article",
        queries=("부패방지 및 국민권익위원회 시행령", "부패방지법 시행령"),
        source_url="https://www.law.go.kr/법령/부패방지및국민권익위원회의설치와운영에관한법률시행령",
        effective_date="2026-03-03",
    ),
    RuleSet(
        id="improper_solicitation_act",
        title="부정청탁 및 금품등 수수의 금지에 관한 법률",
        tier="Supplementary",
        hierarchy_rank=5,
        api_target="law",
        api_doc_id="268655",
        unit_types="article",
        queries=("부정청탁 및 금품등 수수", "청탁금지법", "김영란법"),
        source_url="https://www.law.go.kr/법령/부정청탁및금품등수수의금지에관한법률",
        effective_date="2025-01-21",
    ),
    RuleSet(
        id="improper_solicitation_decree",
        title="부정청탁 및 금품등 수수의 금지에 관한 법률 시행령",
        tier="Supplementary",
        hierarchy_rank=6,
        api_target="law",
        api_doc_id="281817",
        unit_types="article",
        queries=("부정청탁 및 금품등 수수 시행령", "청탁금지법 시행령"),
        source_url="https://www.law.go.kr/법령/부정청탁및금품등수수의금지에관한법률시행령",
        effective_date="2025-12-30",
    ),
    RuleSet(
        id="public_interest_whistleblower_act",
        title="공익신고자 보호법",
        tier="Supplementary",
        hierarchy_rank=5,
        api_target="law",
        api_doc_id="268861",
        unit_types="article",
        queries=("공익신고자 보호법", "공익신고자", "공익신고"),
        source_url="https://www.law.go.kr/법령/공익신고자보호법",
        effective_date="2026-02-01",
    ),
    RuleSet(
        id="public_interest_whistleblower_decree",
        title="공익신고자 보호법 시행령",
        tier="Supplementary",
        hierarchy_rank=6,
        api_target="law",
        api_doc_id="264451",
        unit_types="article",
        queries=("공익신고자 보호법 시행령", "공익신고자보호법 시행령"),
        source_url="https://www.law.go.kr/법령/공익신고자보호법시행령",
        effective_date="2024-08-07",
    ),
    RuleSet(
        id="sector_kt_act",
        title="국토교통과학기술 육성법",
        tier="Sector",
        hierarchy_rank=1,
        api_target="law",
        api_doc_id="268733",
        unit_types="article",
        queries=("국토교통과학기술 육성법", "국토교통과학기술육성법"),
        source_url="https://www.law.go.kr/법령/국토교통과학기술육성법",
        effective_date="2026-02-01",
        known_limitations=("국토교통 R&D 분야에서만 함께 검토합니다.",),
    ),
    RuleSet(
        id="sector_kt_decree",
        title="국토교통과학기술 육성법 시행령",
        tier="Sector",
        hierarchy_rank=2,
        api_target="law",
        api_doc_id="264735",
        unit_types="article",
        queries=("국토교통과학기술 육성법 시행령", "국토교통과학기술육성법 시행령"),
        source_url="https://www.law.go.kr/법령/국토교통과학기술육성법시행령",
        effective_date="2024-08-07",
    ),
    RuleSet(
        id="kt_rnd_operations",
        title="국토교통부소관 연구개발사업 운영규정",
        tier="Sector",
        hierarchy_rank=4,
        api_target="admrul",
        api_doc_id="2100000235502",
        unit_types="both",
        queries=("국토교통부소관 연구개발사업 운영규정", "국토교통부 연구개발사업 운영규정", "국토부 연구개발사업 운영규정"),
        source_url="https://www.law.go.kr/행정규칙/국토교통부소관연구개발사업운영규정",
        effective_date="2024-01-22",
        known_limitations=("혁신법 등 상위 규정 우선 검토가 필요합니다.",),
    ),
]


def get_rule_set(rule_set_id: str) -> RuleSet | None:
    for rule in RULE_SETS:
        if rule.id == rule_set_id:
            return rule
    return None


def serialize_rule_sets(items: Iterable[RuleSet] = RULE_SETS) -> list[dict]:
    return [
        {
            "id": rule.id,
            "title": rule.title,
            "tier": rule.tier,
            "hierarchy_rank": rule.hierarchy_rank,
            "rank_name": RANK_NAMES.get(rule.hierarchy_rank, "기타"),
            "api_target": rule.api_target,
            "api_doc_id": rule.api_doc_id,
            "unit_types": rule.unit_types,
            "effective_date": rule.effective_date,
            "source_url": rule.source_url,
            "known_limitations": list(rule.known_limitations),
        }
        for rule in items
    ]


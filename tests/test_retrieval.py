import unittest

from rnd_agent.law_api import ResolvedDocId
from rnd_agent.retrieval import (
    ProvisionId,
    RegulationRetriever,
    _unit_label,
    build_search_terms,
    infer_issue_keywords,
    select_balanced_candidates,
    select_rule_sets,
    strip_particle,
)
from rnd_agent.rules import RULE_SET_COUNT, RULE_SETS


class FakeLawClient:
    """In-memory fake LawApiClient for deterministic retrieval tests."""

    def __init__(self, details_by_doc_id: dict) -> None:
        self.details_by_doc_id = details_by_doc_id
        self.detail_calls = 0

    def cache_stats(self) -> dict:
        return {"detail": {"entries": len(self.details_by_doc_id), "hits": 0, "misses": self.detail_calls}}

    def resolve_latest_doc_id(self, title: str, api_target: str, manifest_doc_id: str) -> ResolvedDocId:
        return ResolvedDocId(manifest_doc_id, "2026-05-06", False, manifest_doc_id)

    def get_law_detail(self, mst: str) -> dict:
        self.detail_calls += 1
        return self.details_by_doc_id.get(mst, {"doc_type": "law", "doc_id": mst, "title": "", "articles": [], "annexes": []})

    def get_admin_rule_detail(self, admrul_id: str) -> dict:
        self.detail_calls += 1
        return self.details_by_doc_id.get(admrul_id, {"doc_type": "admrul", "doc_id": admrul_id, "title": "", "articles": [], "annexes": []})


class RetrievalTests(unittest.TestCase):
    def test_rule_manifest_count_is_16(self) -> None:
        self.assertEqual(16, RULE_SET_COUNT)
        self.assertEqual(16, len(RULE_SETS))

    def test_strip_particle(self) -> None:
        self.assertEqual(strip_particle("협약을"), "협약")
        self.assertEqual(strip_particle("특별평가"), "특별평가")

    def test_infer_contract_change_keywords(self) -> None:
        keywords = infer_issue_keywords("협약변경 승인이 필요한지 검토")
        self.assertIn("협약 변경", keywords)
        self.assertIn("사전 승인", keywords)

    def test_synonym_terms(self) -> None:
        terms = build_search_terms(["협약 변경"])
        flattened = [term for term, _origin in terms]
        self.assertIn("협약변경", flattened)

    def test_provision_id_and_unit_label_support_branch_articles(self) -> None:
        pid = ProvisionId.parse("law:260807:JO0011_02")
        self.assertEqual("JO0011_02", pid.unit_id)
        self.assertEqual("제11조의2", _unit_label(pid.unit_id))
        self.assertEqual("별표 2의1", _unit_label("BP0002_01"))

    def test_select_rule_sets_excludes_sector_and_supplementary_for_general_question(self) -> None:
        selected = select_rule_sets("주관연구개발기관 연구개발비 협약변경 승인 여부")
        ids = {rule.id for rule in selected}
        self.assertIn("innovation_act", ids)
        self.assertIn("innovation_decree", ids)
        self.assertIn("innovation_rule", ids)
        self.assertIn("rnd_funding_standard", ids)
        self.assertNotIn("sector_kt_act", ids)
        self.assertNotIn("kt_rnd_operations", ids)
        self.assertNotIn("anti_corruption_act", ids)

    def test_select_rule_sets_includes_sector_kt_when_triggered_or_flagged(self) -> None:
        selected_by_text = select_rule_sets("국토교통부 소관 과제 협약변경")
        self.assertIn("sector_kt_act", {r.id for r in selected_by_text})
        self.assertIn("kt_rnd_operations", {r.id for r in selected_by_text})

        selected_by_flag = select_rule_sets("일반 협약변경", include_sector_kt=True)
        self.assertIn("sector_kt_act", {r.id for r in selected_by_flag})

    def test_select_balanced_candidates_prevents_rank1_crowding_out_lower_tiers(self) -> None:
        candidates = []
        # 10 Rank-1 law articles with weak single-keyword match
        for i in range(1, 11):
            candidates.append({
                "provision_id": f"law:260807:JO{i:04d}",
                "hierarchy_rank": 1,
                "matched_keywords": ["변경"],
                "title_match_count": 0,
                "term_hit_count": 1,
            })
        # High-relevance Rank-2 decree and Rank-4 admin rule articles
        candidates.append({
            "provision_id": "law:285767:JO0014",
            "hierarchy_rank": 2,
            "matched_keywords": ["협약 변경", "사전 승인", "통보"],
            "title_match_count": 2,
            "term_hit_count": 4,
        })
        candidates.append({
            "provision_id": "admrul:2100000278740:JO0073_02",
            "hierarchy_rank": 4,
            "matched_keywords": ["연구개발비", "사전 승인"],
            "title_match_count": 1,
            "term_hit_count": 3,
        })

        picked = select_balanced_candidates(candidates, limit=7)
        picked_ids = [item["provision_id"] for item in picked]
        self.assertEqual(7, len(picked))
        self.assertIn("law:285767:JO0014", picked_ids)
        self.assertIn("admrul:2100000278740:JO0073_02", picked_ids)
        # Final order still follows legal hierarchy (rank 1 -> rank 2 -> rank 4)
        ranks = [item["hierarchy_rank"] for item in picked]
        self.assertEqual(ranks, sorted(ranks))

    def test_collect_evidence_fetches_branch_article_and_annex(self) -> None:
        fake_data = {
            "260807": {
                "doc_type": "law",
                "doc_id": "260807",
                "title": "국가연구개발혁신법",
                "effective_date": "2025-02-28",
                "articles": [
                    {
                        "조문번호": "11",
                        "조문가지번호": "2",
                        "조문제목": "협약의 변경 특례",
                        "조문내용": "제11조의2(협약의 변경 특례) 협약 변경 시 사전 승인을 받아야 한다.",
                        "structured": {"title": "제11조의2", "paragraphs": []},
                    }
                ],
                "annexes": [],
            },
            "285767": {
                "doc_type": "law",
                "doc_id": "285767",
                "title": "국가연구개발혁신법 시행령",
                "effective_date": "2026-05-06",
                "articles": [],
                "annexes": [
                    {
                        "별표번호": "2",
                        "별표가지번호": "",
                        "별표제목": "연구개발비 협약 변경 기준",
                        "별표내용": "연구개발비 이관 및 협약 변경 시 사전 승인 대상",
                        "별표서식파일링크": "https://www.law.go.kr/sample.pdf",
                    }
                ],
            },
        }
        client = FakeLawClient(fake_data)
        retriever = RegulationRetriever(law_api_key="demo-oc", client=client)
        bundle = retriever.collect_evidence(
            "연구개발비 이관 협약 변경 사전 승인 여부",
            keywords=["협약 변경", "사전 승인", "연구개발비"],
        )
        detail_ids = [d["provision_id"] for d in bundle["details"]]
        self.assertIn("law:260807:JO0011_02", detail_ids)
        self.assertIn("law:285767:BP0002", detail_ids)
        branch_item = next(d for d in bundle["details"] if d["provision_id"] == "law:260807:JO0011_02")
        self.assertEqual("제11조의2", branch_item["unit_label"])


if __name__ == "__main__":
    unittest.main()

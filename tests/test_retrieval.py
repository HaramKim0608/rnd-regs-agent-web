import unittest

from rnd_agent.retrieval import build_search_terms, infer_issue_keywords, strip_particle


class RetrievalTests(unittest.TestCase):
    def test_strip_particle(self):
        self.assertEqual(strip_particle("협약을"), "협약")
        self.assertEqual(strip_particle("특별평가"), "특별평가")

    def test_infer_contract_change_keywords(self):
        keywords = infer_issue_keywords("협약변경 승인이 필요한지 검토")
        self.assertIn("협약 변경", keywords)
        self.assertIn("사전 승인", keywords)

    def test_synonym_terms(self):
        terms = build_search_terms(["협약 변경"])
        flattened = [term for term, _origin in terms]
        self.assertIn("협약변경", flattened)


if __name__ == "__main__":
    unittest.main()

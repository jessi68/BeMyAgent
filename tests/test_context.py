import unittest
from decimal import Decimal

from settlement_agent.context import EvidenceDocument, LocalEvidenceRetriever, scan_context
from settlement_agent.models import ContractRules
from settlement_agent.pipeline import SettlementPipeline
from settlement_agent.kakao import KakaoRuleExtractor


class TestContextAndRetrieval(unittest.TestCase):
    def test_rag_retrieves_contract_and_chat_evidence(self):
        retriever = LocalEvidenceRetriever([
            EvidenceDocument("contract:revisions", "무료 수정 1회 수정 단가 10000원"),
            EvidenceDocument("m1", "1차 수정 요청드립니다"),
            EvidenceDocument("m2", "입금 예정입니다"),
        ])
        finding = scan_context("m2", "입금 예정입니다", retriever)
        self.assertIsNone(finding)
        finding = scan_context("m1", "수정 피드백 확인 부탁드립니다", retriever)
        self.assertEqual(finding.category, "feedback_request")
        self.assertIn("m1", finding.related_source_ids)

    def test_legal_context_is_reviewed_without_changing_amount(self):
        result = SettlementPipeline(KakaoRuleExtractor(), KakaoRuleExtractor()).run(
            ContractRules(Decimal("100000")),
            [("m1", "30000원 입금했습니다."), ("m2", "지급명령과 소송을 검토하겠습니다.")],
        )
        self.assertEqual(result.paid, Decimal("30000.00"))
        self.assertIn("법적 분쟁·소송 대응 맥락 확인 필요", result.dispute_flags)
        self.assertTrue(any(item.reason == "legal_context" for item in result.needs_review))
        self.assertIn("legal_dispute", result.draft)

    def test_feedback_is_not_legal_dispute(self):
        result = SettlementPipeline(KakaoRuleExtractor(), KakaoRuleExtractor()).run(
            ContractRules(Decimal("100000")), [("m1", "수정 피드백 확인 부탁드립니다.")]
        )
        self.assertTrue(any(item.category == "feedback_request" for item in result.context_findings))
        self.assertNotIn("법적 분쟁·소송 대응 맥락 확인 필요", result.dispute_flags)

    def test_refund_reason_is_reviewed_before_legal_classification(self):
        result = SettlementPipeline(KakaoRuleExtractor(), KakaoRuleExtractor()).run(
            ContractRules(Decimal("100000")), [("m1", "결과물이 마음에 들지 않아 환불 요청드립니다.")]
        )
        self.assertTrue(any(item.category == "refund_request" for item in result.context_findings))
        self.assertTrue(any(item.reason == "refund_context" for item in result.needs_review))
        self.assertNotIn("법적 분쟁·소송 대응 맥락 확인 필요", result.dispute_flags)

    def test_reminder_uses_sender_and_elapsed_context(self):
        result = SettlementPipeline(KakaoRuleExtractor(), KakaoRuleExtractor()).run(
            ContractRules(Decimal("100000")),
            [("m1", "수정 피드백 확인 부탁드립니다.", __import__("datetime").datetime(2026, 12, 1), "프리랜서")],
            as_of=__import__("datetime").date(2026, 12, 4),
        )
        self.assertEqual(len(result.reminder_suggestions), 1)
        self.assertIn("리마인드", result.warnings[-1])


if __name__ == "__main__":
    unittest.main()

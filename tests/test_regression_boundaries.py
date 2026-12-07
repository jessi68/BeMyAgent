import unittest
from datetime import date, datetime
from decimal import Decimal

from settlement_agent.context import reminder_suggestions, scan_context, LocalEvidenceRetriever, EvidenceDocument
from settlement_agent.engine import calculate
from settlement_agent.kakao import KakaoRuleExtractor, parse_kakao_export
from settlement_agent.models import ContractRules, SettlementEvent
from settlement_agent.pipeline import SettlementPipeline


class TestRegressionBoundaries(unittest.TestCase):
    def test_export_keeps_system_and_date_less_lines_as_evidence(self):
        messages = parse_kakao_export("공지: 방을 나갔습니다.\n홍길동 : 날짜 없는 일반 메모")
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[0].sender, "unknown")
        self.assertEqual(messages[1].text, "홍길동 : 날짜 없는 일반 메모")

    def test_duplicate_window_is_inclusive_at_60_seconds_and_excludes_61(self):
        first = SettlementEvent("payment", "a", "입금 30000", Decimal(".99"), amount=Decimal("30000"), occurred_at=datetime(2026, 12, 1, 12, 0, 0))
        at_boundary = SettlementEvent("payment", "b", "입금 30000", Decimal(".99"), amount=Decimal("30000"), occurred_at=datetime(2026, 12, 1, 12, 1, 0))
        after_boundary = SettlementEvent("payment", "c", "입금 30000", Decimal(".99"), amount=Decimal("30000"), occurred_at=datetime(2026, 12, 1, 12, 1, 1))
        result = calculate(ContractRules(Decimal("100000")), [first, at_boundary, after_boundary])
        self.assertEqual(result.paid, Decimal("60000.00"))
        self.assertEqual(len(result.duplicate_event_hashes), 1)

    def test_reminder_default_two_days_and_urgent_one_day(self):
        normal = [("m1", "수정 피드백 확인 부탁드립니다.", datetime(2026, 12, 1), "프리랜서")]
        urgent = [("m2", "오늘까지 확인 부탁드립니다.", datetime(2026, 12, 1), "프리랜서")]
        rules = ContractRules(Decimal("100000"))
        self.assertEqual(reminder_suggestions(normal, rules, date(2026, 12, 2)), [])
        self.assertEqual(len(reminder_suggestions(normal, rules, date(2026, 12, 3))), 1)
        self.assertEqual(len(reminder_suggestions(urgent, rules, date(2026, 12, 2))), 1)

    def test_client_request_creates_owner_response_suggestion(self):
        rows = [("m1", "검수 결과 확인 부탁드립니다.", datetime(2026, 12, 1), "고객")]
        suggestions = reminder_suggestions(rows, ContractRules(Decimal("100000")), date(2026, 12, 4))
        self.assertEqual(suggestions[0].category, "owner_response_overdue")

    def test_refund_is_not_legal_until_explicit_signal(self):
        retriever = LocalEvidenceRetriever([EvidenceDocument("m1", "결과물이 마음에 들지 않아 환불 요청")])
        refund = scan_context("m1", "결과물이 마음에 들지 않아 환불 요청", retriever)
        legal = scan_context("m2", "법적 대응과 지급명령을 검토하겠습니다", retriever)
        self.assertEqual(refund.category, "refund_request")
        self.assertEqual(legal.category, "legal_dispute")

    def test_fallback_preserves_partial_result_and_warning(self):
        class Broken:
            def extract(self, message, source_id):
                raise RuntimeError("broken")

        class Backup:
            def extract(self, message, source_id):
                return [SettlementEvent("payment", source_id, message, Decimal(".99"), amount=Decimal("10000"))]

        result = SettlementPipeline(Broken(), Backup()).run(ContractRules(Decimal("100000")), [("m1", "입금 10000")])
        self.assertEqual(result.paid, Decimal("10000.00"))
        self.assertTrue(any("fallback used" in warning for warning in result.warnings))


if __name__ == "__main__":
    unittest.main()

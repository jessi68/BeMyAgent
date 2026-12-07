import json
import unittest
from decimal import Decimal
from pathlib import Path

from settlement_agent.kakao import KakaoRuleExtractor, parse_kakao_export
from settlement_agent.models import ContractRules
from settlement_agent.pipeline import SettlementPipeline


class TestKakaoConversationCases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = json.loads(Path("evals/kakao_conversations.json").read_text(encoding="utf-8"))

    def run_case(self, case):
        rules = case["rules"]
        contract = ContractRules(Decimal(rules["base_fee"]), int(rules.get("included_revisions", 0)), Decimal(rules.get("revision_fee", 0)))
        messages = parse_kakao_export(case["chat_text"])
        return SettlementPipeline(KakaoRuleExtractor(), KakaoRuleExtractor()).run(contract, [(m.source_id, m.text, m.occurred_at) for m in messages])

    def test_realistic_payment_and_revision(self):
        result = self.run_case(self.cases[0])
        self.assertEqual(result.paid, Decimal("30000.00")); self.assertEqual(result.revision_count, 1); self.assertFalse(result.needs_review)

    def test_ambiguous_extra_work_isolated(self):
        result = self.run_case(self.cases[1])
        self.assertEqual(result.confirmed_total, Decimal("150000.00")); self.assertEqual(result.needs_review[0].reason, "amount_or_rate_missing")

    def test_cross_source_payment_duplicate(self):
        result = self.run_case(self.cases[2])
        self.assertEqual(result.paid, Decimal("30000.00")); self.assertEqual(len(result.duplicate_event_hashes), 1)

    def test_missing_revision_rate_is_reviewed(self):
        result = self.run_case(self.cases[3])
        self.assertEqual(result.revision_count, 2); self.assertEqual(result.needs_review[0].reason, "revision_fee_missing")

    def test_ax_messages_are_classified(self):
        messages = parse_kakao_export("\n".join([
            "2026. 12. 5. 오후 3:00, 고객 : 기능 추가 20,000원 확정하고 진행해주세요.",
            "2026. 12. 6. 오후 3:00, 프리랜서 : API 사용료 5,000원입니다.",
            "2026. 12. 7. 오후 3:00, 프리랜서 : 시범운영 납품했습니다.",
            "2026. 12. 8. 오후 3:00, 고객 : 검수 반려합니다.",
            "2026. 12. 9. 오후 3:00, 고객 : 합의 감액 10,000원 처리하겠습니다.",
        ]))
        extractor = KakaoRuleExtractor()
        event_types = [extractor.extract(message.text, message.source_id)[0].event_type for message in messages]
        self.assertEqual(event_types, ["scope_change", "expense", "delivery", "review", "deduction"])


if __name__ == "__main__": unittest.main()

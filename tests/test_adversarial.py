import itertools
import unittest
from datetime import datetime
from decimal import Decimal

from settlement_agent.engine import calculate
from settlement_agent.kakao import KakaoRuleExtractor, _amount
from settlement_agent.mcp_server import _contract_rules
from settlement_agent.models import ContractRules, SettlementEvent


class TestAdversarialInputs(unittest.TestCase):
    def setUp(self):
        self.extractor = KakaoRuleExtractor()

    def test_amount_variants_and_negative_value_are_deterministic(self):
        self.assertEqual(_amount("1.5만원"), Decimal("15000"))
        self.assertEqual(_amount("삼만원"), Decimal("30000"))
        self.assertEqual(_amount("-10,000원"), Decimal("-10000"))

    def test_negation_does_not_create_payment_or_revision(self):
        self.assertEqual(self.extractor.extract("입금하지 않았습니다 30000원", "m1"), [])
        self.assertEqual(self.extractor.extract("수정할 필요 없습니다", "m2"), [])

    def test_proposed_payment_is_reviewed_and_not_paid(self):
        events = self.extractor.extract("내일 5만원 입금 예정입니다", "m1")
        result = calculate(ContractRules(Decimal("100000")), events)
        self.assertEqual(result.paid, Decimal("0.00"))
        self.assertTrue(any(item.reason == "low_confidence" for item in result.needs_review))

    def test_extra_rates_are_wired_and_used_deterministically(self):
        rules = _contract_rules({"base_fee": "100000", "extra_rates": {"배너": "20000"}})
        events = [SettlementEvent("extra_work", "m1", "배너 2개 추가", Decimal("0.93"), quantity=Decimal("2"), work_kind="배너")]
        result = calculate(rules, events)
        self.assertEqual(result.confirmed_subtotal, Decimal("140000.00"))

    def test_calculation_is_order_invariant_and_balance_nonnegative(self):
        events = [
            SettlementEvent("payment", "p1", "입금", Decimal("0.93"), amount=Decimal("200000"), occurred_at=datetime(2026, 12, 1, 10, 0)),
            SettlementEvent("payment", "p2", "입금", Decimal("0.93"), amount=Decimal("200000"), occurred_at=datetime(2026, 12, 1, 10, 0, 30)),
        ]
        results = [calculate(ContractRules(Decimal("100000")), list(order)) for order in itertools.permutations(events)]
        self.assertTrue(all(result.balance_due >= 0 for result in results))
        self.assertEqual(results[0].paid, results[1].paid)
        self.assertEqual(results[0].balance_due, results[1].balance_due)


if __name__ == "__main__":
    unittest.main()

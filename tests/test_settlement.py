import json
import re
import unittest
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from settlement_agent.engine import calculate
from settlement_agent.models import AXProjectContext, ContractRules, SettlementEvent
from settlement_agent.pipeline import SettlementPipeline


class FakeExtractor:
    def __init__(self, fail=False): self.fail = fail
    def extract(self, message, source_id):
        if self.fail: raise RuntimeError("injected parser error")
        if "입금" in message:
            return [SettlementEvent("payment", source_id, message, Decimal("0.99"), amount=Decimal(re.search(r"(\d+)", message).group(1)))]
        if "수정" in message:
            return [SettlementEvent("revision_request", source_id, message, Decimal("0.99"), quantity=Decimal(re.search(r"(\d+)", message).group(1)))]
        if "추가" in message:
            return [SettlementEvent("extra_work", source_id, message, Decimal("0.99"), work_kind="banner")]
        return []


class TestSettlement(unittest.TestCase):
    def test_ax_scope_delivery_expense_and_deduction(self):
        rules = ContractRules(Decimal("100000"), tax_rate=Decimal("0.1"))
        events = [
            SettlementEvent("scope_change", "s1", "자동 보고서도 추가", Decimal(".99"), amount=Decimal("20000"), status="approved", work_kind="보고서"),
            SettlementEvent("delivery", "d1", "시범운영 납품", Decimal(".99"), deadline=date(2026, 12, 5), accepted=False),
            SettlementEvent("review", "r1", "정확도 기준 미달", Decimal(".99"), status="rejected"),
            SettlementEvent("expense", "e1", "API 사용료", Decimal(".99"), amount=Decimal("5000"), category="api"),
            SettlementEvent("deduction", "x1", "합의 감액", Decimal(".99"), amount=Decimal("10000"), status="approved"),
        ]
        result = calculate(rules, events, date(2026, 12, 10))
        self.assertEqual(result.scope_change_count, 1)
        self.assertEqual(result.delivery_count, 1)
        self.assertEqual(result.review_count, 1)
        self.assertEqual(result.third_party_costs, Decimal("5000.00"))
        self.assertEqual(result.deductions, Decimal("10000.00"))
        self.assertIn("검수 지연 의심", result.dispute_flags)
        self.assertIn("검수 반려 기록 있음", result.dispute_flags)

    def test_ax_contract_context_has_project_issues(self):
        rules = ContractRules(contract_signed=True, project=AXProjectContext())
        result = calculate(rules, [])
        self.assertIn("AX 프로젝트 목표 확인 필요", result.contract_issues)
        self.assertIn("AX 프로젝트 검수기준 확인 필요", result.contract_issues)

    def test_unapproved_scope_change_is_not_billed(self):
        result = calculate(ContractRules(Decimal("100000")), [SettlementEvent("scope_change", "s1", "기능 추가", Decimal(".99"), amount=Decimal("50000"), status="proposed")])
        self.assertEqual(result.confirmed_total, Decimal("100000.00"))
        self.assertIn("추가 요청 승인 상태 불명확", result.dispute_flags)

    def test_missing_contract_conditions_are_reported(self):
        rules = ContractRules(contract_signed=True, base_fee=None, included_revisions=None)
        result = calculate(rules, [])
        self.assertEqual(result.contract_issues, [
            "기본 작업 금액 확인 필요",
            "업무 범위 확인 필요",
            "납기 또는 지급 예정일 확인 필요",
            "무료 수정 횟수 확인 필요",
        ])
        self.assertIn("업무 범위 확인 필요", result.draft)

    def test_legacy_rules_do_not_create_contract_reviews(self):
        result = calculate(ContractRules(Decimal("100000")), [])
        self.assertEqual(result.contract_issues, [])

    def test_deterministic_total_revision_and_overdue(self):
        rules = ContractRules(Decimal("100000"), included_revisions=1, revision_fee=Decimal("10000"), due_date=date(2026, 12, 1))
        events = [SettlementEvent("revision_request", "r1", "수정 2회", Decimal(".99"), quantity=Decimal("2")), SettlementEvent("payment", "p1", "입금", Decimal(".99"), amount=Decimal("30000"))]
        result = calculate(rules, events, date(2026, 12, 5))
        self.assertEqual(result.confirmed_total, Decimal("110000.00")); self.assertEqual(result.revision_count, 2); self.assertEqual(result.overdue_days, 4)

    def test_review_isolation(self):
        result = calculate(ContractRules(Decimal("100000")), [SettlementEvent("extra_work", "x", "추가 작업", Decimal(".99"), work_kind="unknown")])
        self.assertEqual(result.confirmed_total, Decimal("100000.00")); self.assertTrue(result.needs_review)

    def test_duplicate_is_not_counted(self):
        e = SettlementEvent("payment", "same", "입금 30000", Decimal(".99"), amount=Decimal("30000"))
        result = calculate(ContractRules(Decimal("100000")), [e, e])
        self.assertEqual(result.paid, Decimal("30000.00")); self.assertEqual(len(result.duplicate_event_hashes), 1)

    def test_cross_source_duplicate_within_one_minute(self):
        first = SettlementEvent("payment", "a", "입금 30000", Decimal(".99"), amount=Decimal("30000"), occurred_at=datetime(2026, 12, 5, 12, 0, 0))
        second = SettlementEvent("payment", "b", "입금 30000", Decimal(".99"), amount=Decimal("30000"), occurred_at=datetime(2026, 12, 5, 12, 0, 59))
        result = calculate(ContractRules(Decimal("100000")), [first, second])
        self.assertEqual(result.paid, Decimal("30000.00")); self.assertEqual(len(result.duplicate_event_hashes), 1)

    def test_cross_source_same_content_after_one_minute_is_not_duplicate(self):
        first = SettlementEvent("payment", "a", "입금 30000", Decimal(".99"), amount=Decimal("30000"), occurred_at=datetime(2026, 12, 5, 12, 0, 0))
        second = SettlementEvent("payment", "b", "입금 30000", Decimal(".99"), amount=Decimal("30000"), occurred_at=datetime(2026, 12, 5, 12, 1, 1))
        result = calculate(ContractRules(Decimal("100000")), [first, second])
        self.assertEqual(result.paid, Decimal("60000.00")); self.assertEqual(len(result.duplicate_event_hashes), 0)

    def test_overpayment_clamps_balance_to_zero(self):
        result = calculate(ContractRules(Decimal("100000")), [SettlementEvent("payment", "p", "입금", Decimal(".99"), amount=Decimal("120000"))])
        self.assertEqual(result.balance_due, Decimal("0.00"))

    def test_fallback_and_sink_partial_success(self):
        sink = lambda _: (_ for _ in ()).throw(RuntimeError("calendar down"))
        p = SettlementPipeline(FakeExtractor(True), FakeExtractor(False), external_sinks=[sink])
        result = p.run(ContractRules(Decimal("100000")), [("m1", "입금 20000")], approved=True)
        self.assertEqual(result.paid, Decimal("20000.00")); self.assertTrue(any("fallback used" in w for w in result.warnings)); self.assertTrue(any("sink failed" in w for w in result.warnings))

    def test_external_sink_requires_approval(self):
        called = []
        p = SettlementPipeline(FakeExtractor(False), FakeExtractor(False), external_sinks=[lambda _: called.append(True)])
        result = p.run(ContractRules(Decimal("100000")), [("m1", "입금 20000")])
        self.assertEqual(called, []); self.assertTrue(any("approval required" in w for w in result.warnings))

    def test_golden_dataset_exists(self):
        data = json.loads(Path("evals/golden_dataset.json").read_text(encoding="utf-8"))
        self.assertEqual({x["name"] for x in data}, {"normal_settlement", "revision_overage", "missing_rate_review", "duplicate_message", "extractor_error_fallback"})

    def test_golden_metrics(self):
        data = {x["name"]: x for x in json.loads(Path("evals/golden_dataset.json").read_text(encoding="utf-8"))}
        normal = data["normal_settlement"]
        result = SettlementPipeline(FakeExtractor(), FakeExtractor()).run(ContractRules(Decimal(str(normal["base_fee"])), included_revisions=normal["included_revisions"], revision_fee=Decimal(str(normal.get("revision_fee", 0)))), [(m["source_id"], m["text"]) for m in normal["messages"]])
        self.assertEqual(str(result.confirmed_total), normal["expected"]["total"]); self.assertEqual(str(result.paid), normal["expected"]["paid"])
        duplicate = data["duplicate_message"]
        result = SettlementPipeline(FakeExtractor(), FakeExtractor()).run(ContractRules(Decimal(str(duplicate["base_fee"]))), [(m["source_id"], m["text"]) for m in duplicate["messages"]])
        self.assertEqual(len(result.duplicate_event_hashes), duplicate["expected"]["duplicates"])


if __name__ == "__main__": unittest.main()

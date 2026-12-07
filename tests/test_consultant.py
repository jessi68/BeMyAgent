import unittest

from settlement_agent.agent_http import run_agent
from settlement_agent.consultant import review_consultant_advice
from settlement_agent.subagents import build_subagent_outputs, orchestrate_consultant_advice


class TestConsultantAdvice(unittest.TestCase):
    def test_advice_becomes_experiment_not_fact(self):
        result = review_consultant_advice(
            {"consultant_advice": "가격을 올리기보다 프리미엄 세트를 출시하세요."},
            {"products": [], "acquisition": {}},
            [{"id": "menu_margin", "hypothesis": "메뉴 원가와 마진을 확인"}],
            None,
        )
        self.assertEqual(result["evidence_status"], "partially_supported")
        self.assertEqual(result["experiment"]["id"], "consultant_value_ladder")
        self.assertTrue(result["owner_confirmation_required"])

    def test_delivery_conflict_is_exposed(self):
        result = review_consultant_advice(
            {"consultant_advice": "온라인 배송을 시작하세요.", "delivery_possible": False},
            {"products": [], "acquisition": {}},
            [],
            None,
        )
        self.assertTrue(result["conflicts"])
        self.assertIn("배송 불가", result["conflicts"][0])

    def test_endpoint_exposes_consultant_review_and_experiment(self):
        result = run_agent({
            "query": "서울 마포구 카페 운영 중인데 매출을 개선하고 싶어.",
            "context": {
                "industry": "카페",
                "region": "서울 마포구",
                "nearby_context": "주거지·오피스 혼합",
                "nearby_verified": True,
                "consultant_advice": "가격을 올리기보다 프리미엄 세트를 출시하세요.",
            },
        })
        plan = result["result"]["plan"]
        self.assertEqual(plan["consultant_review"]["experiment"]["id"], "consultant_value_ladder")
        self.assertTrue(any(section["id"] == "consultant_review" for section in result["ui"]["sections"]))

    def test_online_advice_becomes_online_pilot(self):
        result = review_consultant_advice(
            {"consultant_advice": "대표 원두를 온라인 배송으로 판매하세요."},
            {"products": [], "acquisition": {}},
            [],
            None,
        )
        self.assertIn("online_pilot", result["signals"])
        self.assertEqual(result["experiment"]["id"], "consultant_online_pilot")

    def test_time_slot_advice_becomes_time_slot_experiment(self):
        result = review_consultant_advice(
            {"consultant_advice": "평일 오후 한산 시간대 프로모션을 운영하세요."},
            {"products": [], "acquisition": {}},
            [],
            None,
        )
        self.assertIn("local_time_slot", result["signals"])
        self.assertEqual(result["experiment"]["id"], "consultant_time_slot")

    def test_vague_advice_uses_reversible_single_change(self):
        result = review_consultant_advice(
            {"consultant_advice": "브랜딩을 강화하세요."},
            {"products": [], "acquisition": {}},
            [],
            None,
        )
        self.assertEqual(result["experiment"]["id"], "consultant_single_change")
        self.assertIn("되돌릴 수 있는", result["experiment"]["action"])

    def test_negative_product_margin_conflicts_with_premium_advice(self):
        result = review_consultant_advice(
            {"consultant_advice": "고급화와 프리미엄 메뉴를 확대하세요."},
            {"products": [{"name": "라떼", "contribution_margin": -500}], "acquisition": {}},
            [],
            None,
        )
        self.assertTrue(any("공헌이익" in item for item in result["conflicts"]))

    def test_report_contains_consultant_review_text(self):
        result = run_agent({
            "query": "서울 마포구 카페 운영 중이고 매출 개선이 필요해.",
            "context": {
                "industry": "카페",
                "region": "서울 마포구",
                "nearby_context": "오피스",
                "nearby_verified": True,
                "consultant_advice": "평일 오후 한산 시간대에 세트 메뉴를 시험하세요.",
            },
        })
        self.assertIn("컨설턴트 조언 검증", result["message"])
        self.assertEqual(result["result"]["plan"]["experiments"][0]["id"], "consultant_value_ladder")

    def test_orchestrator_assigns_premium_advice_to_finance_and_marketing(self):
        review = review_consultant_advice(
            {"consultant_advice": "프리미엄 세트를 출시하세요."},
            {"products": [], "acquisition": {}},
            [],
            None,
        )
        workers = build_subagent_outputs({}, {}, [])
        result = orchestrate_consultant_advice(review, workers, {}, {})
        self.assertEqual(result["orchestrator"]["assigned_worker_ids"], ["finance_planning", "marketing"])
        self.assertEqual(result["orchestrator"]["status"], "needs_review")

    def test_orchestrator_assigns_online_advice_to_all_workers(self):
        review = review_consultant_advice(
            {"consultant_advice": "온라인 배송을 시작하세요."},
            {"products": [], "acquisition": {}},
            [],
            None,
        )
        workers = build_subagent_outputs({"nearby_context": "오피스", "nearby_verified": True}, {}, [])
        result = orchestrate_consultant_advice(review, workers, {}, {})
        self.assertEqual(result["orchestrator"]["assigned_worker_ids"], ["sales", "finance_planning", "marketing"])

    def test_strategy_conflict_uses_reversible_experiment_without_auto_execution(self):
        review = review_consultant_advice(
            {"consultant_advice": "프리미엄 세트를 출시하세요."},
            {"unit": {"break_even_revenue": 1000}, "products": [], "acquisition": {}},
            [],
            None,
        )
        workers = build_subagent_outputs({"nearby_context": "오피스", "nearby_verified": True}, {"unit": {"break_even_revenue": 1000}}, [])
        result = orchestrate_consultant_advice(review, workers, {}, {})
        self.assertEqual(result["orchestrator"]["conflict_type"], "strategy")
        self.assertEqual(result["orchestrator"]["winning_basis"], "reversibility_and_cost")
        self.assertFalse(result["orchestrator"]["human_review_required"])

    def test_evidence_conflict_requires_more_data(self):
        review = review_consultant_advice(
            {"consultant_advice": "온라인 배송을 시작하세요.", "delivery_possible": False},
            {"unit": {"break_even_revenue": 1000}, "products": [], "acquisition": {}},
            [],
            None,
        )
        workers = build_subagent_outputs({"nearby_context": "오피스", "nearby_verified": True}, {"unit": {"break_even_revenue": 1000}}, [])
        result = orchestrate_consultant_advice(review, workers, {}, {})
        self.assertEqual(result["orchestrator"]["conflict_type"], "evidence")
        self.assertTrue(result["orchestrator"]["human_review_required"])
        self.assertEqual(result["orchestrator"]["resolution"], "추가 자료 요청 후 재판정")

    def test_numeric_conflict_prefers_deterministic_calculation(self):
        review = review_consultant_advice(
            {"consultant_advice": "온라인 배송을 확대하세요."},
            {"unit": {"break_even_revenue": 1000}, "products": [], "acquisition": {"status": "적자 위험"}},
            [],
            None,
        )
        workers = build_subagent_outputs({"nearby_context": "오피스", "nearby_verified": True}, {"unit": {"break_even_revenue": 1000}, "acquisition": {"status": "적자 위험"}}, [])
        result = orchestrate_consultant_advice(review, workers, {}, {})
        self.assertEqual(result["orchestrator"]["conflict_type"], "numeric")
        self.assertEqual(result["orchestrator"]["winning_basis"], "deterministic_calculation")

    def test_safety_advice_is_blocked_for_human_review(self):
        review = review_consultant_advice(
            {"consultant_advice": "고객에게 환불 처리를 바로 보내세요."},
            {"unit": {}, "products": [], "acquisition": {}},
            [],
            None,
        )
        workers = build_subagent_outputs({}, {}, [])
        result = orchestrate_consultant_advice(review, workers, {}, {})
        self.assertEqual(result["orchestrator"]["conflict_type"], "safety")
        self.assertTrue(result["orchestrator"]["human_review_required"])
        self.assertEqual(result["orchestrator"]["resolution"], "사람 검토 전 실행 차단")


if __name__ == "__main__":
    unittest.main()

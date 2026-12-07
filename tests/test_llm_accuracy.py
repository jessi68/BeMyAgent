import unittest

from settlement_agent.llm import _numeric_facts, validate_structured_answer


class TestLlmAccuracyGuards(unittest.TestCase):
    def setUp(self):
        self.plan = {
            "tasks": [{"id": "diagnosis"}],
            "hypotheses": [{"id": "time_slot"}],
            "subagents": [{"id": "finance_planning"}],
            "data_management": {"available": {"sales_history": True}},
            "operational_economics": {
                "unit": {
                    "monthly_revenue": 3000000,
                    "contribution_margin_rate": 42.5,
                    "break_even_revenue": 2100000,
                    "break_even_customers_per_day": 28,
                    "operating_profit": 350000,
                },
                "products": [],
                "acquisition": {},
            },
        }

    def _answer(self):
        return {
            "judgment": "시간대별 자료 확인 전에는 가설로만 본다.",
            "evidence_ids": ["hypothesis:time_slot", "task:diagnosis", "subagent:finance_planning"],
            "assumptions": ["최근 3개월 자료 기준"],
            "actions": ["평일 오후 2주 실험"],
            "stop_conditions": ["추가 비용이 이익보다 큼"],
            "questions": ["시간대별 주문 수"],
            "numeric_facts": _numeric_facts(self.plan),
        }

    def test_valid_structured_answer_passes(self):
        self.assertEqual(validate_structured_answer(self._answer(), self.plan)["judgment"], "시간대별 자료 확인 전에는 가설로만 본다.")

    def test_unknown_evidence_is_rejected(self):
        answer = self._answer()
        answer["evidence_ids"].append("hypothesis:invented")
        with self.assertRaisesRegex(ValueError, "등록되지 않은"):
            validate_structured_answer(answer, self.plan)

    def test_changed_numeric_fact_is_rejected(self):
        answer = self._answer()
        answer["numeric_facts"]["unit"]["operating_profit"] = 999999
        with self.assertRaisesRegex(ValueError, "계산값"):
            validate_structured_answer(answer, self.plan)


if __name__ == "__main__":
    unittest.main()

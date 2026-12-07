import unittest

from settlement_agent.agent_http import run_agent


class TestOperatingRag(unittest.TestCase):
    def test_industry_playbook_and_evidence_bounded_hypotheses(self):
        response = run_agent({
            "query": "서울 마포구 카페 운영 중인데 평일 오후 매출이 줄었어",
            "context": {
                "industry": "카페",
                "region": "서울 마포구",
                "goal": "operation",
                "nearby_context": "사장님이 주변 후보 확인",
                "nearby_verified": True,
                "data_status": {"sales_history": True},
            },
        })
        self.assertEqual(response["status"] if "status" in response else "completed", "completed")
        plan = response["result"]["plan"]
        self.assertEqual(plan["operating_playbook"]["source"], "local_rag")
        self.assertEqual(plan["operating_playbook"]["playbook"]["label"], "카페 운영 플레이북")
        self.assertTrue(all(item["verification_method"] for item in plan["hypotheses"]))
        self.assertIn("provided", {item["evidence_status"] for item in plan["hypotheses"]})
        self.assertEqual(response["ui"]["type"], "agent_answer")
        self.assertEqual(response["ui"]["sections"][0]["type"], "hypothesis_cards")
        self.assertTrue(response["ui"]["sections"][1]["success_criteria"])
        self.assertEqual(response["ui"]["display_policy"]["primary"], "sections")
        self.assertIn("reused_sources", response["ui"]["sections"][2])
        roster = response["ui"]["sections"][3]
        self.assertEqual(roster["type"], "subagent_roster")
        self.assertEqual([item["id"] for item in roster["items"]], ["sales", "finance_planning", "marketing"])

    def test_needs_input_is_renderable_by_agent_client(self):
        response = run_agent({"query": "카페 매출이 줄었는데 운영을 개선하고 싶어."})
        self.assertEqual(response["status"], "needs_input")
        self.assertEqual(response["ui"]["sections"][0]["type"], "input_request")
        self.assertEqual(response["ui"]["sections"][0]["field"], "region")

    def test_experiment_result_returns_next_decision(self):
        response = run_agent({
            "action": "experiment_result_evaluate",
            "arguments": {
                "experiment_id": "value_ladder",
                "baseline": {"contribution_margin": 1000},
                "result": {"sales": 120, "orders": 20, "repeat_rate": 0.3, "contribution_margin": 1400},
            },
        })
        self.assertEqual(response["result"]["status"], "success")
        self.assertIn("확대", response["result"]["next_decision"])
        self.assertTrue(response["result"]["requires_owner_confirmation"])

    def test_negative_experiment_result_stops(self):
        response = run_agent({
            "action": "experiment_result_evaluate",
            "arguments": {
                "experiment_id": "online_pilot",
                "result": {"sales": 20, "orders": 3, "repeat_rate": 0, "unit_margin": -100},
            },
        })
        self.assertEqual(response["result"]["status"], "stop")
        self.assertIn("중단", response["result"]["next_decision"])


if __name__ == "__main__":
    unittest.main()

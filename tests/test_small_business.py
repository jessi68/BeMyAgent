import io
import json
import sys
import unittest
from contextlib import redirect_stdout

from settlement_agent.kakao import KakaoRuleExtractor
from settlement_agent.mcp_server import serve
from settlement_agent.pipeline import SettlementPipeline


def call_tool(name, arguments):
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }
    output = io.StringIO()
    with redirect_stdout(output):
        old = sys.stdin
        try:
            sys.stdin = io.StringIO(json.dumps(request, ensure_ascii=False) + "\n")
            serve(SettlementPipeline(KakaoRuleExtractor(), KakaoRuleExtractor()))
        finally:
            sys.stdin = old
    return json.loads(output.getvalue())


class TestSmallBusinessTools(unittest.TestCase):
    def test_tools_are_listed(self):
        request = '{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n'
        output = io.StringIO()
        with redirect_stdout(output):
            old = sys.stdin
            try:
                sys.stdin = io.StringIO(request)
                serve(SettlementPipeline(KakaoRuleExtractor(), KakaoRuleExtractor()))
            finally:
                sys.stdin = old
        names = {tool["name"] for tool in json.loads(output.getvalue())["tools"]}
        self.assertTrue({"business_status_check", "support_program_search", "store_search", "support_catalog_search", "decision_action_plan", "decision_report_draft", "action_complete"} <= names)

    def test_operation_plan_adds_lease_and_employee_tasks(self):
        response = call_tool("decision_action_plan", {
            "region": "서울 마포구",
            "industry": "카페",
            "employee_count": 2,
            "has_lease": True,
            "goal": "operation",
        })
        tasks = response["structuredContent"]["tasks"]
        task_text = " ".join(task["task"] for task in tasks)
        self.assertIn("매출", task_text)

    def test_support_search_is_explicitly_unverified(self):
        response = call_tool("support_program_search", {
            "region": "서울 마포구",
            "industry": "카페",
            "goal": "transition",
        })
        programs = response["structuredContent"]["programs"]
        self.assertGreaterEqual(programs[0]["match_score"], 0.8)
        self.assertEqual(programs[0]["status"], "공고 확인 필요")
        self.assertIn("공식 공고", programs[0]["verification_note"])

    def test_operating_support_search_has_growth_candidates(self):
        response = call_tool("support_program_search", {
            "region": "서울 마포구",
            "industry": "카페",
            "goal": "operation",
        })
        programs = response["structuredContent"]["programs"]
        self.assertIn("경영안정", programs[0]["program_name"])
        self.assertGreaterEqual(programs[0]["match_score"], 0.8)

    def test_report_returns_reviewable_text(self):
        response = call_tool("decision_report_draft", {
            "region": "서울 마포구",
            "industry": "카페",
            "employee_count": 2,
            "has_lease": True,
            "goal": "operation",
        })
        self.assertIn("사장님 다음수 상담용 요약", response["content"][0]["text"])
        self.assertIn("programs", response["structuredContent"])

    def test_status_check_does_not_claim_verification(self):
        response = call_tool("business_status_check", {
            "business_registration_number": "123-45-67890",
            "business_status": "계속사업자",
        })
        result = response["structuredContent"]
        self.assertFalse(result["verified"])
        self.assertEqual(result["source"], "user_provided")

    def test_action_complete_is_user_only(self):
        response = call_tool("action_complete", {"task_id": "lease"})
        result = response["structuredContent"]
        self.assertTrue(result["completed"])
        self.assertEqual(result["completed_by"], "user")
        self.assertIn("제출 완료를 의미하지 않습니다", result["note"])


if __name__ == "__main__":
    unittest.main()

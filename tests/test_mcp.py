import io
import json
import unittest
from contextlib import redirect_stdout

from settlement_agent.kakao import KakaoRuleExtractor
from settlement_agent.mcp_server import serve
from settlement_agent.pipeline import SettlementPipeline


class TestMcpAdapter(unittest.TestCase):
    def test_tools_list_exposes_kakao_tool(self):
        output = io.StringIO()
        with redirect_stdout(output):
            import sys
            old = sys.stdin
            try:
                sys.stdin = io.StringIO('{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n')
                serve(SettlementPipeline(KakaoRuleExtractor(), KakaoRuleExtractor()))
            finally:
                sys.stdin = old
        response = json.loads(output.getvalue())
        self.assertIn("kakao_settlement_draft", {tool["name"] for tool in response["tools"]})
        self.assertIn("kakao_project_timeline", {tool["name"] for tool in response["tools"]})

    def test_kakao_tool_returns_structured_draft(self):
        request = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "kakao_settlement_draft", "arguments": {"base_fee": "100000", "chat_text": "2026. 12. 5. 오후 3:00, 고객 : 30000원 입금했습니다."}}}
        output = io.StringIO()
        with redirect_stdout(output):
            import sys
            old = sys.stdin
            try:
                sys.stdin = io.StringIO(json.dumps(request, ensure_ascii=False) + "\n")
                serve(SettlementPipeline(KakaoRuleExtractor(), KakaoRuleExtractor()))
            finally:
                sys.stdin = old
        response = json.loads(output.getvalue())
        self.assertEqual(response["structuredContent"]["result"]["paid"], "30000.00")
        self.assertIn("정산 초안", response["content"][0]["text"])

    def test_contract_condition_validation_is_exposed(self):
        request = {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "settlement_draft", "arguments": {"contract_signed": True, "messages": []}}}
        output = io.StringIO()
        with redirect_stdout(output):
            import sys
            old = sys.stdin
            try:
                sys.stdin = io.StringIO(json.dumps(request, ensure_ascii=False) + "\n")
                serve(SettlementPipeline(KakaoRuleExtractor(), KakaoRuleExtractor()))
            finally:
                sys.stdin = old
        response = json.loads(output.getvalue())
        self.assertNotIn("error", response, response)
        issues = response["structuredContent"]["contract_issues"]
        self.assertIn("기본 작업 금액 확인 필요", issues)
        self.assertIn("업무 범위 확인 필요", issues)

    def test_project_timeline_tool_returns_lifecycle(self):
        request = {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "kakao_project_timeline", "arguments": {"chat_text": "2026. 12. 1. 오후 1:00, 고객 : 시안 보내드립니다.\n2026. 12. 2. 오후 1:00, 고객 : 최종 승인합니다."}}}
        output = io.StringIO()
        with redirect_stdout(output):
            import sys
            old = sys.stdin
            try:
                sys.stdin = io.StringIO(json.dumps(request, ensure_ascii=False) + "\n")
                serve(SettlementPipeline(KakaoRuleExtractor(), KakaoRuleExtractor()))
            finally:
                sys.stdin = old
        response = json.loads(output.getvalue())
        self.assertEqual(response["structuredContent"]["timeline"]["current_stage"], "final_approved")


if __name__ == "__main__": unittest.main()

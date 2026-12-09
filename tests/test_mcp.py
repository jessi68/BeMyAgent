import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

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
        self.assertIn("unit_economics_calculate", {tool["name"] for tool in response["tools"]})
        self.assertIn("contribution_margin_calculate", {tool["name"] for tool in response["tools"]})
        self.assertIn("acquisition_economics_evaluate", {tool["name"] for tool in response["tools"]})
        schemas = {tool["name"]: tool["inputSchema"] for tool in response["tools"]}
        self.assertEqual(schemas["address_search"]["required"], ["keyword"])
        self.assertEqual(schemas["address_store_search"]["required"], ["keyword"])
        self.assertIn("keyword", schemas["address_store_search"]["properties"])

    def test_economics_tools_return_deterministic_structured_results(self):
        requests = [
            {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "unit_economics_calculate", "arguments": {"average_ticket": "7000", "customers_per_day": "80", "operating_days": "26", "fixed_cost": "6500000", "variable_cost_rate": "0.42"}}},
            {"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {"name": "contribution_margin_calculate", "arguments": {"selling_price": "50000", "variable_costs": ["12500", "2000", "1500"]}}},
            {"jsonrpc": "2.0", "id": 12, "method": "tools/call", "params": {"name": "acquisition_economics_evaluate", "arguments": {"ltv": "200000", "contribution_margin_rate": "0.6", "cac": "60000", "target_profit_share": "0.5"}}},
        ]
        for request in requests:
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
        self.assertEqual(json.loads(output.getvalue())["structuredContent"]["allowable_cac"], "60000")

    def test_address_tool_returns_model_readable_content(self):
        request = {"jsonrpc": "2.0", "id": 13, "method": "tools/call", "params": {"name": "address_store_search", "arguments": {"keyword": "서울특별시 마포구 양화로 45"}}}
        output = io.StringIO()
        with patch("settlement_agent.mcp_server.address_store_search", return_value={"connected": True, "address": {"roadAddr": "서울특별시 마포구 양화로 45"}, "stores": [], "total_count": 0}), redirect_stdout(output):
            import sys
            old = sys.stdin
            try:
                sys.stdin = io.StringIO(json.dumps(request, ensure_ascii=False) + "\n")
                serve(SettlementPipeline(KakaoRuleExtractor(), KakaoRuleExtractor()))
            finally:
                sys.stdin = old
        response = json.loads(output.getvalue())
        self.assertIn("content", response)
        self.assertIn("양화로 45", response["content"][0]["text"])
        self.assertEqual(response["structuredContent"]["connected"], True)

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

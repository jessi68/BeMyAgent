import json
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer

from settlement_agent.case_store import CaseStore
from settlement_agent.kakao import KakaoRuleExtractor
from settlement_agent.kakao_integration import KakaoCaseService
from settlement_agent.mcp_http import make_handler
from settlement_agent.pipeline import SettlementPipeline


class McpHttpTests(unittest.TestCase):
    def test_initialize_and_tools_list_are_json_rpc_results(self):
        extractor = KakaoRuleExtractor()
        server = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            make_handler(
                SettlementPipeline(extractor, extractor),
                KakaoCaseService(CaseStore(":memory:"), extractor, extractor),
            ),
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            connection = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
            for request_id, method, params in (
                (1, "initialize", {"protocolVersion": "2024-11-05"}),
                (2, "tools/list", {}),
            ):
                body = json.dumps({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}).encode()
                connection.request("POST", "/mcp", body=body, headers={"Content-Type": "application/json"})
                response = connection.getresponse()
                payload = json.loads(response.read().decode())
                self.assertEqual(response.status, 200)
                self.assertEqual(response.getheader("Mcp-Session-Id"), "stateless")
                self.assertEqual(payload["jsonrpc"], "2.0")
                self.assertEqual(payload["id"], request_id)
                self.assertIn("result", payload)
                if method == "initialize":
                    self.assertEqual(payload["result"]["protocolVersion"], "2024-11-05")
                else:
                    tools = payload["result"]["tools"]
                    self.assertGreater(len(tools), 0)
                    self.assertTrue(all(tool["inputSchema"]["type"] == "object" for tool in tools))
            connection.close()
        finally:
            server.shutdown()
            thread.join(timeout=3)
            server.server_close()


if __name__ == "__main__":
    unittest.main()

"""Small dependency-free Streamable HTTP adapter for the hosted MCP runtime."""
from __future__ import annotations

import io
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .kakao import KakaoRuleExtractor
from .pipeline import SettlementPipeline
from .case_store import CaseStore
from .kakao_integration import KakaoCaseService
from . import mcp_server


_dispatch_lock = threading.Lock()


def _dispatch(request: dict, pipeline: SettlementPipeline, service: KakaoCaseService) -> dict:
    """Reuse the tested JSONL dispatcher without duplicating tool behavior."""
    method = request.get("method")
    if method == "initialize":
        requested_version = (request.get("params") or {}).get("protocolVersion")
        supported_versions = {"2024-11-05", "2025-03-26", "2025-06-18"}
        protocol_version = requested_version if requested_version in supported_versions else "2024-11-05"
        return {
            "jsonrpc": "2.0",
            "id": request.get("id"),
            "result": {
                "protocolVersion": protocol_version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "sajangnim-nextstep-mcp", "version": "0.1.0"},
            },
        }
    if method in {"notifications/initialized", "notifications/cancelled"}:
        return {}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": request.get("id"), "result": {}}

    # mcp_server.serve is the existing, regression-tested JSONL dispatcher.
    input_stream = io.StringIO(json.dumps(request, ensure_ascii=False) + "\n")
    output_stream = io.StringIO()
    with _dispatch_lock:
        old_stdin, old_stdout = sys.stdin, sys.stdout
        try:
            sys.stdin, sys.stdout = input_stream, output_stream
            mcp_server.serve(pipeline, service)
        finally:
            sys.stdin, sys.stdout = old_stdin, old_stdout
    line = output_stream.getvalue().strip().splitlines()
    if not line:
        raise RuntimeError("MCP dispatcher returned no response")
    legacy_response = json.loads(line[-1])
    # The JSONL adapter predates the HTTP transport and returns the payload
    # directly.  Streamable HTTP must expose every successful response as a
    # JSON-RPC result so inspectors can continue from initialize to tools/list.
    if "error" in legacy_response:
        response = {
            "jsonrpc": "2.0",
            "id": request.get("id"),
            "error": legacy_response["error"],
        }
    else:
        response = {
            "jsonrpc": "2.0",
            "id": request.get("id"),
            "result": legacy_response,
        }
    return response


def make_handler(pipeline: SettlementPipeline, service: KakaoCaseService):
    class Handler(BaseHTTPRequestHandler):
        server_version = "SajangnimMCP/0.1"

        def _send_json(self, status: int, payload: dict) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            # The service is intentionally stateless, but MCP clients still
            # expect a session identifier after initialize before tools/list.
            self.send_header("Mcp-Session-Id", "stateless")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            if status != 202:
                self.wfile.write(body)

        def do_OPTIONS(self) -> None:  # noqa: N802
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "content-type, authorization, mcp-session-id")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.end_headers()

        def do_GET(self) -> None:  # noqa: N802
            if self.path in {"/", "/health", "/mcp"}:
                self._send_json(200, {"ok": True, "service": "sajangnim-nextstep-mcp"})
            else:
                self._send_json(404, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path not in {"/", "/mcp", "/messages", "/messages/"}:
                self._send_json(404, {"error": "not found"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                request = json.loads(self.rfile.read(length).decode("utf-8"))
                response = _dispatch(request, pipeline, service)
                if not response:
                    self._send_json(202, {})
                else:
                    self._send_json(200, response)
            except Exception as exc:  # keep the process alive and return an MCP error
                self._send_json(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32603, "message": str(exc)}})

        def log_message(self, *_args) -> None:
            return

    return Handler


def main() -> None:
    extractor = KakaoRuleExtractor()
    pipeline = SettlementPipeline(extractor, extractor)
    store = CaseStore(os.getenv("SETTLEMENT_DB", ":memory:"))
    service = KakaoCaseService(store, extractor, extractor)
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", os.getenv("MCP_PORT", "8000")))
    ThreadingHTTPServer((host, port), make_handler(pipeline, service)).serve_forever()


if __name__ == "__main__":
    main()

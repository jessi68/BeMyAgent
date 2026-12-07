"""Small stdlib HTTP boundary for Kakao webhook delivery.

The handler only ingests messages; outbound replies remain behind approval.
"""
from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .case_store import CaseStore
from .kakao_integration import KakaoCaseService


def make_handler(service: KakaoCaseService, webhook_token: str | None = None):
    expected = webhook_token if webhook_token is not None else os.getenv("KAKAO_WEBHOOK_TOKEN")

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            if self.path != "/webhook/kakao":
                self._json(404, {"error": "not_found"})
                return
            if expected and self.headers.get("X-Kakao-Webhook-Token") != expected:
                self._json(401, {"error": "unauthorized"})
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                envelope = json.loads(self.rfile.read(size))
                payload = dict(envelope.get("d") or envelope)
                if envelope.get("t") not in (None, "MESSAGE_CREATE"):
                    self.send_response(204)
                    self.end_headers()
                    return
                payload["message_id"] = str(payload.get("message_id") or payload.get("id") or "")
                payload["text"] = payload.get("text") or payload.get("content") or ""
                payload["chat_id"] = payload.get("chat_id") or payload.get("botGroupKey") or ""
                case_id = payload.get("case_id") or os.getenv("KAKAO_DEFAULT_CASE_ID")
                result = service.ingest_webhook(case_id, payload)
                if payload.get("botGroupKey") and result.case_id:
                    case = service.store.get_case(result.case_id)
                    service.store.set_vendor_recipient(case["vendor_id"], str(payload["botGroupKey"]))
                self.send_response(204)
                self.end_headers()
            except (ValueError, KeyError, json.JSONDecodeError) as exc:
                self._json(400, {"error": str(exc)})

        def _json(self, status: int, body: dict):
            encoded = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, *_args):
            return

    return Handler


def serve_webhook(service: KakaoCaseService, host: str = "127.0.0.1", port: int = 8787) -> None:
    ThreadingHTTPServer((host, port), make_handler(service)).serve_forever()


if __name__ == "__main__":
    serve_webhook(
        KakaoCaseService(CaseStore(os.getenv("SETTLEMENT_DB", "data/settlement.sqlite3"))),
        host=os.getenv("WEBHOOK_HOST", "127.0.0.1"),
        port=int(os.getenv("WEBHOOK_PORT", "8787")),
    )

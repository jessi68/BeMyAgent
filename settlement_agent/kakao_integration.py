"""Kakao webhook/application boundary; MCP can call this service layer."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
import json
import os
from urllib.request import Request, urlopen
from typing import Protocol

from .case_store import CaseStore
from .kakao import KakaoRuleExtractor
from .models import ContractRules
from .pipeline import SettlementPipeline


class KakaoTransport(Protocol):
    def send_message(self, recipient_id: str, text: str, idempotency_key: str) -> str: ...


class HttpKakaoTransport:
    """Kakao Bot API transport using botGroupKey for approved outbound messages."""

    def __init__(self, url: str | None = None, access_token: str | None = None, timeout: float = 5.0):
        self.url = url or os.getenv("KAKAO_SEND_URL", "https://kapi.kakao.com/v1/bot/send_message")
        self.access_token = access_token or os.getenv("KAKAO_BOT_TOKEN") or os.getenv("KAKAO_ACCESS_TOKEN")
        self.timeout = timeout
        if not self.access_token:
            raise ValueError("KAKAO_BOT_TOKEN is required")

    def send_message(self, recipient_id: str, text: str, idempotency_key: str) -> str:
        body = json.dumps({"botGroupKey": recipient_id, "skillResponse": {"version": "2.0", "template": {"outputs": [{"simpleText": {"text": text}}]}, "extra": {"idempotency_key": idempotency_key}}}).encode()
        request = Request(self.url, data=body, method="POST", headers={"Authorization": f"KakaoAK {self.access_token}", "Content-Type": "application/json"})
        with urlopen(request, timeout=self.timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
        return str(payload.get("message_id") or payload.get("id") or idempotency_key)


KakaoBotTransport = HttpKakaoTransport


class ApprovalRequiredError(RuntimeError):
    pass


@dataclass(frozen=True)
class IngestResult:
    message_id: str
    accepted: bool
    case_id: str | None = None


class KakaoCaseService:
    def __init__(self, store: CaseStore, extractor=None, fallback=None):
        self.store = store
        extractor = extractor or KakaoRuleExtractor()
        self.pipeline = SettlementPipeline(extractor, fallback or extractor)

    def ingest_webhook(self, case_id: str | None, payload: dict) -> IngestResult:
        message_id = str(payload.get("message_id") or payload.get("id") or "")
        text = str(payload.get("text") or payload.get("content") or "")
        if not message_id or not text:
            raise ValueError("webhook payload requires message_id and text")
        case_id = case_id or payload.get("case_id") or self.store.case_for_chat(str(payload.get("chat_id") or payload.get("room_id") or ""))
        if not case_id:
            raise ValueError("webhook payload requires case_id or a bound chat_id")
        occurred_at = _timestamp(payload.get("occurred_at") or payload.get("timestamp"))
        accepted = self.store.add_message(case_id, message_id, str(payload.get("sender") or "unknown"), text, occurred_at, payload)
        return IngestResult(message_id, accepted, case_id)

    def create_reply_draft(self, case_id: str, rules: ContractRules) -> tuple[str, object]:
        rows = self.store.messages(case_id)
        result = self.pipeline.run(rules, [(row.message_id, row.text, _timestamp(row.occurred_at), row.sender) for row in rows])
        text = result.draft
        if result.needs_review:
            text += "\n\n자동 발송 전 확인이 필요한 항목이 있습니다."
        return self.store.save_draft(case_id, text), result

    def approve_reply(self, draft_id: str, approved_by: str) -> None:
        self.store.approve_draft(draft_id, approved_by)

    def send_approved_reply(self, draft_id: str, transport: KakaoTransport) -> str:
        draft = self.store.get_draft(draft_id)
        if draft.status != "approved":
            raise ApprovalRequiredError("reply draft must be approved before sending")
        previous = self.store.sent_message(draft_id)
        if previous:
            return previous
        case = self.store.get_case(draft.case_id)
        vendor = self.store.db.execute("SELECT * FROM vendors WHERE vendor_id = ?", (case["vendor_id"],)).fetchone()
        if vendor is None or not vendor["kakao_recipient_id"]:
            raise ValueError("vendor has no Kakao recipient id")
        provider_id = transport.send_message(vendor["kakao_recipient_id"], draft.text, draft_id)
        self.store.record_sent_message(draft_id, provider_id)
        return provider_id


def _timestamp(value) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value)
    return datetime.fromisoformat(str(value).replace("Z", "+00:00")).replace(tzinfo=None)

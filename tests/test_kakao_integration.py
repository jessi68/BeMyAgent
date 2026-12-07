import unittest
from decimal import Decimal

from settlement_agent.case_store import CaseStore
from settlement_agent.kakao_integration import ApprovalRequiredError, KakaoCaseService
from settlement_agent.models import ContractRules


class FakeTransport:
    def __init__(self): self.sent = []
    def send_message(self, recipient_id, text, idempotency_key):
        self.sent.append((recipient_id, text, idempotency_key)); return "sent-1"


class TestKakaoIntegration(unittest.TestCase):
    def setUp(self):
        self.store = CaseStore()
        self.store.add_vendor("v1", "디자인 외주사 A", "kakao-user-a")
        self.store.add_vendor("v2", "개발 외주사 B", "kakao-user-b")
        self.case_a = self.store.create_case("v1", "카드뉴스", {"base_fee": "100000"})
        self.case_b = self.store.create_case("v2", "랜딩페이지", {"base_fee": "200000"})
        self.service = KakaoCaseService(self.store)

    def test_webhook_is_idempotent_and_cases_are_isolated(self):
        payload = {"message_id": "m-1", "sender": "client", "text": "30000원 입금했습니다.", "occurred_at": "2026-12-06T10:00:00"}
        self.assertTrue(self.service.ingest_webhook(self.case_a, payload).accepted)
        self.assertFalse(self.service.ingest_webhook(self.case_a, payload).accepted)
        self.assertEqual(len(self.store.messages(self.case_a)), 1)
        self.assertEqual(len(self.store.messages(self.case_b)), 0)

    def test_send_requires_approval_and_routes_to_vendor(self):
        self.service.ingest_webhook(self.case_a, {"message_id": "m-1", "text": "30000원 입금했습니다."})
        draft_id, result = self.service.create_reply_draft(self.case_a, ContractRules(Decimal("100000")))
        transport = FakeTransport()
        with self.assertRaises(ApprovalRequiredError): self.service.send_approved_reply(draft_id, transport)
        self.service.approve_reply(draft_id, "owner")
        self.assertEqual(self.service.send_approved_reply(draft_id, transport), "sent-1")
        self.assertEqual(transport.sent[0][0], "kakao-user-a")

    def test_chat_binding_resolves_case_and_outbound_is_idempotent(self):
        self.store.bind_chat("room-a", self.case_a)
        payload = {"id": "m-room-1", "chat_id": "room-a", "sender": "client", "content": "30000원 입금했습니다."}
        self.assertTrue(self.service.ingest_webhook(None, payload).accepted)
        draft_id, _ = self.service.create_reply_draft(self.case_a, ContractRules(Decimal("100000")))
        self.service.approve_reply(draft_id, "owner")
        transport = FakeTransport()
        self.assertEqual(self.service.send_approved_reply(draft_id, transport), "sent-1")
        self.assertEqual(self.service.send_approved_reply(draft_id, transport), "sent-1")
        self.assertEqual(len(transport.sent), 1)


if __name__ == "__main__": unittest.main()

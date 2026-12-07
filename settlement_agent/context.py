"""Deterministic context scan and lightweight local retrieval.

This is an intentionally small RAG boundary: retrieval supplies evidence, while
the settlement engine remains the only authority for money calculations.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import re
from datetime import date, datetime
from typing import Iterable

from .models import ContextFinding, ContractRules


@dataclass(frozen=True)
class EvidenceDocument:
    source_id: str
    text: str


class LocalEvidenceRetriever:
    def __init__(self, documents: Iterable[EvidenceDocument]):
        self.documents = tuple(documents)

    def search(self, query: str, top_k: int = 3) -> list[EvidenceDocument]:
        query_terms = _terms(query)
        scored = []
        for document in self.documents:
            overlap = len(query_terms & _terms(document.text))
            if overlap:
                scored.append((overlap, document))
        return [document for _, document in sorted(scored, key=lambda item: (-item[0], item[1].source_id))[:top_k]]


def contract_documents(rules: ContractRules) -> list[EvidenceDocument]:
    return [
        EvidenceDocument("contract:base_fee", f"기본 작업비 {rules.base_fee}원"),
        EvidenceDocument("contract:revisions", f"무료 수정 {rules.included_revisions}회 수정 단가 {rules.revision_fee}원"),
        EvidenceDocument("contract:scope", rules.scope_description or "업무 범위 미기재"),
    ]


def scan_context(source_id: str, text: str, retriever: LocalEvidenceRetriever) -> ContextFinding | None:
    categories = (
        ("legal_dispute", ("소송", "법적 대응", "내용증명", "변호사", "지급명령", "고소", "법원"), Decimal("0.96")),
        ("dispute_signal", ("분쟁", "책임을 묻", "책임지세요", "신고하겠습니다"), Decimal("0.86")),
        ("refund_request", ("환불", "환급", "돌려주세요"), Decimal("0.90")),
        ("feedback_request", ("피드백", "검수", "확인 부탁", "의견", "수정 요청", "보완 요청"), Decimal("0.90")),
        ("nonresponse", ("읽씹", "답이 없", "무응답", "연락 두절", "답변이 없"), Decimal("0.91")),
        ("negation", ("입금하지 않았", "입금 안 했", "수정할 필요 없", "수정 안 해도"), Decimal("0.97")),
    )
    for category, markers, confidence in categories:
        if any(marker in text for marker in markers):
            related = tuple(doc.source_id for doc in retriever.search(text))
            return ContextFinding(source_id, category, confidence, text, related)
    return None


def reminder_suggestions(messages: Iterable[tuple], rules: ContractRules, as_of: date | None = None) -> list[ContextFinding]:
    """Suggest reminders only when role, request context, and elapsed days are known."""
    rows = sorted(list(messages), key=lambda row: _as_datetime(row[2] if len(row) > 2 else None))
    if not rows or rules.response_sla_days is None:
        return []
    last = rows[-1]
    occurred_at = last[2] if len(last) > 2 else None
    sender = str(last[3]).lower() if len(last) > 3 else ""
    text = str(last[1])
    if not occurred_at or not sender or not _is_request(text):
        return []
    today = as_of or date.today()
    last_day = _as_datetime(occurred_at).date()
    elapsed = (today - last_day).days
    threshold = _threshold(text, rules.response_sla_days)
    if elapsed < threshold:
        return []
    if _is_owner(sender):
        category = "client_response_reminder"
        question = f"고객에게 답변 리마인드를 보낼까요? ({elapsed}일 경과, 기준 {threshold}일)"
    elif _is_client(sender):
        category = "owner_response_overdue"
        question = f"내 답변이 {elapsed}일 지연되었습니다. 먼저 답변할까요?"
    else:
        return []
    return [ContextFinding(last[0], category, Decimal("0.88"), text, (f"elapsed_days={elapsed}", question))]


def _is_request(text: str) -> bool:
    return any(marker in text for marker in ("부탁", "확인", "가능", "요청", "알려", "회신", "답변", "입금", "검수", "피드백", "언제"))


def _is_owner(sender: str) -> bool:
    return any(marker in sender for marker in ("프리랜서", "외주", "나", "me", "owner"))


def _is_client(sender: str) -> bool:
    return any(marker in sender for marker in ("고객", "클라이언트", "client"))


def _threshold(text: str, default: int) -> int:
    if any(marker in text for marker in ("오늘", "긴급", "마감", "지급명령", "소송")):
        return min(default, 1)
    return default


def _as_datetime(value) -> datetime:
    if isinstance(value, datetime):
        return value
    if value:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).replace(tzinfo=None)
    return datetime.min


def _terms(text: str) -> set[str]:
    return {term for term in re.findall(r"[가-힣A-Za-z0-9]+", text.lower()) if len(term) > 1}

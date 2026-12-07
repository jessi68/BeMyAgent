"""Extraction boundary, retry/fallback, idempotency, and partial success."""
from __future__ import annotations

from dataclasses import replace
from typing import Callable, Iterable, Protocol

from .engine import calculate, event_hash, render_draft
from .context import LocalEvidenceRetriever, contract_documents, reminder_suggestions, scan_context, EvidenceDocument
from .models import ContractRules, ContextFinding, ReviewItem, SettlementEvent, SettlementResult


class Extractor(Protocol):
    def extract(self, message: str, source_id: str) -> Iterable[SettlementEvent]: ...


class SettlementPipeline:
    def __init__(self, extractor: Extractor, fallback: Extractor, max_attempts: int = 2, external_sinks: list[Callable[[SettlementResult], None]] | None = None):
        self.extractor, self.fallback = extractor, fallback
        self.max_attempts = max_attempts
        self.external_sinks = external_sinks or []

    def run(self, rules: ContractRules, messages: list[tuple], as_of=None, approved: bool = False) -> SettlementResult:
        events: list[SettlementEvent] = []
        warnings: list[str] = []
        documents = contract_documents(rules)
        documents.extend(EvidenceDocument(str(row[0]), str(row[1])) for row in messages)
        retriever = LocalEvidenceRetriever(documents)
        findings: list[ContextFinding] = []
        for message_row in messages:
            source_id, message = message_row[:2]
            occurred_at = message_row[2] if len(message_row) > 2 else None
            finding = scan_context(str(source_id), message, retriever)
            if finding:
                findings.append(finding)
            extracted = None
            for attempt in range(self.max_attempts):
                try:
                    extracted = list(self.extractor.extract(message, source_id))
                    break
                except Exception as exc:  # preserve partial success, then fallback
                    warnings.append(f"extractor attempt {attempt + 1} failed for {source_id}: {exc}")
            if extracted is None:
                try:
                    extracted = list(self.fallback.extract(message, source_id))
                    warnings.append(f"fallback used for {source_id}")
                except Exception as exc:
                    warnings.append(f"fallback failed for {source_id}: {exc}")
                    continue
            events.extend(replace(e, occurred_at=e.occurred_at or occurred_at, event_hash=e.event_hash or event_hash(e)) for e in extracted)
        result = calculate(rules, events, as_of)
        result.context_findings.extend(findings)
        reminders = reminder_suggestions(messages, rules, as_of)
        result.context_findings.extend(reminders)
        result.reminder_suggestions.extend(item.related_source_ids[-1] for item in reminders)
        result.warnings.extend(f"리마인드 제안: {item.related_source_ids[-1]}" for item in reminders)
        for finding in findings:
            if finding.category == "legal_dispute":
                result.dispute_flags.append("법적 분쟁·소송 대응 맥락 확인 필요")
                result.needs_review.append(ReviewItem(finding.source_id, "legal_context", "법적 분쟁 또는 소송 대응 여부를 확인해 주세요.", finding.evidence))
            elif finding.category == "refund_request":
                result.needs_review.append(ReviewItem(finding.source_id, "refund_context", "환불 사유와 계약·납품·검수 근거를 확인해 주세요.", finding.evidence))
            elif finding.category == "dispute_signal":
                result.dispute_flags.append("분쟁 신호 확인 필요")
                result.needs_review.append(ReviewItem(finding.source_id, "dispute_context", "분쟁 사유와 사실관계를 확인해 주세요.", finding.evidence))
            elif finding.category == "nonresponse":
                result.warnings.append(f"응답 지연/미응답 맥락 감지: {finding.source_id}")
        result.draft = render_draft(result)
        result.warnings.extend(warnings)
        if self.external_sinks and not approved:
            result.warnings.append("external sinks skipped: approval required")
        elif approved:
            for sink in self.external_sinks:
                try:
                    sink(result)
                except Exception as exc:
                    result.warnings.append(f"external sink failed: {exc}")
        return result

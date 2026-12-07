"""Pure deterministic settlement calculations."""
from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json

from .models import ContractRules, LedgerLine, ReviewItem, SettlementEvent, SettlementResult

CENT = Decimal("0.01")


def event_hash(event: SettlementEvent) -> str:
    payload = {k: str(v) for k, v in event.__dict__.items() if k != "event_hash"}
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()
    return hashlib.sha256(raw).hexdigest()


def _semantic_key(event: SettlementEvent) -> tuple:
    """Identity used for cross-source duplicates; timestamps/source IDs excluded."""
    return (event.event_type, event.evidence.strip(), str(event.amount), str(event.quantity), str(event.unit_price), event.work_kind)


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _validate_contract(rules: ContractRules, result: SettlementResult) -> None:
    """Report missing contract facts only when contract validation is requested."""
    if rules.contract_signed is None:
        return
    if not rules.contract_signed:
        result.contract_issues.append("계약 체결 여부 확인 필요")
    if rules.base_fee is None:
        result.contract_issues.append("기본 작업 금액 확인 필요")
    if not rules.scope_description or not rules.scope_description.strip():
        result.contract_issues.append("업무 범위 확인 필요")
    if rules.due_date is None:
        result.contract_issues.append("납기 또는 지급 예정일 확인 필요")
    if rules.included_revisions is None:
        result.contract_issues.append("무료 수정 횟수 확인 필요")
    if rules.project is not None:
        if not rules.project.business_goal:
            result.contract_issues.append("AX 프로젝트 목표 확인 필요")
        if not rules.project.success_metrics:
            result.contract_issues.append("AX 프로젝트 성공지표 확인 필요")
        if not rules.project.acceptance_criteria:
            result.contract_issues.append("AX 프로젝트 검수기준 확인 필요")
        if not rules.project.third_party_cost_owner:
            result.contract_issues.append("AI/API/서버 비용 부담 주체 확인 필요")


def calculate(rules: ContractRules, events: list[SettlementEvent], as_of: date | None = None) -> SettlementResult:
    result = SettlementResult()
    _validate_contract(rules, result)
    seen: set[str] = set()
    semantic_seen: list[SettlementEvent] = []
    confirmed: list[SettlementEvent] = []
    for raw in events:
        h = raw.event_hash or event_hash(raw)
        if h in seen:
            result.duplicate_event_hashes.append(h)
            continue
        if any(
            _semantic_key(raw) == _semantic_key(previous)
            and raw.occurred_at is not None
            and previous.occurred_at is not None
            and abs((raw.occurred_at - previous.occurred_at).total_seconds()) <= 60
            for previous in semantic_seen
        ):
            result.duplicate_event_hashes.append(h)
            continue
        seen.add(h)
        event = SettlementEvent(**{**raw.__dict__, "event_hash": h})
        if event.confidence < Decimal("0.80"):
            result.needs_review.append(ReviewItem(event.source_id, "low_confidence", "이 항목의 내용과 금액을 확인해 주세요.", event.evidence, h))
            continue
        if event.event_type == "extra_work" and event.amount is None and event.unit_price is None and (not event.work_kind or event.work_kind not in rules.extra_rates):
            result.needs_review.append(ReviewItem(event.source_id, "amount_or_rate_missing", "추가 작업 단가 또는 확정 금액을 알려 주세요.", event.evidence, h))
            continue
        if event.event_type == "due_date" and event.occurred_on is None:
            result.needs_review.append(ReviewItem(event.source_id, "date_missing", "입금 예정일 또는 납기일을 날짜로 확인해 주세요.", event.evidence, h))
            continue
        confirmed.append(event)
        semantic_seen.append(event)

    base_fee = rules.base_fee or Decimal("0")
    result.ledger.append(LedgerLine("contract", "기본 작업", _money(base_fee), "contract"))
    subtotal = base_fee
    revisions = 0
    included_revisions = rules.included_revisions if rules.included_revisions is not None else 0
    deductions = Decimal("0")
    for event in confirmed:
        if event.event_type == "extra_work":
            qty = event.quantity or Decimal("1")
            price = event.unit_price or (rules.extra_rates.get(event.work_kind or ""))
            if price is None:
                result.needs_review.append(ReviewItem(event.source_id, "unit_price_missing", "이 추가 작업의 단가를 계약 기준으로 확인해 주세요.", event.evidence, event.event_hash))
                continue
            amount = event.amount if event.amount is not None else qty * price
            subtotal += amount
            result.ledger.append(LedgerLine(event.source_id, f"추가 작업:{event.work_kind or '기타'}", _money(amount), event.event_hash))
        elif event.event_type == "revision_request":
            revisions += int(event.quantity or Decimal("1"))
            if revisions > included_revisions:
                extra = event.amount if event.amount is not None else rules.revision_fee * (revisions - included_revisions)
                if extra <= 0:
                    result.needs_review.append(ReviewItem(event.source_id, "revision_fee_missing", "무료 수정 초과분의 수정 단가를 확인해 주세요.", event.evidence, event.event_hash))
                else:
                    subtotal += extra
                    result.ledger.append(LedgerLine(event.source_id, "무료 수정 초과", _money(extra), event.event_hash))
        elif event.event_type == "payment":
            if event.status in {"proposed", "pending", "requested"}:
                result.needs_review.append(ReviewItem(event.source_id, "payment_not_confirmed", "입금이 실제 완료되었는지 확인해 주세요.", event.evidence, event.event_hash))
                continue
            result.paid += event.amount or Decimal("0")
        elif event.event_type == "scope_change":
            result.scope_change_count += int(event.quantity or Decimal("1"))
            if event.status not in {"approved", "accepted", "confirmed"}:
                result.dispute_flags.append("추가 요청 승인 상태 불명확")
                continue
            amount = event.amount
            if amount is None and event.unit_price is not None:
                amount = (event.quantity or Decimal("1")) * event.unit_price
            if amount is None:
                result.needs_review.append(ReviewItem(event.source_id, "change_amount_missing", "추가 요청의 확정 금액 또는 단가를 확인해 주세요.", event.evidence, event.event_hash))
                continue
            subtotal += amount
            result.ledger.append(LedgerLine(event.source_id, f"범위 변경:{event.work_kind or '기타'}", _money(amount), event.event_hash))
        elif event.event_type == "delivery":
            result.delivery_count += 1
            if event.accepted is not True and event.deadline and (as_of or date.today()) > event.deadline:
                result.dispute_flags.append("검수 지연 의심")
        elif event.event_type == "review":
            result.review_count += 1
            if event.status in {"rejected", "returned"}:
                result.dispute_flags.append("검수 반려 기록 있음")
        elif event.event_type == "expense":
            if event.amount is None:
                result.needs_review.append(ReviewItem(event.source_id, "expense_amount_missing", "외부 비용 금액을 확인해 주세요.", event.evidence, event.event_hash))
                continue
            result.third_party_costs += event.amount
            subtotal += event.amount
            result.ledger.append(LedgerLine(event.source_id, f"외부 비용:{event.category or event.work_kind or '기타'}", _money(event.amount), event.event_hash))
        elif event.event_type == "deduction":
            if event.amount is None:
                result.needs_review.append(ReviewItem(event.source_id, "deduction_amount_missing", "감액 금액을 확인해 주세요.", event.evidence, event.event_hash))
                continue
            if event.status not in {"approved", "accepted", "confirmed"}:
                result.dispute_flags.append("감액 합의 상태 불명확")
                continue
            deductions += event.amount
            result.ledger.append(LedgerLine(event.source_id, f"합의 감액:{event.category or '기타'}", _money(-event.amount), event.event_hash))
    result.revision_count = revisions
    result.deductions = _money(deductions)
    result.confirmed_subtotal = _money(max(Decimal("0"), subtotal - deductions))
    result.tax = _money(result.confirmed_subtotal * rules.tax_rate)
    result.confirmed_total = _money(result.confirmed_subtotal + result.tax)
    result.paid = _money(result.paid)
    result.balance_due = _money(max(Decimal("0"), result.confirmed_total - result.paid))
    if rules.due_date:
        result.overdue_days = max(0, ((as_of or date.today()) - rules.due_date).days)
    result.draft = render_draft(result)
    return result


def render_draft(result: SettlementResult) -> str:
    review = "\n".join(f"- 확인 필요: {item.question} (근거: {item.evidence})" for item in result.needs_review) or "- 확인 필요 없음"
    contract = "\n".join(f"- 계약조건: {issue}" for issue in result.contract_issues) or "- 계약조건 누락 없음"
    flags = "\n".join(f"- 분쟁 신호: {flag}" for flag in result.dispute_flags) or "- 분쟁 신호 없음"
    context = "\n".join(f"- 맥락: {item.category} (근거: {item.evidence})" for item in result.context_findings) or "- 맥락 신호 없음"
    return f"정산 초안\n확정 금액: {result.confirmed_total}원\n기입금: {result.paid}원\n잔금: {result.balance_due}원\n수정: {result.revision_count}회\n범위 변경: {result.scope_change_count}건\n납품: {result.delivery_count}건\n검수: {result.review_count}건\n외부 비용: {result.third_party_costs}원\n합의 감액: {result.deductions}원\n{contract}\n{flags}\n{context}\n{review}"

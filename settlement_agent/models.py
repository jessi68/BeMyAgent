"""Domain objects; extraction is untrusted input, calculation is not."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

EventType = Literal[
    "base_work", "extra_work", "revision_request", "payment", "due_date",
    "scope_change", "delivery", "review", "expense", "deduction", "approval",
]


@dataclass(frozen=True)
class AXProjectContext:
    project_type: str = "ax"
    business_goal: str | None = None
    success_metrics: tuple[str, ...] = ()
    acceptance_criteria: tuple[str, ...] = ()
    data_dependencies: tuple[str, ...] = ()
    access_dependencies: tuple[str, ...] = ()
    maintenance_scope: str | None = None
    third_party_cost_owner: str | None = None


@dataclass(frozen=True)
class ContractRules:
    base_fee: Decimal | None = None
    included_revisions: int = 0
    revision_fee: Decimal = Decimal("0")
    extra_rates: dict[str, Decimal] = field(default_factory=dict)
    tax_rate: Decimal = Decimal("0")
    due_date: date | None = None
    scope_description: str | None = None
    contract_signed: bool | None = None
    project: AXProjectContext | None = None
    response_sla_days: int | None = 2


@dataclass(frozen=True)
class SettlementEvent:
    event_type: EventType
    source_id: str
    evidence: str
    confidence: Decimal
    amount: Decimal | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    work_kind: str | None = None
    occurred_on: date | None = None
    occurred_at: datetime | None = None
    event_hash: str = ""
    status: str | None = None
    deadline: date | None = None
    accepted: bool | None = None
    category: str | None = None


@dataclass(frozen=True)
class ReviewItem:
    source_id: str
    reason: str
    question: str
    evidence: str
    event_hash: str = ""


@dataclass(frozen=True)
class ContextFinding:
    source_id: str
    category: str
    confidence: Decimal
    evidence: str
    related_source_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class LedgerLine:
    source_id: str
    label: str
    amount: Decimal
    event_hash: str


@dataclass
class SettlementResult:
    confirmed_subtotal: Decimal = Decimal("0")
    tax: Decimal = Decimal("0")
    confirmed_total: Decimal = Decimal("0")
    paid: Decimal = Decimal("0")
    balance_due: Decimal = Decimal("0")
    revision_count: int = 0
    overdue_days: int | None = None
    ledger: list[LedgerLine] = field(default_factory=list)
    needs_review: list[ReviewItem] = field(default_factory=list)
    duplicate_event_hashes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    contract_issues: list[str] = field(default_factory=list)
    scope_change_count: int = 0
    delivery_count: int = 0
    review_count: int = 0
    third_party_costs: Decimal = Decimal("0")
    deductions: Decimal = Decimal("0")
    dispute_flags: list[str] = field(default_factory=list)
    context_findings: list[ContextFinding] = field(default_factory=list)
    reminder_suggestions: list[str] = field(default_factory=list)
    draft: str = ""


def decimal(value: Any) -> Decimal:
    if value is None:
        raise ValueError("missing decimal")
    return Decimal(str(value))

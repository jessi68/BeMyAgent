"""Project lifecycle extraction and risk detection for KakaoTalk evidence."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable

from .kakao import KakaoMessage


STAGE_ORDER = (
    "lead_received", "quote_negotiating", "kickoff", "project_confirmed",
    "schedule_agreed", "contract_signed", "deposit_paid", "in_progress",
    "draft_delivered", "revision_requested", "final_approved", "invoice_issued",
    "balance_paid", "source_delivered", "delivery_confirmed", "completed",
)


@dataclass(frozen=True)
class ProjectEvent:
    stage: str
    source_id: str
    evidence: str
    occurred_at: datetime | None = None


@dataclass(frozen=True)
class ProjectRisk:
    risk_type: str
    message: str
    evidence_ids: tuple[str, ...] = ()


@dataclass
class ProjectTimeline:
    current_stage: str = "unknown"
    timeline: list[ProjectEvent] = field(default_factory=list)
    revision_rounds: int = 0
    risks: list[ProjectRisk] = field(default_factory=list)
    missing_steps: list[str] = field(default_factory=list)


_STAGE_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("lead_received", ("의뢰", "문의", "포트폴리오")),
    ("quote_negotiating", ("견적", "비용", "가격", "기간 협의")),
    ("kickoff", ("킥오프", "착수 미팅", "미팅")),
    ("project_confirmed", ("진행 확정", "진행하기로", "진행하겠습니다")),
    ("schedule_agreed", ("일정 협의", "업무 범위", "업무스콥", "스콥")),
    ("contract_signed", ("계약서 서명", "서명 완료", "계약 완료")),
    ("deposit_paid", ("선금", "착수금", "계약금")),
    ("draft_delivered", ("시안", "초안", "PoC", "POC", "프로토타입", "데모", "중간 산출물")),
    ("revision_requested", ("수정", "보완", "변경 요청")),
    ("final_approved", ("최종 승인", "최종 확정", "이대로 확정", "이대로 진행")),
    ("invoice_issued", ("세금계산서", "계산서", "청구서")),
    ("balance_paid", ("잔금", "잔액", "잔금 입금")),
    ("source_delivered", ("원본", "소스코드", "소스", "최종 파일", "최종본")),
    ("delivery_confirmed", ("납품확인서", "납품 확인", "수령 확인", "납품 완료")),
)


def extract_project_events(messages: Iterable[KakaoMessage]) -> list[ProjectEvent]:
    events: list[ProjectEvent] = []
    for message in messages:
        matched: set[str] = set()
        for stage, keywords in _STAGE_KEYWORDS:
            if stage in matched or not any(keyword in message.text for keyword in keywords):
                continue
            events.append(ProjectEvent(stage, message.source_id, message.text, message.occurred_at))
            matched.add(stage)
    return events


def build_timeline(
    messages: Iterable[KakaoMessage],
    *,
    included_revisions: int | None = None,
    source_file_after_approval: bool = True,
    delivery_confirmation_required: bool = True,
) -> ProjectTimeline:
    events = extract_project_events(messages)
    result = ProjectTimeline(timeline=events)
    if not events:
        result.missing_steps.append("의뢰 또는 견적 협의 증거")
        return result

    result.current_stage = events[-1].stage
    revision_events = [event for event in events if event.stage == "revision_requested"]
    result.revision_rounds = len(revision_events)

    def ids(stage: str) -> tuple[str, ...]:
        return tuple(event.source_id for event in events if event.stage == stage)

    if included_revisions is not None and result.revision_rounds > included_revisions:
        result.risks.append(ProjectRisk("revision_overage", f"계약상 무료 수정 {included_revisions}회를 초과했습니다.", ids("revision_requested")))

    approved_at = next((index for index, event in enumerate(events) if event.stage == "final_approved"), None)
    source_at = next((index for index, event in enumerate(events) if event.stage == "source_delivered"), None)
    if source_at is not None and approved_at is None and source_file_after_approval:
        result.risks.append(ProjectRisk("source_file_before_approval", "최종 승인 전 원본·소스 전달 기록이 있습니다.", ids("source_delivered")))
        result.missing_steps.append("최종 승인 증거")
    elif source_at is not None and approved_at is not None and source_at < approved_at and source_file_after_approval:
        result.risks.append(ProjectRisk("source_file_before_approval", "최종 승인 전에 원본·소스가 전달되었습니다.", ids("source_delivered")))

    if any(event.stage == "draft_delivered" for event in events) and not any(event.stage == "final_approved" for event in events):
        result.missing_steps.append("최종 승인 증거")
    if any(event.stage == "final_approved" for event in events) and not any(event.stage == "balance_paid" for event in events):
        result.missing_steps.append("잔금 입금 증거")
    if any(event.stage == "source_delivered" for event in events) and delivery_confirmation_required and not any(event.stage == "delivery_confirmed" for event in events):
        result.risks.append(ProjectRisk("delivery_confirmation_missing", "최종 파일 전달 후 납품확인서 또는 수령 확인이 없습니다.", ids("source_delivered")))
        result.missing_steps.append("납품확인서 또는 수령 확인")
    return result

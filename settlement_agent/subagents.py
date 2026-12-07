"""Cafe operating sub-agent orchestration.

These are role-separated deterministic workers, not separate LLM calls. Keeping the
workers pure makes the endpoint replayable and leaves a clean seam for a future
model provider if the task later needs natural-language generation.
"""
from __future__ import annotations

from typing import Any


SUBAGENT_ORDER = ("sales", "finance_planning", "marketing")


def _has_data(args: dict[str, Any], *keys: str) -> bool:
    status = args.get("data_status") if isinstance(args.get("data_status"), dict) else {}
    return any(status.get(key) or args.get(key) not in (None, "") for key in keys)


def _sales_agent(args: dict[str, Any], hypotheses: list[dict[str, Any]]) -> dict[str, Any]:
    verified_nearby = bool(args.get("nearby_verified")) and bool(str(args.get("nearby_context") or "").strip())
    missing = []
    if not _has_data(args, "sales_history", "sales_data"):
        missing.append("시간대별 매출·주문 자료")
    if not verified_nearby:
        missing.append("사용자 확인을 마친 주변 카페·유동 정보")
    return {
        "id": "sales",
        "name": "영업 서브에이전트",
        "role": "시간대 수요·주문·주변 카페를 연결해 영업 병목을 찾음",
        "status": "ready" if not missing else "needs_data",
        "focus": ["시간대별 매출", "객단가", "주문 수", "주변 카페"],
        "hypothesis_ids": [item["id"] for item in hypotheses[:1]],
        "missing": missing,
        "next_actions": ["시간대별 매출과 주변 유동을 같은 기간으로 대조"],
    }


def _finance_planning_agent(args: dict[str, Any], economics: dict[str, Any], hypotheses: list[dict[str, Any]]) -> dict[str, Any]:
    unit = economics.get("unit")
    products = economics.get("products", [])
    missing = list(economics.get("missing", []))
    return {
        "id": "finance_planning",
        "name": "재무기획 서브에이전트",
        "role": "카페의 단위경제성·손익분기·메뉴별 공헌이익을 계산",
        "status": "calculated" if unit or products or economics.get("acquisition") else "needs_data",
        "focus": ["공헌이익", "손익분기점", "고정비", "메뉴별 마진"],
        "hypothesis_ids": [item["id"] for item in hypotheses[1:2]],
        "missing": missing,
        "next_actions": ["메뉴별 판매량·원가·포장·플랫폼 수수료를 분리"],
        "calculation": {
            "unit": unit,
            "products": products,
            "acquisition": economics.get("acquisition"),
        },
    }


def _marketing_agent(args: dict[str, Any], hypotheses: list[dict[str, Any]]) -> dict[str, Any]:
    pain_points = set(args.get("pain_points", []))
    if "가격 인상 어려움" in pain_points or "원가 상승" in pain_points:
        action = "기존 가격은 유지하고 고마진 세트 또는 프리미엄 메뉴 1개를 2주 시험"
        metric = "객단가·공헌이익·재구매율"
    elif "온라인 판매 검토" in pain_points:
        action = "대표 구움과자 또는 원두 상품 1개만 예약·픽업·배송으로 2주 시험"
        metric = "주문 수·단위 마진·재구매"
    else:
        action = "한산 시간대 고객층 전용 세트·예약·포장 상품 1개를 2주 시험"
        metric = "한산 시간대 주문·할인 후 이익·재방문"
    return {
        "id": "marketing",
        "name": "마케팅 서브에이전트",
        "role": "카페 고객·상품·시간대별 소규모 실험을 설계",
        "status": "ready",
        "focus": ["고객층", "상품 제안", "시간대", "재방문"],
        "hypothesis_ids": [item["id"] for item in hypotheses[2:3]],
        "missing": [],
        "next_actions": [action],
        "experiment_metric": metric,
    }


def build_subagent_outputs(
    args: dict[str, Any],
    economics: dict[str, Any],
    hypotheses: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Run the three role workers in a fixed order with shared inputs."""
    workers = (
        _sales_agent(args, hypotheses),
        _finance_planning_agent(args, economics, hypotheses),
        _marketing_agent(args, hypotheses),
    )
    return list(workers)


def orchestrate_consultant_advice(
    review: dict[str, Any],
    workers: list[dict[str, Any]],
    args: dict[str, Any],
    economics: dict[str, Any],
) -> dict[str, Any]:
    """Delegate advice to relevant workers, then produce one coordinated experiment."""
    signals = set(review.get("signals") or [])
    assignment_rules = {
        "value_ladder": ("finance_planning", "marketing"),
        "online_pilot": ("sales", "finance_planning", "marketing"),
        "local_time_slot": ("sales", "marketing"),
        "menu_margin": ("finance_planning", "marketing"),
    }
    assigned_ids: set[str] = set()
    for signal in signals:
        assigned_ids.update(assignment_rules.get(signal, ()))
    if not assigned_ids:
        assigned_ids = {"sales", "finance_planning", "marketing"}

    opinions: list[dict[str, Any]] = []
    for worker in workers:
        worker_id = worker["id"]
        if worker_id not in assigned_ids:
            continue
        if worker_id == "sales":
            opinion = {
                "worker_id": worker_id,
                "decision": "수요·시간대 데이터 확인 후 제한적으로 시험",
                "checks": ["시간대별 주문 수", "주변 고객·경쟁 카페", "재구매 신호"],
                "status": "needs_data" if worker.get("missing") else "ready",
            }
        elif worker_id == "finance_planning":
            opinion = {
                "worker_id": worker_id,
                "decision": "공헌이익·손익분기·추가 비용을 계산한 뒤 시험",
                "checks": ["메뉴별 원가", "포장·배송·플랫폼 수수료", "할인 후 공헌이익"],
                "status": worker.get("status", "needs_data"),
            }
        else:
            opinion = {
                "worker_id": worker_id,
                "decision": "고객·상품·메시지를 하나만 정해 2주 실험",
                "checks": ["객단가", "주문·재방문", "고객 반응"],
                "status": worker.get("status", "ready"),
            }
        opinions.append(opinion)

    conflicts = list(review.get("conflicts") or [])
    if any(item["worker_id"] == "finance_planning" and item["status"] == "needs_data" for item in opinions):
        conflicts.append("재무기획 서브에이전트의 계산 자료가 부족해 수익성 확정은 보류합니다.")

    advice_text = str(review.get("advice") or "")
    if any(word in advice_text for word in ("환불", "보상", "법률", "해고", "세금", "고객에게 보내")):
        conflict_type = "safety"
        winning_basis = "risk_policy"
        resolution = "사람 검토 전 실행 차단"
        human_review_required = True
    elif any(word in " ".join(conflicts) for word in ("공헌이익", "CAC", "손익", "마진", "수익성")):
        conflict_type = "numeric"
        winning_basis = "deterministic_calculation"
        resolution = "Python 재계산 후 손실이면 실험 보류"
        human_review_required = False
    elif conflicts:
        conflict_type = "evidence"
        winning_basis = "source_freshness_and_user_verification"
        resolution = "추가 자료 요청 후 재판정"
        human_review_required = True
    else:
        conflict_type = "strategy" if review.get("signals") else "none"
        winning_basis = "reversibility_and_cost"
        resolution = "사장님 승인 후 최소 범위 2주 실험" if conflict_type == "strategy" else "충돌 없음"
        human_review_required = False

    decision = "실험 보류 후 추가 자료 요청" if conflict_type == "evidence" else (
        "사람 검토 전 실행 차단" if conflict_type == "safety" else
        "사장님 승인 후 2주 실험"
    )
    positions = [{"source": "consultant", "position": advice_text}]
    positions.extend(opinions)
    return {
        **review,
        "orchestrator": {
            "name": "운영 오케스트레이터",
            "status": "needs_review" if conflicts else "ready_for_owner_approval",
            "assigned_worker_ids": [worker["worker_id"] for worker in opinions],
            "worker_opinions": opinions,
            "positions": positions,
            "conflicts": conflicts,
            "conflict_type": conflict_type,
            "winning_basis": winning_basis,
            "resolution": resolution,
            "human_review_required": human_review_required,
            "decision": decision,
            "rule": "영업·재무기획·마케팅 의견을 모두 모은 뒤 한 가지 실험만 제안",
        },
        "conflicts": conflicts,
        "evidence_status": "needs_verification" if conflicts else review.get("evidence_status"),
    }

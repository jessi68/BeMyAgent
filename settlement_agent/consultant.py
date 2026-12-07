"""Consultant-advice review and experiment conversion for cafe operations."""
from __future__ import annotations

from typing import Any


def review_consultant_advice(
    args: dict[str, Any],
    economics: dict[str, Any],
    hypotheses: list[dict[str, Any]],
    current_experiment: dict[str, Any] | None,
) -> dict[str, Any] | None:
    advice = str(args.get("consultant_advice") or "").strip()
    if not advice:
        return None

    lowered = advice.lower()
    signals: list[str] = []
    if any(word in lowered for word in ("프리미엄", "가격", "세트", "객단가", "고급화")):
        signals.append("value_ladder")
    if any(word in lowered for word in ("온라인", "배송", "구움과자", "원두", "예약판매")):
        signals.append("online_pilot")
    if any(word in lowered for word in ("시간대", "오후", "피크", "한산", "영업시간")):
        signals.append("local_time_slot")
    if any(word in lowered for word in ("메뉴", "원가", "마진", "원재료")):
        signals.append("menu_margin")

    matched_hypotheses = []
    for item in hypotheses:
        text = " ".join(str(item.get(key, "")) for key in ("hypothesis", "evidence", "verification_method")).lower()
        if any(token in text for token in ("가격", "원가", "마진", "시간대", "온라인")) and any(
            signal in text or signal in signals for signal in signals
        ):
            matched_hypotheses.append(item.get("id"))

    conflicts: list[str] = []
    if "online_pilot" in signals:
        acquisition = economics.get("acquisition") or {}
        if acquisition.get("status") == "적자 위험":
            conflicts.append("현재 고객획득비용(CAC)과 공헌이익 기준으로 온라인 확대 조언은 적자 위험과 충돌합니다.")
        if args.get("delivery_possible") is False:
            conflicts.append("배송 불가 입력과 온라인·배송 조언이 충돌합니다.")
    if "value_ladder" in signals:
        products = economics.get("products") or []
        if any(float(item.get("contribution_margin", 0)) < 0 for item in products):
            conflicts.append("공헌이익이 음수인 상품이 있어 가격·프리미엄 확대 전에 원가 재검토가 필요합니다.")

    if "online_pilot" in signals:
        experiment = {
            "id": "consultant_online_pilot",
            "duration": "2주",
            "action": "컨설턴트 조언을 반영해 대표 상품 1개만 예약·픽업·배송으로 시험",
            "success_criteria": ["주문 5건 이상", "포장·배송비 차감 후 단위 마진 양수", "재주문 또는 재구매 신호 확인"],
            "stop_criteria": ["단위 마진 0 이하", "배송·CS 부담으로 매장 운영 차질", "광고비 포함 손실"],
            "next_decision": "성공하면 상품·채널을 단계적으로 확대하고, 실패하면 조언을 보류하고 오프라인 개선으로 전환",
        }
    elif "value_ladder" in signals:
        experiment = {
            "id": "consultant_value_ladder",
            "duration": "2주",
            "action": "컨설턴트 조언을 반영해 고마진 세트 또는 프리미엄 메뉴 1개만 시험",
            "success_criteria": ["객단가 10% 이상 상승", "공헌이익이 기존보다 감소하지 않음", "대표 메뉴 재구매율 유지"],
            "stop_criteria": ["판매량은 늘지만 실제 이익 감소", "기존 대표 메뉴 판매 급감", "추가 운영이 인건비 증가"],
            "next_decision": "성공하면 대표 메뉴로 확대하고, 실패하면 조언을 수정하거나 중단",
        }
    elif "local_time_slot" in signals:
        experiment = {
            "id": "consultant_time_slot",
            "duration": "2주",
            "action": "컨설턴트 조언의 시간대 전략을 한산 시간대 1곳에만 적용",
            "success_criteria": ["해당 시간대 주문 증가", "할인 후 건당 이익 유지", "재방문 의향 확인"],
            "stop_criteria": ["추가 매출보다 할인·인건비가 큼", "피크타임 운영에 지장", "반복 구매 없음"],
            "next_decision": "성공하면 시간대를 확대하고, 실패하면 고객·상품 가설을 변경",
        }
    else:
        experiment = {
            "id": "consultant_single_change",
            "duration": "2주",
            "action": "컨설턴트 조언 중 비용이 가장 낮고 되돌릴 수 있는 변경 1개만 시험",
            "success_criteria": ["사전 지표 대비 핵심 지표 개선", "추가 비용보다 이익 증가가 큼"],
            "stop_criteria": ["지표 개선 없음", "손실 발생", "운영 부담 증가"],
            "next_decision": "성공하면 확대하고, 실패하면 조언을 보류하고 다른 가설을 시험",
        }

    return {
        "source": "consultant_advice",
        "advice": advice,
        "signals": signals,
        "matched_hypothesis_ids": matched_hypotheses,
        "conflicts": conflicts,
        "evidence_status": "partially_supported" if matched_hypotheses and not conflicts else "needs_verification",
        "verification": [
            "컨설턴트 조언의 전제와 적용 대상 메뉴·시간대를 확인",
            "실험 전후 매출·주문수·객단가·공헌이익을 같은 기간 기준으로 기록",
            "사장님이 실험 시작과 결과를 직접 확인",
        ],
        "experiment": experiment,
        "owner_confirmation_required": True,
        "not_a_fact": "컨설턴트 조언은 외부 의견이며 Agent가 검증하기 전에는 사실이나 정답으로 취급하지 않습니다.",
    }

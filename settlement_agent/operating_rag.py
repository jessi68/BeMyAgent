"""Deterministic operating playbooks retrieved with a small local RAG index.

The index is intentionally local and versioned in code so endpoint replays are
stable; external facts are never presented as verified business data.
"""
from __future__ import annotations

import re
from typing import Any

from .context import EvidenceDocument, LocalEvidenceRetriever


def _terms(value: str) -> set[str]:
    return {item for item in re.findall(r"[가-힣A-Za-z0-9]+", str(value).lower()) if len(item) > 1}


def _relevance(query: str, text: str) -> int:
    return len(_terms(query) & _terms(text))


_PLAYBOOKS = {
    "카페": {
        "label": "카페 운영 플레이북",
        "metrics": ["시간대별 매출", "객단가", "재방문율", "메뉴별 공헌이익", "폐기율", "좌석 회전"],
        "hypotheses": [
            ("시간대 수요 불일치", "한산 시간대의 수요와 영업·인력 배치가 맞지 않을 수 있다.", "시간대별 매출·주문 수와 주변 유동을 같은 기간으로 대조"),
            ("메뉴 믹스·마진 문제", "판매량이 높은 메뉴가 실제 이익을 만들지 못할 수 있다.", "메뉴별 판매량에서 원재료·포장·플랫폼 수수료를 차감해 공헌이익 비교"),
            ("재방문 장치 부족", "첫 방문은 있으나 재방문 이유가 약할 수 있다.", "신규·재방문 고객을 구분하고 2주간 쿠폰·예약·세트의 재방문율 비교"),
        ],
    },
    "음식점": {
        "label": "음식점 운영 플레이북",
        "metrics": ["테이블 회전", "객단가", "식재료 원가율", "배달 공헌이익", "피크타임 인건비", "재방문율"],
        "hypotheses": [
            ("채널별 공헌이익 문제", "배달 매출이 늘어도 수수료·포장·광고비 차감 후 이익이 낮을 수 있다.", "매장·포장·배달을 채널별 주문당 공헌이익으로 비교"),
            ("피크타임 병목", "수요가 있는 시간대에 조리·좌석·인력 병목으로 주문을 놓칠 수 있다.", "시간대별 주문 수·대기시간·인건비를 함께 기록"),
            ("메뉴 원가·믹스 문제", "저마진 메뉴 비중이 높아 매출 증가가 이익으로 연결되지 않을 수 있다.", "메뉴별 판매량·원가·조리시간을 비교"),
        ],
    },
    "식당": {
        "label": "식당 운영 플레이북",
        "metrics": ["테이블 회전", "객단가", "식재료 원가율", "배달 공헌이익", "피크타임 인건비", "재방문율"],
        "hypotheses": [
            ("채널별 공헌이익 문제", "배달 매출이 늘어도 수수료·포장·광고비 차감 후 이익이 낮을 수 있다.", "매장·포장·배달을 채널별 주문당 공헌이익으로 비교"),
            ("피크타임 병목", "수요가 있는 시간대에 조리·좌석·인력 병목으로 주문을 놓칠 수 있다.", "시간대별 주문 수·대기시간·인건비를 함께 기록"),
            ("메뉴 원가·믹스 문제", "저마진 메뉴 비중이 높아 매출 증가가 이익으로 연결되지 않을 수 있다.", "메뉴별 판매량·원가·조리시간을 비교"),
        ],
    },
    "미용실": {
        "label": "미용실 운영 플레이북",
        "metrics": ["예약률", "노쇼율", "재방문 주기", "시술별 객단가", "시술 소요시간", "인건비"],
        "hypotheses": [
            ("예약 슬롯 활용 문제", "예약률이 낮거나 노쇼가 많아 유효 가동시간이 부족할 수 있다.", "시간대별 예약률·노쇼율·당일 빈 슬롯을 기록"),
            ("시술별 수익성 문제", "객단가가 높은 시술이 소요시간·인건비를 고려하면 저수익일 수 있다.", "시술별 공헌이익을 소요시간당 금액으로 비교"),
            ("재방문 주기 문제", "첫 시술 후 다음 예약으로 이어지는 장치가 약할 수 있다.", "시술 유형별 재예약률과 평균 재방문일을 비교"),
        ],
    },
    "쇼핑몰": {
        "label": "쇼핑몰 운영 플레이북",
        "metrics": ["유입수", "구매전환율", "객단가", "광고비", "반품률", "배송비"],
        "hypotheses": [
            ("전환 병목", "유입은 있으나 상품·가격·상세페이지 문제로 구매 전환이 낮을 수 있다.", "채널별 유입·장바구니·구매 전환율을 비교"),
            ("광고 단위경제성 문제", "광고 매출이 늘어도 CAC가 허용 공헌이익을 초과할 수 있다.", "채널별 CAC와 주문당 공헌이익을 비교"),
            ("반품·배송 비용 문제", "반품과 배송비가 매출 증가분의 이익을 잠식할 수 있다.", "상품별 반품률과 배송·반품 비용을 차감해 순공헌이익 계산"),
        ],
    },
}
_DEFAULT = {
    "label": "소상공인 운영 플레이북",
    "metrics": ["유입", "구매전환", "객단가", "재방문", "변동원가", "고정비"],
    "hypotheses": [
        ("유입·전환 병목", "고객 유입 또는 구매 전환 중 한 단계가 병목일 수 있다.", "유입수·문의·구매수를 같은 기간으로 기록해 전환율 계산"),
        ("단위경제성 문제", "매출은 있어도 변동비와 고정비를 감안하면 이익이 낮을 수 있다.", "주문당 공헌이익과 월 고정비를 분리해 계산"),
        ("재방문 부족", "신규 고객 확보 비용이 재방문 가치보다 높을 수 있다.", "신규·재방문 비중과 재방문까지 걸린 기간을 비교"),
    ],
}


def _playbook_for(industry: str) -> dict[str, Any]:
    # MVP policy: the retrieved operating knowledge base is cafe-only.
    return _PLAYBOOKS["카페"]


def retrieve_operating_playbook(industry: str, query: str = "", top_k: int = 1) -> dict[str, Any]:
    """Retrieve an industry playbook with stable token-overlap scoring."""
    target = _playbook_for(industry)
    documents = [
        EvidenceDocument(
            f"playbook:{key}",
            f"{value['label']} 지표: {'·'.join(value['metrics'])}. "
            + " ".join(item[1] + " 확인: " + item[2] for item in value["hypotheses"]),
        )
        for key, value in sorted(_PLAYBOOKS.items())
        if key == "카페"
    ]
    found = LocalEvidenceRetriever(documents).search(f"{industry} {query}", top_k=max(1, top_k))
    return {
        "source": "local_rag",
        "query": f"{industry} {query}".strip(),
        "documents": [{"source_id": item.source_id, "text": item.text, "relevance": _relevance(f"{industry} {query}", item.text)} for item in found],
        "playbook": {
            "label": target["label"],
            "metrics": list(target["metrics"]),
            "source_id": found[0].source_id if found else "playbook:카페",
        },
    }


def build_hypotheses(args: dict[str, Any], rag: dict[str, Any]) -> list[dict[str, Any]]:
    """Turn playbook suggestions into evidence-bounded, testable hypotheses."""
    industry = str(args.get("industry", ""))
    target = _playbook_for(industry)
    data_status = args.get("data_status") if isinstance(args.get("data_status"), dict) else {}
    nearby_verified = bool(args.get("nearby_verified")) and bool(str(args.get("nearby_context") or "").strip())
    nearby = args.get("nearby_competitor_count")
    available = [key for key, value in data_status.items() if value]
    result = []
    for index, (title, statement, method) in enumerate(target["hypotheses"], 1):
        evidence: list[str] = []
        statuses: list[str] = []
        if "시간대" in method or "유입" in method:
            if data_status.get("sales_history") or args.get("sales_history") or args.get("sales_data"):
                evidence.append("사용자가 매출 자료 연결을 표시함")
                statuses.append("provided")
            else:
                evidence.append("시간대별 매출 자료가 없어 확인 전 가설임")
                statuses.append("missing")
            if nearby_verified:
                evidence.append("사용자가 주소 기반 주변 후보를 확인함")
                statuses.append("provided")
            elif args.get("nearby_candidates"):
                evidence.append("주소 기반 후보는 검색됐지만 사용자 확인 전임")
                statuses.append("candidate")
        elif "메뉴" in method or "상품" in method or "공헌이익" in method:
            if args.get("products") or data_status.get("item_sales_cost"):
                evidence.append("상품·메뉴별 판매·원가 자료가 있음")
                statuses.append("provided")
            else:
                evidence.append("상품별 판매·원가 자료가 없어 확인 전 가설임")
                statuses.append("missing")
        else:
            if data_status.get("customer_repeat") or args.get("repeat_rate"):
                evidence.append("재방문 자료가 있음")
                statuses.append("provided")
            else:
                evidence.append("재방문 자료가 없어 확인 전 가설임")
                statuses.append("missing")
        if nearby is not None:
            evidence.append(f"사용자 입력 경쟁점 수: {nearby}곳")
            statuses.append("user_reported")
        result.append({
            "id": f"hypothesis_{index}",
            "hypothesis": f"{title}: {statement}",
            "evidence": evidence,
            "evidence_status": "provided" if "provided" in statuses else ("candidate" if "candidate" in statuses else "missing"),
            "verification_method": method,
            "priority": index,
            "rag_source": rag["playbook"]["source_id"],
            "available_data_keys": available,
        })
    return result


def evaluate_experiment_result(args: dict[str, Any]) -> dict[str, Any]:
    """Evaluate owner-reported experiment numbers without pretending to verify them."""
    experiment_id = str(args.get("experiment_id") or "").strip()
    result = args.get("result") if isinstance(args.get("result"), dict) else {}
    baseline = args.get("baseline") if isinstance(args.get("baseline"), dict) else {}
    if not experiment_id:
        raise ValueError("experiment_id is required")
    if not result:
        raise ValueError("result must be an object with measured metrics")
    evidence = [f"사장님 입력 실험 결과: {experiment_id}"]
    missing = []
    status = "insufficient_data"
    next_decision = "매출·주문수·객단가·공헌이익 중 실험 전후 비교값을 입력"
    margin_keys = ("contribution_margin", "unit_margin", "profit", "operating_profit")
    if any(key in result for key in margin_keys):
        if any(key in result and float(result[key]) < 0 for key in margin_keys):
            status = "stop"
            evidence.append("입력 결과에서 이익 지표가 0보다 작음")
            next_decision = "실험을 중단하고 가격·원가·수수료·인건비 중 손실 원인을 재검토"
        elif baseline and any(key in baseline and key in result and float(result[key]) > float(baseline[key]) for key in margin_keys):
            status = "success"
            evidence.append("기준값보다 이익 지표가 개선됨")
            next_decision = "같은 조건을 더 많은 상품·시간대에 확대하되 2주 후 재검증"
        else:
            status = "partial"
            evidence.append("이익 지표는 입력됐으나 기준값 대비 개선 여부가 불충분함")
            next_decision = "긍정 신호가 난 요소만 유지하고 가격·원가·채널 가설을 다시 나눠 시험"
    else:
        missing.append("contribution_margin 또는 profit")
    for key in ("sales", "orders", "repeat_rate"):
        if key not in result:
            missing.append(key)
    return {
        "experiment_id": experiment_id,
        "status": status,
        "evidence": evidence,
        "missing": missing,
        "next_decision": next_decision,
        "source": "user_reported",
        "requires_owner_confirmation": True,
    }

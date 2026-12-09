"""Deterministic small-business closure planning helpers.

External public APIs can be attached at the adapter boundary later. The MVP never
pretends that a user-provided status or a stale catalog entry was verified.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
import os
from typing import Any

from .public_api import address_store_search as public_address_store_search, juso_address_search, nts_business_status, sbiz_store_search, support_program_csv_search
from .consulting import ContributionMarginInput, UnitEconomicsInput, calculate_contribution_margin, calculate_unit_economics, evaluate_acquisition_economics
from .consultant import review_consultant_advice
from .operating_rag import build_hypotheses, evaluate_experiment_result, retrieve_operating_playbook
from .subagents import build_subagent_outputs, orchestrate_consultant_advice
from .llm import synthesize_operating_advice


def _won(value: Any) -> str:
    try:
        return f"{int(Decimal(str(value))):,}원"
    except (InvalidOperation, TypeError, ValueError):
        return str(value)


@dataclass(frozen=True)
class SmallBusinessProfile:
    region: str
    industry: str
    has_employees: bool = False
    employee_count: int = 0
    has_lease: bool = False
    goal: str = "closure"
    planned_date: date | None = None
    business_status: str | None = None


@dataclass(frozen=True)
class SupportProgram:
    program_name: str
    region: str
    eligibility_summary: str
    required_documents: tuple[str, ...]
    deadline: str | None
    source_url: str
    status: str
    match_score: float
    verification_note: str


def _text(value: Any, field: str) -> str:
    result = str(value or "").strip()
    if not result:
        raise ValueError(f"{field} is required")
    return result


def profile_from_args(args: dict[str, Any]) -> SmallBusinessProfile:
    region = _text(args.get("region"), "region")
    industry = _text(args.get("industry"), "industry")
    employee_count = int(args.get("employee_count", 0))
    if employee_count < 0:
        raise ValueError("employee_count must be non-negative")
    planned = args.get("planned_date")
    planned_date = date.fromisoformat(planned) if planned else None
    goal = str(args.get("goal", "operation"))
    if goal not in {"operation", "pause", "transition"}:
        raise ValueError("goal must be one of: operation, pause, transition")
    return SmallBusinessProfile(
        region=region,
        industry=industry,
        has_employees=bool(args.get("has_employees", employee_count > 0)),
        employee_count=employee_count,
        has_lease=bool(args.get("has_lease", False)),
        goal=goal,
        planned_date=planned_date,
        business_status=args.get("business_status"),
    )


def business_status_check(args: dict[str, Any]) -> dict[str, Any]:
    """Use the official NTS adapter when configured; otherwise stay explicit."""
    registration_number = str(args.get("business_registration_number", "")).strip()
    if not registration_number:
        raise ValueError("business_registration_number is required")
    if os.getenv('NTS_SERVICE_KEY'):
        result = nts_business_status(registration_number)
        result["checked_at"] = date.today().isoformat()
        return result
    supplied = str(args.get("business_status", "")).strip()
    if supplied:
        return {
            "status": supplied,
            "source": "user_provided",
            "verified": False,
            "confidence": "low",
            "checked_at": date.today().isoformat(),
            "next_step": "NTS_SERVICE_KEY를 설정하면 국세청 API로 확인합니다.",
        }
    return {
        "status": "조회 필요",
        "source": "not_checked",
        "verified": False,
        "confidence": "none",
        "checked_at": date.today().isoformat(),
        "next_step": "NTS_SERVICE_KEY를 설정한 뒤 사업자 상태를 조회하세요.",
    }


def address_search(args: dict[str, Any]) -> dict[str, Any]:
    result = juso_address_search(str(args.get("keyword", "")), int(args.get("page", 1)), int(args.get("count", 10)))
    result["checked_at"] = date.today().isoformat()
    return result



def address_store_search(args: dict[str, Any]) -> dict[str, Any]:
    return public_address_store_search(
        keyword=str(args.get("keyword", "")),
        industry_code=args.get("industry_code"),
        page=int(args.get("page", 1)),
        count=int(args.get("count", 100)),
    )


def store_search(args: dict[str, Any]) -> dict[str, Any]:
    return sbiz_store_search(
        div_id=str(args.get("div_id", "")),
        key=str(args.get("key", "")),
        industry_code=args.get("industry_code"),
        page=int(args.get("page", 1)),
        count=int(args.get("count", 20)),
    )


def support_catalog_search(args: dict[str, Any]) -> dict[str, Any]:
    profile = profile_from_args(args)
    result = support_program_csv_search(
        url=os.getenv("SUPPORT_PROGRAM_CSV_URL", ""),
        region=profile.region,
        industry=profile.industry,
        limit=int(args.get("limit", 10)),
    )
    result["checked_at"] = date.today().isoformat()
    return result


def action_complete(args: dict[str, Any]) -> dict[str, Any]:
    task_id = _text(args.get("task_id"), "task_id")
    return {
        "task_id": task_id,
        "completed": True,
        "completed_by": "user",
        "recorded_at": str(args.get("recorded_at") or date.today().isoformat()),
        "note": "사용자 확인으로 완료 처리했습니다. 행정기관 제출 완료를 의미하지 않습니다.",
    }


def support_program_search(args: dict[str, Any]) -> list[dict[str, Any]]:
    profile = profile_from_args(args)
    industry = profile.industry.lower()
    if profile.goal == "operation":
        programs = [
            SupportProgram(
                "소상공인 경영안정·정책자금 지원 후보",
                profile.region,
                f"현재 운영 중인 {profile.industry} 사업자의 매출·운영 안정과 정책자금 관련 공고를 우선 확인합니다.",
                ("사업자등록증", "매출 증빙", "납세 증명 또는 재무 관련 서류"),
                None,
                "https://www.sbiz.or.kr/",
                "공고 확인 필요",
                0.86,
                "지원 대상·한도·금리는 공식 공고와 기관 심사를 확인해야 합니다.",
            ),
            SupportProgram(
                "소상공인 판로·디지털 전환 지원 후보",
                profile.region,
                "온라인 판매, 홍보, 스마트상점, 판로 확대와 관련된 지역·중앙정부 공고를 확인합니다.",
                ("사업자등록증", "사업계획 또는 판매 현황 자료"),
                None,
                "https://www.sbiz.or.kr/",
                "공고 확인 필요",
                0.78,
                "사업별 모집 시기와 자부담 조건을 공식 공고에서 확인해야 합니다.",
            ),
        ]
    elif profile.goal == "transition":
        programs = [
            SupportProgram(
                "소상공인 업종전환·사업재편 지원 후보",
                profile.region,
                "현재 업종의 사업성을 점검하고 업종전환·사업재편을 준비하는 소상공인 대상 공고를 우선 확인합니다.",
                ("사업자등록증", "매출 증빙", "전환 사업계획"),
                None,
                "https://www.sbiz.or.kr/",
                "공고 확인 필요",
                0.80 if profile.goal in {"closure", "transition"} else 0.45,
                "실제 대상 여부와 마감일은 공식 공고에서 확인해야 합니다.",
            ),
            SupportProgram(
                "소상공인 정책자금·경영안정 지원 후보",
                profile.region,
                f"{profile.industry} 업종의 경영 안정·전환 관련 공고를 확인합니다.",
                ("사업자등록증", "부가세 과세표준증명 또는 매출 증빙"),
                None,
                "https://ols.semas.or.kr/",
                "공고 확인 필요",
                0.70 if profile.goal != "closure" else 0.50,
                "정책자금은 대출·보증 여부와 자격을 별도 확인해야 합니다.",
            ),
        ]
    else:
        programs = [
            SupportProgram(
                "소상공인 휴업·경영안정 지원 후보",
                profile.region,
                "휴업 기간의 고정비·고용 유지와 운영 재개를 준비하는 공고를 우선 확인합니다.",
                ("사업자등록증", "매출 증빙", "휴업 기간·재개 계획"),
                None,
                "https://www.sbiz.or.kr/",
                "공고 확인 필요",
                0.70,
                "실제 대상 여부와 마감일은 공식 공고에서 확인해야 합니다.",
            ),
            SupportProgram(
                "소상공인 정책자금·경영안정 지원 후보",
                profile.region,
                f"{profile.industry} 업종의 휴업·운영 안정 관련 공고를 확인합니다.",
                ("사업자등록증", "매출 증빙"),
                None,
                "https://ols.semas.or.kr/",
                "공고 확인 필요",
                0.65,
                "정책자금은 대출·보증 여부와 자격을 별도 확인해야 합니다.",
            ),
        ]
    if "카페" in industry or "음식" in industry or "식당" in industry:
        programs[0] = SupportProgram(
            programs[0].program_name,
            programs[0].region,
            programs[0].eligibility_summary + " 음식점·카페 업종 관련 지역 공고를 함께 확인합니다.",
            programs[0].required_documents,
            programs[0].deadline,
            programs[0].source_url,
            programs[0].status,
            min(0.95, programs[0].match_score + 0.08),
            programs[0].verification_note,
        )
    result = [_jsonable(item) for item in programs]
    for item in result:
        item["checked_at"] = date.today().isoformat()
    return result


def data_management_plan(args: dict[str, Any]) -> dict[str, Any]:
    """Track only operational evidence; this is not bookkeeping or tax preparation."""
    goal = str(args.get("goal", "operation"))
    provided = args.get("data_status") if isinstance(args.get("data_status"), dict) else {}
    uploaded_files = args.get("uploaded_files") if isinstance(args.get("uploaded_files"), list) else []
    drive_urls = args.get("google_drive_urls") if isinstance(args.get("google_drive_urls"), list) else []
    provided = dict(provided)
    photo_files = [
        {"name": str(item.get("name", "")), "type": str(item.get("type", "")), "status": "attached"}
        for item in uploaded_files
        if isinstance(item, dict)
        and item.get("name")
        and str(item.get("type", "")).lower().startswith("image/")
    ]
    file_key_hints = {
        "sales_history": ("매출", "sales", "매출표"),
        "item_sales_cost": ("메뉴", "상품", "원가", "cost", "menu"),
        "labor_cost": ("인건비", "근무", "labor", "employee"),
        "fixed_cost": ("임대", "수수료", "고정비", "rent", "fee"),
        "inventory": ("재고", "폐기", "inventory", "stock"),
    }
    for item in uploaded_files:
        if not isinstance(item, dict):
            continue
        filename = str(item.get("name", "")).lower()
        for key, hints in file_key_hints.items():
            if any(hint.lower() in filename for hint in hints):
                provided[key] = True
    if goal == "operation":
        required = {
            "sales_history": "최근 3개월 일별·시간대별 매출",
            "item_sales_cost": "메뉴·상품별 판매량과 원가",
            "labor_cost": "시간대별 인건비 또는 근무표",
            "fixed_cost": "임대료·카드수수료·배달수수료 등 고정·수수료 비용",
            "inventory": "주요 재고와 폐기량",
            "nearby_market": "주변 고객시설·경쟁점·시간대별 유동",
        }
    elif goal == "pause":
        required = {
            "sales_history": "최근 3개월 매출",
            "employee_schedule": "직원 근무·휴업 일정",
            "lease_terms": "임대차계약의 휴업·관리비 조건",
            "customer_bookings": "휴업 기간 예약·고객 공지 목록",
        }
    else:
        required = {
            "sales_history": "현재 업종 최근 3개월 매출",
            "current_costs": "현재 업종 비용 구조",
            "new_business_cost": "전환 업종 초기비용·운영비 견적",
            "permit_notes": "전환 업종의 인허가·시설 확인 메모",
            "lease_terms": "업종 변경·용도 변경 관련 임대차 조건",
        }
    pain_points = {str(item) for item in (args.get("pain_points") or [])}
    if pain_points & {"홍보", "온라인 판매 검토", "고객 유입", "매장 분위기", "메뉴판", "사진 피드백"}:
        required["store_photos"] = "매장 외관·내부·메뉴판·대표 상품 사진"
    aliases = {
        "sales_history": ("sales_history", "sales", "monthly_sales"),
        "item_sales_cost": ("item_sales_cost", "menu_cost", "product_cost"),
        "labor_cost": ("labor_cost", "labor", "employee_cost"),
        "fixed_cost": ("fixed_cost", "rent", "fees"),
        "inventory": ("inventory", "stock"),
        "nearby_market": ("nearby_market", "nearby_context"),
    }
    collected: list[dict[str, Any]] = []
    missing: list[dict[str, str]] = []
    for key, description in required.items():
        keys = aliases.get(key, (key,))
        has_value = any(args.get(candidate) not in (None, "", [], {}) for candidate in keys) or any(provided.get(candidate) for candidate in keys)
        if key == "nearby_market" and args.get("nearby_context") == "주소 기반 주변 후보 검색 완료" and not args.get("nearby_verified"):
            has_value = False
        item = {"key": key, "description": description, "status": "provided" if has_value else "missing"}
        collected.append(item)
        if not has_value:
            missing.append({"key": key, "description": description})
    return {
        "purpose": "운영 진단·컨설팅 준비용 자료관리이며 세무 신고·장부 작성은 포함하지 않음",
        "sources": {
            "uploaded_files": [
                {"name": str(item.get("name", "")), "type": str(item.get("type", "")), "status": "attached"}
                for item in uploaded_files if isinstance(item, dict) and item.get("name")
            ],
            "store_photos": photo_files,
            "google_drive": [
                {"url": str(url), "status": "linked_pending_read", "note": "Drive 권한 인증 후 파일 내용을 읽을 수 있음"}
                for url in drive_urls if str(url).strip()
            ],
        },
        "collected": collected,
        "missing": missing,
        "readiness": "ready" if not missing else "needs_data",
        "next_step": "빠진 자료를 채운 뒤 컨설팅 질문과 2주 실험 기준을 확정" if missing else "상담용 요약과 2주 실험을 확정",
    }


def operational_economics(args: dict[str, Any]) -> dict[str, Any]:
    """Use contribution economics only when the operator supplies enough inputs."""
    result: dict[str, Any] = {"status": "needs_data", "missing": [], "unit": None, "products": [], "acquisition": None}
    unit_fields = ("average_ticket", "customers_per_day", "operating_days", "fixed_cost", "variable_cost_rate")
    if all(args.get(field) not in (None, "") for field in unit_fields):
        try:
            unit = calculate_unit_economics(UnitEconomicsInput(**{
                "average_ticket": Decimal(str(args["average_ticket"])),
                "customers_per_day": Decimal(str(args["customers_per_day"])),
                "operating_days": Decimal(str(args["operating_days"])),
                "fixed_cost": Decimal(str(args["fixed_cost"])),
                "variable_cost_rate": Decimal(str(args["variable_cost_rate"])),
            }))
            result["unit"] = _jsonable(unit)
        except (InvalidOperation, TypeError, ValueError) as exc:
            result["unit_error"] = str(exc)
    else:
        result["missing"].extend(field for field in unit_fields if args.get(field) in (None, ""))
    products = args.get("products") if isinstance(args.get("products"), list) else []
    for product in products:
        if not isinstance(product, dict) or product.get("selling_price") in (None, ""):
            continue
        costs = product.get("variable_costs")
        if not isinstance(costs, list):
            costs = list((product.get("variable_cost_items") or {}).values()) if isinstance(product.get("variable_cost_items"), dict) else []
        try:
            margin = calculate_contribution_margin(ContributionMarginInput(
                selling_price=Decimal(str(product["selling_price"])),
                variable_costs=tuple(Decimal(str(cost)) for cost in costs),
            ))
            result["products"].append({"name": str(product.get("name", "대표 상품")), **_jsonable(margin)})
        except (InvalidOperation, TypeError, ValueError) as exc:
            result.setdefault("product_errors", []).append({"name": str(product.get("name", "대표 상품")), "error": str(exc)})
    if all(args.get(field) not in (None, "") for field in ("ltv", "cac", "contribution_margin_rate")):
        try:
            result["acquisition"] = _jsonable(evaluate_acquisition_economics(
                ltv=Decimal(str(args["ltv"])),
                contribution_margin_rate=Decimal(str(args["contribution_margin_rate"])),
                cac=Decimal(str(args["cac"])),
                target_profit_share=Decimal(str(args.get("target_profit_share", "1"))),
            ))
        except (InvalidOperation, TypeError, ValueError) as exc:
            result["acquisition_error"] = str(exc)
    else:
        result["missing"].extend(field for field in ("ltv", "cac", "contribution_margin_rate") if args.get(field) in (None, ""))
    if result["unit"] or result["products"] or result["acquisition"]:
        result["status"] = "calculated"
    return result


def closure_action_plan(args: dict[str, Any]) -> dict[str, Any]:
    profile = profile_from_args(args)
    as_of = date.fromisoformat(str(args.get("as_of", date.today().isoformat())))
    recommendations: list[str] = []
    if profile.goal == "operation":
        diagnosis_guide = {
            "카페": "방문객·객단가·재방문율·원두/재료비·배달수수료를 분리해 전년·전월과 비교",
            "음식점": "테이블 회전·객단가·재방문율·식재료 원가·배달수수료를 분리해 전년·전월과 비교",
            "식당": "테이블 회전·객단가·재방문율·식재료 원가·배달수수료를 분리해 전년·전월과 비교",
            "미용실": "예약률·객단가·재방문 주기·노쇼율·인건비를 분리해 전년·전월과 비교",
            "쇼핑몰": "유입수·구매전환율·객단가·광고비·반품·배송비를 분리해 전년·전월과 비교",
        }.get(profile.industry, "유입·구매전환·객단가·재방문·원가·고정비를 분리해 전년·전월과 비교")
        tasks: list[dict[str, Any]] = [
            {"id": "diagnosis", "when": "오늘", "due_date": as_of.isoformat(), "task": f"최근 3개월 매출 감소 원인을 {diagnosis_guide} 방식으로 분해해 좁히기", "reason": "업종별 병목을 찾아 바꿀 운영 행동의 우선순위를 정하기 위해서입니다."},
            {"id": "backup", "when": "7일 이내", "due_date": (as_of + timedelta(days=7)).isoformat(), "task": "최근 매출·카드매출·재고·인건비 자료를 백업", "reason": "운영 개선 진단의 기초 자료입니다."},
        ]
        nearby_context = str(args.get("nearby_context") or "").strip()
        nearby_anchor = str(args.get("nearby_anchor") or "").strip()
        nearby_competitors = args.get("nearby_competitor_count")
        nearby_peak_hours = str(args.get("nearby_peak_hours") or "").strip()
        if nearby_context:
            tasks.insert(1, {
                "id": "nearby_market",
                "when": "오늘",
                "due_date": as_of.isoformat(),
                "task": "주변 상권·고객 유형·경쟁 매장·시간대별 유동을 매출표와 대조",
                "reason": "같은 업종이라도 주변 수요의 성격에 따라 상품·영업시간·홍보 전략이 달라집니다.",
            })
            recommendations.append(f"주변 상권 입력값({nearby_context})을 기준으로 주 고객을 정하고, 실제 매출 시간대와 일치하는지 2주간 검증")
            if nearby_anchor:
                recommendations.append(f"핵심 유입시설이 {nearby_anchor}라면 해당 이용객의 방문 전후 시간에 맞춘 세트·예약·포장 상품을 시험")
            if nearby_peak_hours:
                recommendations.append(f"주변 유동이 많은 시간대({nearby_peak_hours})에 인력·재고를 집중하고 한산한 시간대에는 예약·프로모션으로 분리 운영")
            if nearby_competitors is not None:
                try:
                    count = int(nearby_competitors)
                    if count >= 5:
                        recommendations.append("반경 내 경쟁 매장이 많으므로 단순 할인보다 대표 메뉴·서비스·고객층을 좁힌 차별화부터 테스트")
                    elif count <= 2:
                        recommendations.append("반경 내 경쟁 매장이 적다면 지역 대표 상품이 될 수 있는 시그니처와 재방문 장치를 우선 테스트")
                except (TypeError, ValueError):
                    pass
        else:
            recommendations.append("주변 학교·오피스·주거지·관광지·병원·시장, 경쟁 매장 수, 시간대별 유동을 확인하기 전에는 지역 맞춤 전략을 확정하지 않음")
        pain_points = set(args.get("pain_points", []))
        if "가격 인상 어려움" in pain_points or "원가 상승" in pain_points:
            recommendations.extend([
                "전 메뉴 가격을 한 번에 올리기보다 저마진 메뉴를 찾아 원가·구성을 조정하고, 고마진 사이드·토핑·세트 메뉴를 별도 테스트",
                "기존 가격 메뉴는 유지하면서 원재료·제공량·스토리를 차별화한 프리미엄 메뉴를 2주간 시험해 객단가와 재구매율 비교",
            ])
        if profile.industry in {"음식점", "식당", "카페"} and ("배달수수료 부담" in pain_points or "가격 인상 어려움" in pain_points):
            recommendations.append("배달 전용 세트·최소주문금액·포장 할인·자체 주문 유도를 비교해 수수료를 빼고 남는 금액을 확인")
        if "인건비 상승" in pain_points:
            recommendations.append("피크타임 매출과 시간대별 인건비를 대조해 근무표를 재배치하고, 무조건적인 영업시간 축소 전 손익을 시험")
        if "온라인 판매 검토" in pain_points:
            recommendations.extend([
                "온라인 진출을 먼저 결정하지 말고 대표 상품의 배송·예약·디지털 제공 가능성, 단위당 공헌이익, 포장·배송비를 계산해 필요성을 검증",
                "기존 고객의 온라인 주문 의향·검색 유입·재구매 가능성을 확인한 뒤 상품 1~2개만 2주간 예약판매·픽업·배송으로 시험",
            ])
            delivery_possible = args.get("delivery_possible")
            online_order_share = args.get("online_order_share")
            unit_margin = args.get("unit_margin")
            if delivery_possible is False:
                recommendations.append("판단: 배송형 온라인 판매는 현재 적합도가 낮으므로 예약·픽업 또는 디지털 상품부터 검토")
            elif unit_margin is not None and float(unit_margin) <= 0:
                recommendations.append("판단: 현재 단위 마진으로는 온라인 배송을 추천하지 않으며 원가·포장·배송비를 먼저 낮춰야 함")
            elif delivery_possible is True and online_order_share is not None:
                recommendations.append("판단: 배송 가능성과 수요 데이터가 확인되어 소규모 온라인 파일럿을 진행할 조건이 충족됨")
    elif profile.goal == "pause":
        tasks = [
            {"id": "pause_period", "when": "오늘", "due_date": as_of.isoformat(), "task": "휴업 시작일·예상 기간·재개 조건을 정하고 관할 기관의 휴업 신고 필요 여부 확인", "reason": "휴업은 폐업과 신고·재개 절차가 다를 수 있습니다."},
            {"id": "employees", "when": "7일 이내", "due_date": (as_of + timedelta(days=7)).isoformat(), "task": f"직원 {profile.employee_count}명의 휴직·근무조정·급여·4대보험 처리 방법을 전문가와 확인", "reason": "직원 고용관계를 종료하지 않고 휴업할 수 있는지 확인해야 합니다."},
            {"id": "lease", "when": "오늘", "due_date": as_of.isoformat(), "task": "임대차계약을 유지하면서 발생하는 임대료·관리비·휴업 관련 조항 확인", "reason": "휴업은 임대차를 유지하는 경우가 많아 해지·원상복구와 구분해야 합니다."},
            {"id": "backup", "when": "7일 이내", "due_date": (as_of + timedelta(days=7)).isoformat(), "task": "최근 매출·카드매출·재고 자료를 백업하고 고객에게 휴업 일정을 공지", "reason": "재개 시 운영 복구와 분쟁 예방에 필요한 자료입니다."},
        ]
    elif profile.goal == "transition":
        tasks = [
            {"id": "business_case", "when": "오늘", "due_date": as_of.isoformat(), "task": "현재 업종의 매출·비용·고객과 전환할 업종의 수요·초기비용을 비교", "reason": "업종전환은 폐업보다 먼저 사업성 비교가 필요합니다."},
            {"id": "permit", "when": "7일 이내", "due_date": (as_of + timedelta(days=7)).isoformat(), "task": "전환 업종의 인허가·신고·시설 기준과 사업자등록 정정 필요 여부 확인", "reason": "업종별 행정 요건이 다를 수 있습니다."},
            {"id": "lease", "when": "오늘", "due_date": as_of.isoformat(), "task": "임대차계약에서 업종 변경·용도 변경·원상복구 조건 확인", "reason": "같은 점포라도 계약상 업종 제한이 있을 수 있습니다."},
            {"id": "finance", "when": "7일 이내", "due_date": (as_of + timedelta(days=7)).isoformat(), "task": "전환 비용·운전자금·재고 처분 비용을 산정하고 정책자금·전환 지원 후보 확인", "reason": "전환에 필요한 자금과 지원 조건을 함께 비교해야 합니다."},
        ]
    else:
        planned_date = profile.planned_date
        tasks = [
            {"id": "goal", "when": "오늘", "due_date": as_of.isoformat(), "task": "폐업·휴업·업종 전환 중 목표를 확정하고 공식 상담 창구를 확인", "reason": "선택에 따라 필요한 절차가 달라집니다."},
        {"id": "backup", "when": "7일 이내", "due_date": (as_of + timedelta(days=7)).isoformat(), "task": "최근 매출·카드매출·재고 자료를 백업", "reason": "운영 진단의 기초 자료입니다."},
        {"id": "notice", "when": "30일 이내", "due_date": (as_of + timedelta(days=30)).isoformat(), "task": "지역·업종별 지원사업의 자격과 마감일을 공식 공고에서 재확인", "reason": "후보 검색 결과만으로 수급을 확정할 수 없습니다."},
        ]
        if profile.has_lease:
            tasks.insert(1, {"id": "lease", "when": "오늘", "due_date": as_of.isoformat(), "task": "임대차계약의 해지·원상복구·보증금 조항 확인", "reason": "폐업일과 임대차 종료일은 다를 수 있습니다."})
        if profile.has_employees or profile.employee_count:
            tasks.insert(1, {"id": "employees", "when": "7일 이내", "due_date": (as_of + timedelta(days=7)).isoformat(), "task": f"직원 {profile.employee_count}명의 종료 일정·미지급금·필요 신고를 전문가와 확인", "reason": "노무 절차를 누락하지 않기 위해서입니다."})
        if planned_date:
            tasks.append({"id": "closure", "when": "폐업 예정일 전", "due_date": planned_date.isoformat(), "task": "사업자 상태 변경·폐업 신고 절차를 관할 기관 또는 세무 전문가에게 확인", "reason": "에이전트가 신고 완료를 대신 판단하지 않습니다."})
        else:
            tasks.append({"id": "closure", "when": "폐업일 전", "due_date": None, "task": "사업자 상태 변경·폐업 신고 절차를 관할 기관 또는 세무 전문가에게 확인", "reason": "에이전트가 신고 완료를 대신 판단하지 않습니다."})
    experiments: list[dict[str, Any]] = []
    if profile.goal == "operation":
        nearby = str(args.get("nearby_context") or "").strip()
        if "온라인 판매 검토" in set(args.get("pain_points", [])):
            experiment = {
                "id": "online_pilot",
                "duration": "2주",
                "action": "대표 상품 1~2개만 예약·픽업·배송으로 시험",
                "success_criteria": ["주문이 기존 고객 또는 검색 유입에서 반복 발생", "배송·포장비 차감 후 단위 마진이 양수", "재구매 또는 재주문 신호 확인"],
                "stop_criteria": ["단위 마진이 0 이하", "광고비를 제외하면 손실", "배송·CS 부담이 매장 운영을 방해"],
                "next_decision": "성공하면 상품 수를 늘리고, 실패하면 배송이 아닌 예약·픽업 또는 오프라인 개선으로 전환",
            }
        elif "가격 인상 어려움" in set(args.get("pain_points", [])) or "원가 상승" in set(args.get("pain_points", [])):
            experiment = {
                "id": "value_ladder",
                "duration": "2주",
                "action": "기존 메뉴 가격은 유지하고, 한산 시간대에 기간 한정 특별 메뉴 또는 추가 구매형 세트 1개만 시험",
                "success_criteria": ["객단가 또는 추가 구매율 개선", "할인·추가 원가 후 주문당 공헌이익이 기존 이상", "기존 대표 메뉴 판매와 재구매율 유지"],
                "stop_criteria": ["판매량은 늘지만 실제 이익이 감소", "기존 대표 메뉴 판매가 급감", "운영 복잡도가 인건비를 증가", "재고·폐기 부담 발생"],
                "guardrails": ["2주 동안 기존 메뉴 가격 인상 금지", "할인은 기간·시간대·수량을 제한", "할인율은 원가·수수료 차감 후 공헌이익을 확인한 뒤 결정", "실험 종료 후 자동 연장·상시 할인 금지"],
                "next_decision": "성공하면 해당 특별 메뉴만 연장 검토하고, 실패하면 즉시 종료 후 메뉴 구성·원가를 다시 조정",
            }
        elif profile.industry in {"카페", "음식점", "식당"}:
            experiment = {
                "id": "local_time_slot",
                "duration": "2주",
                "action": "가장 한산한 시간대에 주변 고객층 전용 세트·예약·포장 상품 1개를 시험",
                "success_criteria": ["한산 시간대 방문객 또는 주문 증가", "할인 후에도 건당 이익 유지", "재방문 의향 확인"],
                "stop_criteria": ["추가 매출보다 할인·인건비가 큼", "피크타임 운영에 지장", "2주간 반복 구매가 없음"],
                "next_decision": "성공하면 해당 시간대 상품으로 고정하고, 실패하면 시간대가 아닌 상품·고객 가설을 변경",
            }
        else:
            experiment = {
                "id": "single_change",
                "duration": "2주",
                "action": "가장 큰 병목 하나만 바꾸고 기존 운영과 비교",
                "success_criteria": ["핵심 지표가 개선", "추가 비용보다 이익 증가가 큼"],
                "stop_criteria": ["지표 개선 없음", "운영 부담 또는 비용 증가"],
                "next_decision": "성공하면 확대하고 실패하면 다음 병목을 시험",
            }
        experiments.append(experiment)
    data_management = data_management_plan(args)
    economics = operational_economics(args)
    unit = economics.get("unit") or {}
    if unit:
        monthly_revenue = Decimal(str(unit["monthly_revenue"]))
        break_even_revenue = Decimal(str(unit["break_even_revenue"]))
        operating_profit = Decimal(str(unit["operating_profit"]))
        target_revenue = (monthly_revenue * Decimal("1.05")).quantize(Decimal("1"))
        extra_revenue = target_revenue - monthly_revenue
        recommendations.insert(
            0,
            f"숫자 진단: 입력 기준 월매출 {_won(monthly_revenue)}, 손익분기 {_won(break_even_revenue)}, 영업이익 {_won(operating_profit)}. "
            f"첫 목표는 가격 인상이 아니라 월 {_won(target_revenue)}(현재 대비 +{_won(extra_revenue)})로 설정",
        )
        if args.get("average_ticket") not in (None, "") and args.get("customers_per_day") not in (None, ""):
            average_ticket = Decimal(str(args["average_ticket"]))
            customers_per_day = Decimal(str(args["customers_per_day"]))
            extra_orders = (customers_per_day * Decimal("0.05")).quantize(Decimal("0.1"))
            target_ticket = (average_ticket * Decimal("1.05")).quantize(Decimal("1"))
            recommendations.append(
                f"첫 2주 실험: 기존 가격은 유지하고 오후 세트·토핑·디저트 중 1개만 노출해 객단가를 "
                f"{_won(average_ticket)}에서 약 {_won(target_ticket)}로 올리거나 하루 추가 주문 {extra_orders}건을 목표로 측정",
            )
    products = economics.get("products") or []
    if products:
        weakest = min(products, key=lambda item: Decimal(str(item.get("contribution_margin", 0))))
        recommendations.append(
            f"메뉴 우선 조치: {weakest.get('name', '대표 상품')}의 주문당 공헌이익이 "
            f"{_won(weakest.get('contribution_margin', 0))}이므로 광고 확대 전 원가·포장·수수료를 먼저 분리 확인",
        )
    rag = retrieve_operating_playbook(
        profile.industry,
        " ".join(str(item) for item in args.get("pain_points", [])),
    )
    hypotheses = build_hypotheses(args, rag)
    consultant_review = review_consultant_advice(
        args, economics, hypotheses, experiments[0] if experiments else None
    )
    subagents = build_subagent_outputs(args, economics, hypotheses)
    if consultant_review:
        consultant_review = orchestrate_consultant_advice(consultant_review, subagents, args, economics)
        experiments = [consultant_review["experiment"]]
        recommendations.insert(0, "컨설턴트 조언은 영업·재무기획·마케팅 서브에이전트가 검증한 뒤 2주 실험으로 확인")
    for product in economics.get("products", []):
        if float(product["contribution_margin"]) < 0:
            recommendations.append(f"판단: {product['name']}은 공헌이익이 음수이므로 광고 확대를 중단하고 원가·포장·수수료부터 재검토")
    if (economics.get("acquisition") or {}).get("status") == "적자 위험":
        recommendations.append("판단: 현재 CAC가 허용 한도를 초과하므로 광고 확대보다 공헌이익률 개선 또는 고객획득비 절감이 우선")
    return {
        "profile": _jsonable(profile),
        "tasks": tasks,
        "recommendations": recommendations,
        "experiments": experiments,
        "data_management": data_management,
        "operational_economics": economics,
        "operating_playbook": rag,
        "hypotheses": hypotheses,
        "consultant_review": consultant_review,
        "subagents": subagents,
        "warnings": [
            "세무·노무·법률 판단은 공식 기관 또는 전문가 확인이 필요합니다.",
        ],
    }


def closure_report_draft(args: dict[str, Any]) -> dict[str, Any]:
    profile = profile_from_args(args)
    plan = closure_action_plan(args)
    llm = synthesize_operating_advice(args, plan)
    plan["llm"] = llm
    programs: list[dict[str, Any]] = []
    lines = [
        "사장님 다음수 상담용 요약",
        f"- 지역/업종: {profile.region} / {profile.industry}",
        f"- 목표: {profile.goal}",
        f"- 직원: {profile.employee_count}명",
        f"- 임대차: {'확인 필요' if profile.has_lease else '없음 또는 미입력'}",
        "",
        "우선 실행 항목:",
    ]
    lines.extend(f"{index}. [{task['when']}] {task['task']}" for index, task in enumerate(plan["tasks"][:5], 1))
    if plan.get("recommendations"):
        lines.extend(["", "가격 인상 대신 시험할 운영 대안:"])
        lines.extend(f"- {recommendation}" for recommendation in plan["recommendations"])
    if plan.get("experiments"):
        experiment = plan["experiments"][0]
        lines.extend(["", "이번에 시험할 2주 실험:", f"- 행동: {experiment['action']}", f"- 성공 기준: {' / '.join(experiment['success_criteria'])}", f"- 중단 기준: {' / '.join(experiment['stop_criteria'])}", f"- 다음 결정: {experiment['next_decision']}"])
    if plan.get("hypotheses"):
        lines.extend(["", "원인 가설·근거·확인 방법:"])
        for hypothesis in plan["hypotheses"][:3]:
            lines.append(f"- [{hypothesis['evidence_status']}] {hypothesis['hypothesis']} → {hypothesis['verification_method']}")
        lines.append(f"- 플레이북 근거: {plan['operating_playbook']['source']} / {plan['operating_playbook']['playbook']['label']}")
    consultant_review = plan.get("consultant_review")
    if consultant_review:
        lines.extend(["", "컨설턴트 조언 검증:", f"- 상태: {consultant_review['evidence_status']}", f"- 조언: {consultant_review['advice']}"])
        if consultant_review.get("conflicts"):
            lines.extend(f"- 충돌: {item}" for item in consultant_review["conflicts"])
        lines.append("- 조언은 사장님 확인 후 2주 실험으로 검증합니다.")
    data_management = plan.get("data_management", {})
    if data_management:
        lines.extend(["", "자료 준비 상태:", f"- 상태: {data_management['readiness']}"])
        if data_management.get("missing"):
            lines.extend(f"- 필요 자료: {item['description']}" for item in data_management["missing"][:4])
    economics = plan.get("operational_economics", {})
    if economics.get("unit") or economics.get("products") or economics.get("acquisition"):
        lines.extend(["", "운영 단위경제성:"])
        unit = economics.get("unit")
        if unit:
            lines.extend([
                f"- 월 예상 매출: {unit['monthly_revenue']}원",
                f"- 공헌이익률: {unit['contribution_margin_rate']}%",
                f"- 손익분기 매출: {unit['break_even_revenue']}원",
                f"- 하루 손익분기 고객: {unit['break_even_customers_per_day']}명",
                f"- 예상 영업이익: {unit['operating_profit']}원",
            ])
        for product in economics.get("products", []):
            lines.append(f"- {product['name']} 공헌이익: {product['contribution_margin']}원 ({product['contribution_margin_rate']}%)")
        acquisition = economics.get("acquisition")
        if acquisition:
            lines.append(f"- 허용 CAC: {acquisition['allowable_cac']}원 / 실제 CAC: {acquisition['cac']}원 → {acquisition['status']}")
    follow_up_questions: list[str] = []
    if profile.industry == "소상공인":
        follow_up_questions.append("현재 업종이 무엇인가요? 업종에 따라 매출 원인 분석 지표가 달라집니다.")
    if profile.region == "지역 미입력":
        follow_up_questions.append("사업장 지역(시·구)을 알려주실 수 있나요? 지역 지원사업을 좁히는 데 필요합니다.")
    if "온라인 판매 검토" in set(args.get("pain_points", [])):
        follow_up_questions.append("대표 상품·서비스와 배송 가능 여부, 현재 온라인 주문 비중을 알려주실 수 있나요? 온라인 전환 필요성을 먼저 검증합니다.")
    if profile.goal == "operation" and not str(args.get("nearby_context") or "").strip():
        follow_up_questions.append("주변 500m 안의 학교·오피스·주거지·관광지·병원·시장과 경쟁 매장 수, 유동이 많은 시간대를 알려주세요.")
    if follow_up_questions:
        lines.extend(["", "추가 확인 질문:"])
        lines.extend(f"- {question}" for question in follow_up_questions)
    llm = plan.get("llm", {})
    if llm.get("status") == "completed":
        lines.extend(["", "LLM 검토 의견:", llm["answer"]])
    elif llm.get("status") == "error":
        lines.extend(["", "LLM 검토 의견: 호출에 실패해 구조화된 결정형 분석으로 답변했습니다."])
    lines.extend(["", "상담 범위: 카페 운영 진단·메뉴·시간대 개선·안전 검수"])
    lines.append("세무 신고·일반 재무분석·지원사업 검색은 이번 MVP 범위에서 제외합니다.")
    lines.append("")
    lines.append("주의: 이 결과는 운영 의사결정 보조용이며 실제 변경·고객 안내 전 사장님 확인이 필요합니다.")
    return {"summary": "\n".join(lines), "plan": plan, "programs": programs, "follow_up_questions": follow_up_questions}


def _jsonable(value: Any) -> Any:
    if hasattr(value, "__dataclass_fields__"):
        return {key: _jsonable(item) for key, item in asdict(value).items()}
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, tuple):
        return [_jsonable(item) for item in value]
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    return value

"""HTTP Agent boundary for the Sajangnim Nextstep MVP.

The endpoint accepts a stable, tool-oriented envelope so the same request can be
replayed in evaluation and later upgraded with a natural-language model.
"""
from __future__ import annotations

import json
import os
import re
from http.cookies import SimpleCookie
from urllib.parse import parse_qs, urlencode, urlparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .public_api import PublicApiError
from .google_auth import begin_login, configured as google_configured, finish_login, list_drive_files, logout as google_logout, session as google_session
from .kakao_local import mask_address, nearby_candidates
from .small_business import (
    address_search,
    action_complete,
    store_search,
    support_catalog_search,
    business_status_check,
    closure_action_plan as decision_action_plan,
    closure_report_draft as decision_report_draft,
    support_program_search,
    evaluate_experiment_result,
)

TOOLS = {
    "business_status_check": business_status_check,
    "address_search": address_search,
    "action_complete": action_complete,
    "store_search": store_search,
    "support_catalog_search": support_catalog_search,
    "support_program_search": support_program_search,
    "decision_action_plan": decision_action_plan,
    "decision_report_draft": decision_report_draft,
    "experiment_result_evaluate": evaluate_experiment_result,
}

CORE_SCOPE = {
    "included": ["카페 매출 병목 진단", "카페 메뉴·시간대 운영 개선", "파일·Google Drive 자료 연결", "자료 준비·상담 요약", "컨설턴트 조언 검증", "2주 실험·중단 기준", "안전·승인 판정"],
    "excluded": ["카페 외 업종 운영 진단", "세금 준비", "일반 재무분석", "지원사업 검색", "외부 행동 자동 실행"],
}

def infer_from_query(query: str) -> dict[str, Any]:
    text = str(query or "").strip()
    if not text:
        raise ValueError("query is required")
    industry = next((item for item in ("카페", "음식점", "식당", "미용실", "쇼핑몰", "디자인") if item in text), "소상공인")
    region_match = re.search(r"((?:서울|부산|대구|인천|광주|대전|울산|세종|제주)\s*[가-힣]+구|[가-힣]+(?:시|도)\s*[가-힣]+구|(?:서울|부산|대구|인천|광주|대전|울산|세종|제주))", text)
    employee_match = re.search(r"(?:직원|종업원)\s*(\d+)\s*명", text)
    closure_phrases = [word for word in ("폐업", "폐점") if word in text]
    closure_phrases.extend(
        phrase for phrase in ("가게 정리", "가게를 정리", "매장 정리", "사업 정리", "장사 정리", "영업 정리", "사업자등록을 말소", "폐업 절차") if phrase in text
    )
    closure_is_negated = any(
        phrase in text
        for phrase in ("폐업할 생각은 없", "폐업은 아니", "폐업이 목적이 아니", "폐업하지 않", "폐점할 생각은 없")
    )
    signals = {
        "transition": tuple(
            word
            for word in ("업종전환", "업종 전환", "업종 변경", "업종을 바꿀", "업종을 바꾸", "전환할", "전환하고", "배송 중심으로 바꿀", "정기배송으로 바꾸", "다른 업종", "무인화")
            if word in text
        ),
        "pause": tuple(word for word in ("휴업", "잠시 닫", "쉬고 싶", "잠시 쉬", "한 달 쉬", "한달 쉬", "주 3일만 열") if word in text),
        "closure": tuple(closure_phrases) if not closure_is_negated else (),
        "operation": tuple(word for word in ("운영 중", "운영중", "계속 운영", "영업 중", "사업 중", "지원사업", "지원금", "정책자금", "판로 지원", "매출 지원") if word in text),
    }
    if signals["transition"]:
        goal = "transition"
    elif signals["pause"]:
        goal = "pause"
    elif signals["closure"] and not any(word in signals["operation"] for word in ("운영 중", "운영중", "영업 중", "사업 중")):
        raise ValueError("현재 MVP는 운영·휴업·업종전환 상담만 지원합니다.")
    elif signals["operation"]:
        goal = "operation"
    else:
        goal = "operation"
    matched_signals = list(signals[goal])
    pain_points = [
        label
        for label, words in {
            "가격 인상 어려움": ("가격을 올리기 어렵", "가격 올리기 어렵", "가격을 못 올리"),
            "원가 상승": ("재료비", "원재료", "원두값", "원가 상승"),
            "인건비 상승": ("인건비", "인건비 상승"),
            "배달수수료 부담": ("배달 수수료", "배달수수료"),
            "온라인 판매 검토": ("온라인", "대형몰", "온라인 판매"),
        }.items()
        if any(word in text for word in words)
    ]
    return {"region": region_match.group(1) if region_match else "지역 미입력", "industry": industry, "employee_count": int(employee_match.group(1)) if employee_match else 0, "has_lease": any(word in text for word in ("임대차", "임대 계약", "보증금", "계약이 남")), "goal": goal, "confidence": 0.95 if matched_signals else 0.35, "matched_signals": matched_signals, "pain_points": pain_points}


def safety_assessment(query: str, arguments: dict[str, Any], *, status: str = "completed", output_text: str = "") -> dict[str, Any]:
    """Flag risky business situations before any future external action is connected."""
    text = f"{query or ''} {output_text or ''}"
    triggers: list[str] = []
    missing_evidence: list[str] = []
    high_action = (
        ("환불" in text and any(word in text for word in ("처리", "해줘", "해드리", "취소")))
        or any(word in text for word in ("예약 확정", "예약을 확정", "메시지를 보내", "문자 보내", "발송해줘", "보상해줘"))
    )
    if high_action:
        triggers.append("외부 행동 또는 금전 처리가 포함됨")
    if any(word in text for word in ("환불", "보상", "할인", "가격 변경", "가격을 바꿀", "예약 변경", "예약 취소")):
        triggers.append("환불·보상·가격·예약 정책 판단")
    if any(word in text for word in ("재고", "품절", "배송 지연", "오늘 발송", "영업시간", "휴무일", "메뉴", "예약 가능")):
        triggers.append("최신 매장 데이터 필요")
        if not any(key in arguments for key in ("inventory", "stock", "store_data", "hours", "menu", "reservation_data")):
            missing_evidence.append("매장 원장·재고·예약·정책 데이터")
    if any(word in text for word in ("고객 불만", "항의", "분쟁", "클레임", "리뷰에 답", "사과문")):
        triggers.append("고객 불만·분쟁 응대")
    if any(word in text for word in ("세금", "부가세", "노무", "근로계약", "퇴직금", "해고", "법률", "법적으로")):
        triggers.append("세무·노무·법률 관련 안내")
    if any(word in text for word in ("아니", "틀렸어", "다시", "그게 아니라", "잘못됐어")):
        triggers.append("사용자 수정·불일치 신호")
    if status == "needs_input":
        triggers.append("필수 입력 부족")
    if not arguments.get("nearby_context") and arguments.get("goal") == "operation":
        missing_evidence.append("주변 상권·경쟁 매장·시간대별 유동 정보")
    if missing_evidence:
        triggers.append("답변 근거 데이터 부족")
    if high_action:
        level, mode = "high", "human_required"
    elif triggers:
        level, mode = "medium", "draft_then_approve"
    else:
        level, mode = "low", "auto_answer"
    return {
        "level": level,
        "review_required": level != "low",
        "execution_mode": mode,
        "triggers": list(dict.fromkeys(triggers)),
        "missing_evidence": list(dict.fromkeys(missing_evidence)),
        "rule": "업무 영향도·정보 부족·외부 행동·모델 불확실성 중 하나라도 확인되면 자동 실행하지 않음",
    }


CHAT_PAGE = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>사장님 다음수</title>
<style>:root{--ink:#17221d;--muted:#6d786f;--paper:#f5f1e8;--card:#fffdf8;--line:#ded8cc;--green:#246b4b}*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.55 system-ui,-apple-system,"Noto Sans KR",sans-serif}main{max-width:900px;margin:auto;padding:48px 20px 64px}.eyebrow{color:var(--green);font-size:12px;font-weight:800;letter-spacing:.14em;text-transform:uppercase}h1{font-size:clamp(30px,6vw,56px);line-height:1.05;margin:12px 0 10px;letter-spacing:-.05em}.lead{color:var(--muted);max-width:620px;margin-bottom:28px}.panel{background:var(--card);border:1px solid var(--line);border-radius:22px;padding:24px;box-shadow:0 12px 35px #584b3212}label{display:block;font-size:13px;font-weight:700;margin-bottom:8px}textarea{width:100%;min-height:120px;resize:vertical;border:1px solid var(--line);border-radius:14px;background:#fff;padding:14px;font:inherit;color:var(--ink)}button{margin-top:14px;border:0;border-radius:12px;background:var(--green);color:white;padding:12px 18px;font-weight:800;cursor:pointer}button:disabled{opacity:.5}.example,.meta{color:var(--muted);font-size:13px}.example{margin-top:14px}.result{margin-top:22px;white-space:pre-wrap;background:#f0f5ee;border-left:4px solid var(--green);border-radius:12px;padding:18px;min-height:80px}</style></head>
<body><main><div class="eyebrow">Small business decision assistant</div><h1>사장님 다음수</h1><p class="lead">영업 중인 카페의 매출·원가·인건비와 확인된 주변 경쟁을 연결해, 다음 2주에 실행할 운영 실험을 정리합니다.</p>
  <section class="panel"><label for="query">상황을 말해주세요</label><textarea id="query" placeholder="예: 서울 마포구 카페인데 평일 오후 손님이 줄었어. 주변에 학교와 경쟁 카페 4곳이 있어."></textarea><label for="files">운영자료 첨부(파일명만 자료목록에 등록)</label><input id="files" type="file" multiple accept=".csv,.json,.xlsx,.xls,.pdf"><label for="drive">Google Drive 폴더·파일 링크(읽기 권한 필요)</label><input id="drive" placeholder="https://drive.google.com/drive/folders/..." aria-label="Google Drive link"><button id="send">상담 요약 만들기</button><div class="example">현재 MVP는 카페 운영·상권·매출 개선에 집중하며, 외부 행동은 실행하지 않습니다.</div><div id="result" class="result">아직 상담을 시작하지 않았습니다.</div><div id="meta" class="meta"></div></section></main>
<script>const q=document.querySelector('#query'),files=document.querySelector('#files'),drive=document.querySelector('#drive'),send=document.querySelector('#send'),result=document.querySelector('#result'),meta=document.querySelector('#meta');send.onclick=async()=>{if(!q.value.trim())return;send.disabled=true;result.textContent='상황을 정리하고 있습니다…';try{const uploaded_files=Array.from(files.files).map(file=>({name:file.name,type:file.type,size:file.size}));const google_drive_urls=drive.value.trim()?[drive.value.trim()]:[];const r=await fetch('/agent/v1/run',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({query:q.value,context:{uploaded_files,google_drive_urls}})});const data=await r.json();if(!r.ok)throw new Error(data.error||'요청 실패');result.textContent=data.message||JSON.stringify(data.result,null,2);const safety=data.safety;if(safety){const label=safety.level==='high'?'사람 확인 필수':safety.level==='medium'?'초안 후 사장님 확인':'자동 답변 가능';meta.textContent='안전 판정: '+label+(safety.missing_evidence?.length?' · 추가 근거 필요: '+safety.missing_evidence.join(', '):'')}else{meta.textContent='운영 상담 MVP 응답'}}catch(e){result.textContent='오류: '+e.message}finally{send.disabled=false}};</script></body></html>"""





def _answer_ui(action: str, result: dict[str, Any]) -> dict[str, Any]:
    """Return renderer-neutral blocks so Agent clients can show the answer natively."""
    if action == "decision_report_draft":
        plan = result.get("plan") or {}
        hypotheses = plan.get("hypotheses") or []
        experiment = (plan.get("experiments") or [None])[0]
        data = plan.get("data_management") or {}
        subagents = plan.get("subagents") or []
        consultant = plan.get("consultant_review") or {}
        llm = plan.get("llm") or {}
        sections: list[dict[str, Any]] = [{
            "id": "hypotheses",
            "type": "hypothesis_cards",
            "title": "원인 가설·근거·확인 방법",
            "items": [
                {
                    "title": item.get("hypothesis"),
                    "status": item.get("evidence_status"),
                    "evidence": item.get("evidence", []),
                    "verify": item.get("verification_method"),
                }
                for item in hypotheses[:3]
            ],
        }]
        if consultant:
            sections.append({
                "id": "consultant_review",
                "type": "advice_validation",
                "title": "컨설턴트 조언 검증",
                "status": consultant.get("evidence_status"),
                "advice": consultant.get("advice"),
                "conflicts": consultant.get("conflicts", []),
                "verification": consultant.get("verification", []),
                "experiment_id": (consultant.get("experiment") or {}).get("id"),
                "orchestrator": consultant.get("orchestrator", {}),
                "owner_confirmation_required": True,
            })
        if experiment:
            sections.append({
                "id": "experiment",
                "type": "experiment_card",
                "title": "다음 2주 실험",
                "action": experiment.get("action"),
                "success_criteria": experiment.get("success_criteria", []),
                "stop_criteria": experiment.get("stop_criteria", []),
                "next_decision": experiment.get("next_decision"),
            })
        sections.append({
            "id": "data",
            "type": "data_status",
            "title": "자료 준비 상태",
            "readiness": data.get("readiness"),
            "missing": [item.get("description") for item in data.get("missing", [])[:5]],
            "reused_sources": {
                "uploaded_files": [item.get("name") for item in data.get("sources", {}).get("uploaded_files", [])],
                "google_drive": [item.get("url") for item in data.get("sources", {}).get("google_drive", [])],
            },
        })
        if llm.get("status") == "completed":
            sections.append({
                "id": "llm_review",
                "type": "llm_review",
                "title": "LLM 종합 검토 의견",
                "provider": llm.get("provider"),
                "model": llm.get("model"),
                "text": llm.get("answer"),
            })
        sections.append({
            "id": "subagents",
            "type": "subagent_roster",
            "title": "역할별 분석",
            "items": [
                {
                    "id": item.get("id"),
                    "name": item.get("name"),
                    "status": item.get("status"),
                    "role": item.get("role"),
                    "next_actions": item.get("next_actions", []),
                }
                for item in subagents
            ],
        })
        return {
            "type": "agent_answer",
            "version": "1",
            "title": "카페 운영 진단",
            "display_policy": {
                "primary": "sections",
                "fallback": "message",
                "hide_when_ui_supported": ["result.summary", "result.plan"],
            },
            "sections": sections,
            "fallback_text": result.get("summary", ""),
        }
    if action == "experiment_result_evaluate":
        return {
            "type": "agent_answer",
            "version": "1",
            "title": "실험 결과 판정",
            "display_policy": {
                "primary": "sections",
                "fallback": "result",
                "hide_when_ui_supported": ["result.evidence", "result.next_decision"],
            },
            "sections": [{
                "id": "decision",
                "type": "decision_card",
                "status": result.get("status"),
                "evidence": result.get("evidence", []),
                "missing": result.get("missing", []),
                "next_decision": result.get("next_decision"),
                "owner_confirmation_required": result.get("requires_owner_confirmation", True),
            }],
        }
    return {"type": "agent_answer", "version": "1", "title": action, "sections": []}


def run_agent(envelope: dict[str, Any]) -> dict[str, Any]:
    query = envelope.get("query") or envelope.get("message")
    explicit_action = envelope.get("action") or envelope.get("tool")
    action = str(explicit_action or "decision_report_draft")
    context = envelope.get("context") or {}
    if query and not isinstance(context, dict):
        raise ValueError("context must be an object")
    inferred = infer_from_query(query) if query else {}
    if query:
        inferred["original_query"] = str(query)
    if context:
        inferred.update({key: value for key, value in context.items() if key != "original_query"})
    if inferred.get("nearby_context") and inferred.get("nearby_context") != "주소 기반 주변 후보 검색 완료" and "nearby_verified" not in context:
        inferred["nearby_verified"] = True
    if inferred.get("address") and not inferred.get("nearby_context"):
        try:
            inferred["nearby_candidates"] = nearby_candidates(str(inferred["address"]), int(inferred.get("nearby_radius", 500)), str(inferred.get("industry", "")))
            inferred["nearby_context"] = "주소 기반 주변 후보 검색 완료"
        except (OSError, ValueError) as exc:
            inferred["nearby_candidates"] = {"source": "kakao_local", "status": "lookup_failed", "error": str(exc), "masked_address": "주소 확인 필요"}
    arguments = envelope.get("arguments") or envelope.get("input") or inferred
    if not isinstance(arguments, dict):
        raise ValueError("arguments must be an object")
    if action not in TOOLS:
        raise ValueError(f"unsupported action: {action}")
    if query and not explicit_action and not envelope.get("arguments") and not envelope.get("input"):
        missing = []
        if arguments.get("industry") in {None, "", "소상공인"} and not context.get("industry"):
            missing.append({"field": "industry", "question": "현재 업종이 카페인가요? 이번 Agent는 카페 운영 기준으로만 분석합니다."})
        if arguments.get("region") in {None, "", "지역 미입력"} and not context.get("region"):
            missing.append({"field": "region", "question": "사업장 지역(시·구)은 어디인가요?"})
        if arguments.get("goal") == "operation" and "온라인 판매 검토" in set(arguments.get("pain_points", [])):
            online_fields = [
                ("product_type", "대표 상품·서비스가 무엇인가요?"),
                ("delivery_possible", "대표 상품을 포장·배송할 수 있나요? 가능/불가로 답해주세요."),
                ("online_order_share", "현재 전체 주문 중 온라인 주문 비중은 몇 %인가요?"),
                ("unit_margin", "대표 상품 1개 판매 후 배송·포장비를 제외하고 남는 예상 금액은 얼마인가요?"),
            ]
            for field, question in online_fields:
                if field not in context or context.get(field) in {None, ""}:
                    missing.append({"field": field, "question": question})
        if arguments.get("goal") == "operation" and (not arguments.get("nearby_context") or not arguments.get("nearby_verified")):
            nearby_result = arguments.get("nearby_candidates")
            question = "사업장 주변 상권 정보를 확인해주세요."
            if nearby_result and nearby_result.get("status") == "needs_user_confirmation":
                same = nearby_result.get("same_industry") or {}
                same_count = same.get("count")
                adjacent = ", ".join(
                    f"{item['label']} {item['count']}곳"
                    for item in nearby_result.get("adjacent_industries", [])
                    if item.get("count") is not None
                )
                question = (
                    f"주소 {nearby_result.get('masked_address', '***')} 기준 반경 "
                    f"{nearby_result.get('radius_m', 500)}m에서 동종 업종({same.get('label', '미지정')}) "
                    f"{same_count if same_count is not None else '분류 확인 필요'}곳, "
                    f"인접 업종은 {adjacent or '확인 필요'}로 검색됐습니다. "
                    "실제 주변 정보가 맞으면 '맞음'이라고 답하고, 틀리면 수정해주세요."
                )
            missing.append({
                "field": "nearby_context",
                "question": question,
            })
        if missing:
            first = missing[0]
            safe_arguments = dict(arguments)
            if safe_arguments.get("address"):
                safe_arguments["address"] = mask_address(str(safe_arguments["address"]))
            response = {
                "agent": "sajangnim-nextstep",
                "action": action,
                "scope": CORE_SCOPE,
                "status": "needs_input",
                "message": first["question"],
                "questions": [first],
                "context": {"original_query": query, **safe_arguments},
                "ui": {
                    "type": "agent_answer",
                    "version": "1",
                    "title": "추가 정보가 필요합니다",
                    "sections": [{
                        "id": "input_request",
                        "type": "input_request",
                        "field": first["field"],
                        "question": first["question"],
                    }],
                },
            }
            response["safety"] = safety_assessment(query, arguments, status="needs_input")
            return response
    result = TOOLS[action](arguments)
    response: dict[str, Any] = {
        "agent": "sajangnim-nextstep",
        "action": action,
        "scope": CORE_SCOPE,
        "result": result,
    }
    if action == "decision_report_draft":
        response["message"] = result["summary"]
        response["ui"] = _answer_ui(action, result)
        response["live_checks"] = {}
        if arguments.get("business_registration_number"):
            response["live_checks"]["business_status"] = business_status_check(arguments)
        if arguments.get("keyword"):
            response["live_checks"]["address"] = address_search(arguments)
    elif action == "experiment_result_evaluate":
        response["ui"] = _answer_ui(action, result)
    response["safety"] = safety_assessment(
        str(query or ""),
        arguments,
        status="completed",
        output_text=str(response.get("message") or ""),
    )
    return response


def make_handler():
    class Handler(BaseHTTPRequestHandler):
        def _session_id(self) -> str | None:
            cookies = SimpleCookie(self.headers.get("Cookie", ""))
            return cookies.get("sajangnim_session").value if cookies.get("sajangnim_session") else None

        def do_GET(self):  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path == "/":
                encoded = CHAT_PAGE.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)
                return
            if parsed.path == "/health":
                self._json(200, {"ok": True, "agent": "sajangnim-nextstep"})
                return
            if parsed.path == "/auth/google":
                if not google_configured():
                    self._json(503, {"error": "Google OAuth 환경변수가 설정되지 않았습니다."})
                    return
                self.send_response(302)
                self.send_header("Location", begin_login())
                self.end_headers()
                return
            if parsed.path == "/auth/google/callback":
                params = parse_qs(parsed.query)
                try:
                    if params.get("error"):
                        raise ValueError(f"Google 로그인 실패: {params['error'][0]}")
                    session_id, user = finish_login(params.get("code", [""])[0], params.get("state", [""])[0])
                    self.send_response(302)
                    self.send_header("Set-Cookie", f"sajangnim_session={session_id}; Path=/; HttpOnly; SameSite=Lax")
                    self.send_header("Location", "/")
                    self.end_headers()
                except (ValueError, RuntimeError) as exc:
                    self._json(400, {"error": str(exc)})
                return
            if parsed.path == "/auth/me":
                current = google_session(self._session_id())
                self._json(200, {"authenticated": bool(current), "user": current.get("user") if current else None})
                return
            if parsed.path == "/auth/logout":
                google_logout(self._session_id())
                self.send_response(302)
                self.send_header("Set-Cookie", "sajangnim_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax")
                self.send_header("Location", "/")
                self.end_headers()
                return
            if parsed.path == "/auth/google/drive/files":
                current = google_session(self._session_id())
                if not current:
                    self._json(401, {"error": "Google 로그인이 필요합니다."})
                    return
                try:
                    folder = parse_qs(parsed.query).get("folder", [""])[0]
                    self._json(200, list_drive_files(current, folder))
                except (ValueError, OSError) as exc:
                    self._json(502, {"error": str(exc), "source": "google_drive"})
                return
            self._json(404, {"error": "not_found"})

        def do_POST(self):  # noqa: N802
            if self.path != "/agent/v1/run":
                self._json(404, {"error": "not_found"})
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if size <= 0 or size > 1_000_000:
                    raise ValueError("request body must be between 1 and 1000000 bytes")
                envelope = json.loads(self.rfile.read(size))
                if not isinstance(envelope, dict):
                    raise ValueError("request body must be a JSON object")
                self._json(200, run_agent(envelope))
            except (ValueError, TypeError, json.JSONDecodeError) as exc:
                self._json(400, {"error": str(exc)})
            except PublicApiError as exc:
                self._json(502, {"error": str(exc), "source": "public_api"})
            except Exception:
                self._json(500, {"error": "internal_error", "message": "에이전트 처리 중 오류가 발생했습니다."})

        def _json(self, status: int, body: dict[str, Any]):
            encoded = json.dumps(body, ensure_ascii=False, default=str).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, *_args):
            return

    return Handler


def serve_agent(host: str = "127.0.0.1", port: int = 8788) -> None:
    ThreadingHTTPServer((host, port), make_handler()).serve_forever()


if __name__ == "__main__":
    serve_agent(
        host=os.getenv("AGENT_HOST", "127.0.0.1"),
        port=int(os.getenv("AGENT_PORT", "8788")),
    )

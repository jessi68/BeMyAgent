"""Optional LLM synthesis for the cafe operating agent.

The deterministic workers remain the source of truth for calculations and evidence.
This module only turns their structured output into a readable operating opinion.
"""
from __future__ import annotations

import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from typing import Any


def _api_config() -> tuple[str, str, str] | None:
    api_key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not api_key:
        return None
    base_url = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.getenv("LLM_MODEL", "gpt-4o-mini")
    return api_key, base_url, model

def _numeric_facts(plan: dict[str, Any]) -> dict[str, Any]:
    economics = plan.get("operational_economics") or {}
    unit = economics.get("unit") or {}
    products = economics.get("products") or []
    acquisition = economics.get("acquisition") or {}
    return {
        "unit": {key: unit.get(key) for key in (
            "monthly_revenue", "contribution_margin_rate", "break_even_revenue",
            "break_even_customers_per_day", "operating_profit"
        ) if key in unit},
        "products": [
            {"name": item.get("name"), "contribution_margin": item.get("contribution_margin"),
             "contribution_margin_rate": item.get("contribution_margin_rate")}
            for item in products
        ],
        "acquisition": {key: acquisition.get(key) for key in ("allowable_cac", "cac", "status") if key in acquisition},
    }


def _evidence_ids(plan: dict[str, Any]) -> set[str]:
    ids: set[str] = set()
    for group, key in (("hypothesis", "hypotheses"), ("task", "tasks"), ("subagent", "subagents")):
        for item in plan.get(key) or []:
            if item.get("id"):
                ids.add(f"{group}:{item['id']}")
    for key in (plan.get("data_management") or {}).get("available", {}):
        ids.add(f"data:{key}")
    return ids


def _parse_json_object(value: str) -> dict[str, Any]:
    text = str(value or "").strip()
    fence = chr(96) * 3
    if text.startswith(fence):
        text = text.replace("json", "", 1).replace(fence, "").strip()
    parsed = json.loads(text)
    if not isinstance(parsed, dict):
        raise ValueError("LLM 응답은 JSON 객체여야 합니다.")
    return parsed


def validate_structured_answer(answer: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    required = {"judgment", "evidence_ids", "assumptions", "actions", "stop_conditions", "questions", "numeric_facts"}
    missing = sorted(required - set(answer))
    if missing:
        raise ValueError(f"필수 필드 누락: {', '.join(missing)}")
    if not isinstance(answer["evidence_ids"], list):
        raise ValueError("evidence_ids는 배열이어야 합니다.")
    unknown = sorted(set(answer["evidence_ids"]) - _evidence_ids(plan))
    if unknown:
        raise ValueError(f"등록되지 않은 근거 ID: {', '.join(unknown)}")
    if answer["numeric_facts"] != _numeric_facts(plan):
        raise ValueError("LLM이 계산값을 변경했습니다.")
    for key in ("assumptions", "actions", "stop_conditions", "questions"):
        if not isinstance(answer[key], list):
            raise ValueError(f"{key}는 배열이어야 합니다.")
    return answer


def _render_answer(answer: dict[str, Any]) -> str:
    def values(key: str) -> str:
        return " / ".join(str(item) for item in answer.get(key, [])) or "없음"
    return "\n".join([
        f"핵심판단: {answer.get('judgment', '')}",
        f"근거 ID: {values('evidence_ids')}",
        f"가정: {values('assumptions')}",
        f"2주 실행: {values('actions')}",
        f"중단 기준: {values('stop_conditions')}",
        f"추가 입력: {values('questions')}",
    ])


def synthesize_operating_advice(args: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    """Call an OpenAI-compatible API and reject unsupported or altered claims."""
    config = _api_config()
    if not config:
        return {
            "enabled": False,
            "status": "disabled",
            "provider": "openai-compatible",
            "reason": "LLM_API_KEY 또는 OPENAI_API_KEY가 설정되지 않았습니다.",
        }

    api_key, base_url, model = config
    numeric_facts = _numeric_facts(plan)
    allowed_ids = sorted(_evidence_ids(plan))
    evidence = {
        "query": args.get("query") or args.get("original_query"),
        "profile": plan.get("profile"),
        "tasks": plan.get("tasks", [])[:5],
        "recommendations": plan.get("recommendations", []),
        "experiments": plan.get("experiments", []),
        "economics": plan.get("operational_economics", {}),
        "hypotheses": plan.get("hypotheses", []),
        "data_management": plan.get("data_management", {}),
        "subagents": plan.get("subagents", []),
        "warnings": plan.get("warnings", []),
        "allowed_evidence_ids": allowed_ids,
        "numeric_facts_must_match_exactly": numeric_facts,
    }
    system = (
        "당신은 카페 운영 의사결정 보조 LLM입니다. "
        "반드시 JSON 객체만 반환하세요. 입력에 없는 사실·지역 정보·법률 결론을 만들지 마세요. "
        "evidence_ids는 allowed_evidence_ids에 있는 값만 사용하세요. "
        "numeric_facts는 numeric_facts_must_match_exactly를 한 글자도 바꾸지 말고 복사하세요. "
        "근거가 부족하면 questions에 적고 judgment를 확정하지 마세요. "
        "외부 행동은 사장님 승인 없이는 실행하지 않는다고 actions에 반영하세요. "
        "필드: judgment(string), evidence_ids(array), assumptions(array), actions(array), "
        "stop_conditions(array), questions(array), numeric_facts(object)."
    )
    user = "다음 구조화된 서브에이전트 결과를 종합하세요. JSON 원문:\n" + json.dumps(evidence, ensure_ascii=False)
    payload = json.dumps({
        "model": model,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }).encode("utf-8")
    request = Request(
        f"{base_url}/chat/completions",
        data=payload,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    try:
        timeout = float(os.getenv("LLM_TIMEOUT_SECONDS", "20"))
        with urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
        raw_answer = body["choices"][0]["message"]["content"]
        structured = validate_structured_answer(_parse_json_object(raw_answer), plan)
        return {
            "enabled": True,
            "status": "completed",
            "provider": "openai-compatible",
            "model": model,
            "structured": structured,
            "answer": _render_answer(structured),
        }
    except (HTTPError, URLError, TimeoutError, KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
        return {
            "enabled": True,
            "status": "error",
            "provider": "openai-compatible",
            "model": model,
            "error": f"{type(exc).__name__}: {exc}",
            "fallback": True,
        }

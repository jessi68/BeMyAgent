"""Minimal dependency-free JSONL MCP-style adapter; never sends external messages."""
from __future__ import annotations

import json
import os
import sys
from datetime import date
from decimal import Decimal
from dataclasses import asdict, is_dataclass

from .kakao import KakaoRuleExtractor, parse_kakao_export
from .models import AXProjectContext, ContractRules
from .pipeline import SettlementPipeline
from .case_store import CaseStore
from .kakao_integration import HttpKakaoTransport, KakaoCaseService
from .workflow import build_timeline
from .small_business import (
    address_search,
    address_store_search,
    action_complete,
    business_status_check,
    closure_action_plan as decision_action_plan,
    closure_report_draft as decision_report_draft,
    support_program_search,
    store_search,
    support_catalog_search,
)
from .consulting import (
    ContributionMarginInput,
    UnitEconomicsInput,
    calculate_contribution_margin,
    calculate_unit_economics,
    evaluate_acquisition_economics,
)


def _contract_rules(args):
    validation_requested = "contract_signed" in args
    project_requested = any(key in args for key in ("project_type", "business_goal", "success_metrics", "acceptance_criteria", "data_dependencies", "access_dependencies", "maintenance_scope", "third_party_cost_owner"))
    project = AXProjectContext(
        project_type=args.get("project_type", "ax"),
        business_goal=args.get("business_goal"),
        success_metrics=tuple(args.get("success_metrics", [])),
        acceptance_criteria=tuple(args.get("acceptance_criteria", [])),
        data_dependencies=tuple(args.get("data_dependencies", [])),
        access_dependencies=tuple(args.get("access_dependencies", [])),
        maintenance_scope=args.get("maintenance_scope"),
        third_party_cost_owner=args.get("third_party_cost_owner"),
    ) if project_requested else None
    return ContractRules(
        base_fee=Decimal(str(args["base_fee"])) if args.get("base_fee") is not None else None,
        included_revisions=int(args["included_revisions"]) if "included_revisions" in args else (None if validation_requested else 0),
        revision_fee=Decimal(str(args.get("revision_fee", 0))),
        extra_rates={str(key): Decimal(str(value)) for key, value in (args.get("extra_rates") or {}).items()},
        tax_rate=Decimal(str(args.get("tax_rate", 0))),
        due_date=date.fromisoformat(args["due_date"]) if args.get("due_date") else None,
        scope_description=args.get("scope_description"),
        contract_signed=args.get("contract_signed") if validation_requested else None,
        project=project,
        response_sla_days=int(args["response_sla_days"]) if args.get("response_sla_days") is not None else 2,
    )


def serve(pipeline: SettlementPipeline, case_service: KakaoCaseService | None = None) -> None:
    for line in sys.stdin:
        try:
            request = json.loads(line)
            if request.get("method") == "tools/list":
                # MCP clients use these schemas to decide the argument names sent
                # to tools.  A permissive empty schema made the Agent omit
                # `keyword`, causing address_store_search to fail before any API
                # request was made.
                tool_schema = {
                    "type": "object",
                    "properties": {},
                    "additionalProperties": True,
                }
                address_schema = {
                    "type": "object",
                    "properties": {
                        "keyword": {"type": "string", "description": "도로명주소 검색어"},
                        "page": {"type": "integer", "minimum": 1, "default": 1},
                        "count": {"type": "integer", "minimum": 1, "maximum": 100, "default": 10},
                    },
                    "required": ["keyword"],
                    "additionalProperties": False,
                }
                address_store_schema = {
                    "type": "object",
                    "properties": {
                        "keyword": {"type": "string", "description": "도로명주소 검색어"},
                        "industry_code": {"type": ["string", "null"], "description": "선택 업종 코드"},
                        "page": {"type": "integer", "minimum": 1, "default": 1},
                        "count": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 100},
                    },
                    "required": ["keyword"],
                    "additionalProperties": False,
                }
                tool_definitions = [
                    ("kakao_settlement_draft", "Parse an exported KakaoTalk conversation and return a review-gated settlement draft"),
                    ("settlement_draft", "Extract and calculate a review-gated settlement draft"),
                    ("kakao_project_timeline", "Extract project lifecycle, revision rounds, delivery risks, and missing confirmations from a KakaoTalk export"),
                    ("kakao_case_ingest", "Ingest one Kakao webhook message with message idempotency"),
                    ("kakao_chat_bind", "Bind a Kakao chat id to a vendor case"),
                    ("kakao_reply_draft", "Create a stored reply draft from a case's messages"),
                    ("kakao_reply_approve", "Approve a stored reply draft; sending remains external"),
                    ("kakao_reply_send", "Send an already approved reply through the configured Kakao Bot API"),
                    ("business_status_check", "Query the official National Tax Service business status when configured"),
                    ("address_search", "Search official Korean road-name addresses when configured"),
                    ("address_store_search", "Resolve an address and search nearby stores from the approved commercial district API"),
                    ("store_search", "Search local stores from the approved small-business commercial district API"),
                    ("support_program_search", "Find region and industry support-program candidates with official source links"),
                    ("support_catalog_search", "Search the configured official SME support-program CSV"),
                    ("decision_action_plan", "Create an operation, pause, or transition action plan"),
                    ("decision_report_draft", "Create a reviewable operation and transition counseling report"),
                    ("action_complete", "Record a task as completed by the user without claiming government submission"),
                    ("unit_economics_calculate", "Deterministically calculate monthly revenue, contribution margin, break-even revenue, break-even customers per day, operating profit, and 20% downside from average ticket, customers per day, operating days, fixed cost, and variable cost rate"),
                    ("contribution_margin_calculate", "Deterministically calculate per-order contribution margin after variable costs such as ingredients, packaging, delivery, platform fee, and advertising"),
                    ("acquisition_economics_evaluate", "Deterministically compare CAC with LTV-derived allowable CAC using contribution margin rate and target profit share"),
                ]
                response = {
                    "tools": [
                        {
                            "name": name,
                            "description": description,
                            "inputSchema": (
                                address_schema if name == "address_search"
                                else address_store_schema if name == "address_store_search"
                                else dict(tool_schema)
                            ),
                        }
                        for name, description in tool_definitions
                    ]
                }
            elif request.get("method") == "tools/call" and request["params"]["name"] == "kakao_settlement_draft":
                args = request["params"].get("arguments", {})
                rules = _contract_rules(args)
                parsed = parse_kakao_export(args.get("chat_text", ""))
                pipeline_result = pipeline.run(rules, [(m.source_id, m.text, m.occurred_at, m.sender) for m in parsed], date.fromisoformat(args["as_of"]) if args.get("as_of") else None)
                response = {"content": [{"type": "text", "text": pipeline_result.draft}], "structuredContent": _jsonable({"messages": parsed, "result": pipeline_result})}
            elif request.get("method") == "tools/call" and request["params"]["name"] == "settlement_draft":
                args = request["params"].get("arguments", {})
                rules = _contract_rules(args)
                result = pipeline.run(rules, [(str(m["source_id"]), m["text"], m.get("occurred_at"), m.get("sender")) for m in args.get("messages", [])], date.fromisoformat(args["as_of"]) if args.get("as_of") else None)
                response = {"content": [{"type": "text", "text": result.draft}], "structuredContent": _jsonable(result)}
            elif request.get("method") == "tools/call" and request["params"]["name"] == "kakao_project_timeline":
                args = request["params"].get("arguments", {})
                parsed = parse_kakao_export(args.get("chat_text", ""))
                result = build_timeline(
                    parsed,
                    included_revisions=int(args["included_revisions"]) if "included_revisions" in args else None,
                    source_file_after_approval=bool(args.get("source_file_after_approval", True)),
                    delivery_confirmation_required=bool(args.get("delivery_confirmation_required", True)),
                )
                response = {"structuredContent": _jsonable({"messages": parsed, "timeline": result})}
            elif request.get("method") == "tools/call" and request["params"]["name"] == "business_status_check":
                args = request["params"].get("arguments", {})
                response = {"structuredContent": business_status_check(args)}
            elif request.get("method") == "tools/call" and request["params"]["name"] == "address_search":
                args = request["params"].get("arguments", {})
                response = _tool_result(address_search(args))
            elif request.get("method") == "tools/call" and request["params"]["name"] == "address_store_search":
                args = request["params"].get("arguments", {})
                response = _tool_result(address_store_search(args))
            elif request.get("method") == "tools/call" and request["params"]["name"] == "support_program_search":
                args = request["params"].get("arguments", {})
                response = {"structuredContent": {"programs": support_program_search(args)}}
            elif request.get("method") == "tools/call" and request["params"]["name"] == "store_search":
                args = request["params"].get("arguments", {})
                response = {"structuredContent": store_search(args)}
            elif request.get("method") == "tools/call" and request["params"]["name"] == "support_catalog_search":
                args = request["params"].get("arguments", {})
                response = {"structuredContent": support_catalog_search(args)}
            elif request.get("method") == "tools/call" and request["params"]["name"] == "decision_action_plan":
                args = request["params"].get("arguments", {})
                response = {"structuredContent": decision_action_plan(args)}
            elif request.get("method") == "tools/call" and request["params"]["name"] == "decision_report_draft":
                args = request["params"].get("arguments", {})
                result = decision_report_draft(args)
                response = {"content": [{"type": "text", "text": result["summary"]}], "structuredContent": result}
            elif request.get("method") == "tools/call" and request["params"]["name"] == "action_complete":
                args = request["params"].get("arguments", {})
                response = {"structuredContent": action_complete(args)}
            elif request.get("method") == "tools/call" and request["params"]["name"] == "unit_economics_calculate":
                args = request["params"].get("arguments", {})
                result = calculate_unit_economics(UnitEconomicsInput(
                    average_ticket=Decimal(str(args["average_ticket"])),
                    customers_per_day=Decimal(str(args["customers_per_day"])),
                    operating_days=Decimal(str(args["operating_days"])),
                    fixed_cost=Decimal(str(args["fixed_cost"])),
                    variable_cost_rate=Decimal(str(args["variable_cost_rate"])),
                ))
                response = {"structuredContent": _jsonable(result)}
            elif request.get("method") == "tools/call" and request["params"]["name"] == "contribution_margin_calculate":
                args = request["params"].get("arguments", {})
                result = calculate_contribution_margin(ContributionMarginInput(
                    selling_price=Decimal(str(args["selling_price"])),
                    variable_costs=tuple(Decimal(str(value)) for value in args.get("variable_costs", [])),
                ))
                response = {"structuredContent": _jsonable(result)}
            elif request.get("method") == "tools/call" and request["params"]["name"] == "acquisition_economics_evaluate":
                args = request["params"].get("arguments", {})
                result = evaluate_acquisition_economics(
                    ltv=Decimal(str(args["ltv"])),
                    contribution_margin_rate=Decimal(str(args["contribution_margin_rate"])),
                    cac=Decimal(str(args["cac"])),
                    target_profit_share=Decimal(str(args.get("target_profit_share", "1"))),
                )
                response = {"structuredContent": _jsonable(result)}
            elif request.get("method") == "tools/call" and case_service:
                name = request["params"]["name"]
                args = request["params"].get("arguments", {})
                if name == "kakao_case_ingest":
                    result = case_service.ingest_webhook(args.get("case_id"), args.get("payload", args))
                    response = {"structuredContent": _jsonable(result)}
                elif name == "kakao_chat_bind":
                    case_service.store.bind_chat(str(args["chat_id"]), str(args["case_id"]))
                    response = {"structuredContent": {"bound": True, "chat_id": args["chat_id"], "case_id": args["case_id"]}}
                elif name == "kakao_reply_draft":
                    draft_id, result = case_service.create_reply_draft(str(args["case_id"]), _contract_rules(args))
                    response = {"content": [{"type": "text", "text": result.draft}], "structuredContent": {"draft_id": draft_id, "result": _jsonable(result)}}
                elif name == "kakao_reply_approve":
                    case_service.approve_reply(str(args["draft_id"]), str(args["approved_by"]))
                    response = {"structuredContent": {"approved": True, "draft_id": args["draft_id"]}}
                elif name == "kakao_reply_send":
                    provider_id = case_service.send_approved_reply(str(args["draft_id"]), HttpKakaoTransport())
                    response = {"structuredContent": {"sent": True, "provider_message_id": provider_id, "draft_id": args["draft_id"]}}
                else:
                    raise ValueError("unsupported tool")
            else:
                raise ValueError("unsupported method")
        except Exception as exc:
            response = {"error": {"code": -32602, "message": str(exc)}}
        print(json.dumps(response, ensure_ascii=False, default=str), flush=True)


def _jsonable(value):
    if is_dataclass(value):
        return {key: _jsonable(item) for key, item in asdict(value).items()}
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    return value


def _tool_result(value):
    """Expose tool output in both MCP content and structured data forms."""
    payload = _jsonable(value)
    return {
        "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, default=str)}],
        "structuredContent": payload,
    }


def main() -> None:
    extractor = KakaoRuleExtractor()
    pipeline = SettlementPipeline(extractor, extractor)
    store = CaseStore(os.getenv("SETTLEMENT_DB", ":memory:"))
    serve(pipeline, KakaoCaseService(store, extractor, extractor))


if __name__ == "__main__":
    main()

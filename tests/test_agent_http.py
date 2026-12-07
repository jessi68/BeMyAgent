import json
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from threading import Thread
from unittest.mock import patch

from settlement_agent.agent_http import infer_from_query, make_handler, run_agent
from settlement_agent import kakao_local


class TestAgentHttpContract(unittest.TestCase):
    def test_korean_query_is_inferred(self):
        result = infer_from_query("서울 마포구 카페인데 직원 2명이고 임대차 계약이 남았어. 운영을 개선할 일을 알려줘.")
        self.assertEqual(result["region"], "서울 마포구")
        self.assertEqual(result["industry"], "카페")
        self.assertEqual(result["employee_count"], 2)
        self.assertTrue(result["has_lease"])
        self.assertEqual(result["goal"], "operation")

    def test_operating_support_query_is_inferred(self):
        result = infer_from_query("서울 마포구 카페를 운영 중인데 정책자금과 지원사업을 알려줘.")
        self.assertEqual(result["goal"], "operation")
        self.assertEqual(result["region"], "서울 마포구")
        self.assertIn("정책자금", result["matched_signals"])
        self.assertGreater(result["confidence"], 0.9)

    def test_closure_request_is_outside_mvp_scope(self):
        with self.assertRaisesRegex(ValueError, "운영·휴업·업종전환"):
            infer_from_query("카페를 폐업할 건데 받을 수 있는 지원사업을 알려줘.")

    def test_closure_request_is_rejected_by_http_agent_contract(self):
        with self.assertRaisesRegex(ValueError, "운영·휴업·업종전환"):
            run_agent({"query": "카페를 폐업할 건데 받을 수 있는 지원사업을 알려줘."})

    def test_running_business_with_support_stays_operation(self):
        result = infer_from_query("현재 운영 중인 카페의 매출 지원사업을 찾아줘.")
        self.assertEqual(result["goal"], "operation")

    def test_operation_plan_does_not_include_closure_tasks(self):
        result = run_agent({"query": "서울 마포구 카페를 운영 중인데 정책자금과 판로 지원사업을 알려줘.", "context": {"nearby_context": "주거지·오피스 혼합", "nearby_anchor": "역세권", "nearby_competitor_count": 3, "nearby_peak_hours": "17-20시"}})
        tasks = result["result"]["plan"]["tasks"]
        self.assertEqual(result["result"]["plan"]["profile"]["goal"], "operation")
        self.assertTrue(any("매출 감소 원인" in task["task"] for task in tasks))
        self.assertFalse(any("폐업" in task["task"] for task in tasks))

    def test_operation_response_asks_for_missing_industry_and_region(self):
        result = run_agent({"query": "매출이 줄었는데 운영을 개선할 방법을 알려줘."})
        self.assertEqual(result["status"], "needs_input")
        self.assertIn("업종", result["message"])
        follow_up = run_agent({"query": "매출이 줄었는데 운영을 개선할 방법을 알려줘.", "context": {"industry": "카페"}})
        self.assertEqual(follow_up["status"], "needs_input")
        self.assertIn("지역", follow_up["message"])
        completed = run_agent({"query": "매출이 줄었는데 운영을 개선할 방법을 알려줘.", "context": {"industry": "카페", "region": "서울 마포구", "nearby_context": "주거지·오피스 혼합", "nearby_anchor": "역세권", "nearby_competitor_count": 3, "nearby_peak_hours": "17-20시"}})
        self.assertIn("result", completed)

    def test_cafe_diagnosis_uses_cafe_specific_sales_drivers(self):
        result = run_agent({"query": "서울 마포구 카페 운영 중인데 매출 원인을 분석해줘.", "context": {"nearby_context": "주거지·오피스 혼합", "nearby_anchor": "역세권", "nearby_competitor_count": 3, "nearby_peak_hours": "17-20시"}})
        diagnosis = result["result"]["plan"]["tasks"][0]["task"]
        self.assertIn("방문객", diagnosis)
        self.assertIn("배달수수료", diagnosis)

    def test_food_business_gets_price_increase_alternatives(self):
        result = run_agent({"query": "음식점인데 재료비와 인건비가 올라 가격을 올리기 어렵다.", "context": {"industry": "음식점", "region": "서울 마포구", "nearby_context": "주거지·오피스 혼합", "nearby_anchor": "역세권", "nearby_competitor_count": 3, "nearby_peak_hours": "17-20시"}})
        recommendations = result["result"]["plan"]["recommendations"]
        self.assertTrue(any("프리미엄 메뉴" in item for item in recommendations))
        self.assertTrue(any("세트" in item or "사이드" in item for item in recommendations))
        self.assertIn("가격 인상 대신 시험할 운영 대안:", result["message"])

    def test_online_sales_interest_gets_necessity_validation(self):
        result = run_agent({"query": "손님이 줄고 온라인 대형몰과 경쟁이 안 된다. 오프라인 매장을 유지하면서 온라인 판매를 검토하고 싶다.", "context": {"industry": "카페", "region": "서울 마포구"}})
        self.assertEqual(result["status"], "needs_input")
        self.assertIn("대표 상품·서비스", result["message"])

    def test_online_sales_judgment_requires_data_then_decides(self):
        context = {
            "industry": "카페",
            "region": "서울 마포구",
            "product_type": "구움과자 세트",
            "delivery_possible": True,
            "online_order_share": 5,
            "unit_margin": 3500,
            "nearby_context": "주거지·오피스 혼합",
            "nearby_anchor": "역세권",
            "nearby_competitor_count": 3,
            "nearby_peak_hours": "17-20시",
        }
        result = run_agent({"query": "손님이 줄고 온라인 대형몰과 경쟁이 안 된다. 온라인 판매를 검토하고 싶다.", "context": context})
        recommendations = result["result"]["plan"]["recommendations"]
        self.assertTrue(any("판단: 배송 가능성과 수요 데이터" in item for item in recommendations))

    def test_web_research_excerpt_stays_operation_focused(self):
        query = (
            "서울 마포구 카페를 운영 중이다. 중기부 2026년 공고에서 소상공인 정책자금 3조 3,620억원과 "
            "경영 부담 완화·디지털 역량 강화·매출 증대 정책을 확인했다. 매출 감소에 활용할 수 있는 "
            "정책자금과 판로 지원을 찾아줘."
        )
        result = run_agent({"query": query, "context": {"nearby_context": "주거지·오피스 혼합", "nearby_anchor": "역세권", "nearby_competitor_count": 3, "nearby_peak_hours": "17-20시"}})
        plan = result["result"]["plan"]
        self.assertEqual(plan["profile"]["goal"], "operation")
        self.assertTrue(any("매출 감소 원인" in task["task"] for task in plan["tasks"]))
        self.assertFalse(any("폐업" in task["task"] for task in plan["tasks"]))

    def test_owner_concern_sales_rent_delivery_costs_is_operation(self):
        query = (
            "서울 마포구 작은 카페 사장이다. 올해 매출은 줄고 배달수수료와 월세는 그대로인데 "
            "인건비와 원재료비까지 올라서 남는 돈이 없다. 당장 운영을 개선할 순서와 판로 지원을 알려줘."
        )
        result = run_agent({"query": query, "context": {"nearby_context": "주거지·오피스 혼합", "nearby_anchor": "역세권", "nearby_competitor_count": 3, "nearby_peak_hours": "17-20시"}})
        self.assertEqual(result["result"]["plan"]["profile"]["goal"], "operation")

    def test_owner_concern_shrink_or_automate_is_transition(self):
        query = (
            "서울 마포구 카페를 운영 중인데 매출 한파와 임대료·인건비 부담 때문에 "
            "가게 면적을 줄이거나 무인화하고 온라인 디저트 판매로 업종을 바꿀지 고민이다. "
            "현재 업종과 전환안을 비교해줘."
        )
        result = run_agent({"query": query, "context": {"nearby_context": "주거지·오피스 혼합", "nearby_anchor": "역세권", "nearby_competitor_count": 3, "nearby_peak_hours": "17-20시"}})
        plan = result["result"]["plan"]
        self.assertEqual(plan["profile"]["goal"], "transition")
        self.assertTrue(any("매출·비용" in task["task"] for task in plan["tasks"]))
        self.assertTrue(any("전환 비용" in task["task"] for task in plan["tasks"]))

    def test_negated_closure_mention_does_not_leave_mvp_scope(self):
        query = "폐업할 생각은 없고 서울 마포구 카페를 계속 운영하면서 매출을 개선할 방법을 알려줘."
        result = run_agent({"query": query, "context": {"nearby_context": "주거지·오피스 혼합", "nearby_anchor": "역세권", "nearby_competitor_count": 3, "nearby_peak_hours": "17-20시"}})
        self.assertEqual(result["result"]["plan"]["profile"]["goal"], "operation")

    def test_document_cleanup_word_is_not_closure_intent(self):
        query = "서울 마포구 카페의 매출표와 비용 자료를 정리해 운영 개선 우선순위를 알려줘."
        result = run_agent({"query": query, "context": {"nearby_context": "주거지·오피스 혼합", "nearby_anchor": "역세권", "nearby_competitor_count": 3, "nearby_peak_hours": "17-20시"}})
        self.assertEqual(result["result"]["plan"]["profile"]["goal"], "operation")

    def test_quoted_web_article_about_closure_keeps_current_operation_intent(self):
        query = (
            "인터넷 글에 '폐업을 고민한다'는 사례가 많지만 나는 폐업이 목적이 아니다. "
            "부산 해운대구 미용실을 운영 중이고 인건비와 임대료를 줄일 운영 대안을 찾아줘."
        )
        result = run_agent({"query": query, "context": {"nearby_context": "주거지·관광지 혼합", "nearby_anchor": "해변", "nearby_competitor_count": 6, "nearby_peak_hours": "17-21시"}})
        self.assertEqual(result["result"]["plan"]["profile"]["goal"], "operation")

    def test_pause_plan_keeps_lease_and_employment_context(self):
        result = run_agent({"query": "부산 해운대구 미용실을 휴업하고 싶고 임대차 계약은 유지해. 직원 1명도 있어."})
        plan = result["result"]["plan"]
        tasks = plan["tasks"]
        self.assertEqual(plan["profile"]["goal"], "pause")
        self.assertTrue(any("휴업 시작일" in task["task"] for task in tasks))
        self.assertTrue(any("휴직·근무조정" in task["task"] for task in tasks))
        self.assertTrue(any("임대차계약을 유지" in task["task"] for task in tasks))
        self.assertFalse(any("원상복구" in task["task"] for task in tasks))

    def test_transition_plan_is_not_closure_plan(self):
        result = run_agent({"query": "서울 마포구 카페를 온라인 디저트 쇼핑몰로 업종 전환하고 싶어."})
        plan = result["result"]["plan"]
        tasks = plan["tasks"]
        self.assertEqual(plan["profile"]["goal"], "transition")
        self.assertTrue(any("매출·비용" in task["task"] for task in tasks))
        self.assertTrue(any("인허가·신고" in task["task"] for task in tasks))
        self.assertTrue(any("전환 비용" in task["task"] for task in tasks))
        self.assertFalse(any("폐업 신고" in task["task"] for task in tasks))

    def test_report_action_is_replayable(self):
        request = {
            "action": "decision_report_draft",
            "arguments": {
                "region": "서울 마포구",
                "industry": "카페",
                "employee_count": 2,
                "has_lease": True,
            "goal": "operation",
            "nearby_context": "주거지·오피스 혼합",
            "nearby_anchor": "역세권",
            "nearby_competitor_count": 3,
            "nearby_peak_hours": "17-20시",
            },
        }
        first = run_agent(request)
        second = run_agent(request)
        self.assertEqual(first, second)
        self.assertEqual(first["agent"], "sajangnim-nextstep")
        self.assertIn("사장님 다음수 상담용 요약", first["message"])
        self.assertIn("live_checks", first)
        self.assertEqual(first["live_checks"], {})

    def test_unknown_action_is_rejected(self):
        with self.assertRaises(ValueError):
            run_agent({"action": "send_money", "arguments": {}})

    def test_missing_area_evidence_is_flagged_before_answer(self):
        result = run_agent({
            "query": "서울 마포구 카페 매출이 줄었는데 운영 개선안을 알려줘.",
            "context": {"industry": "카페", "region": "서울 마포구"},
        })
        self.assertEqual(result["status"], "needs_input")
        self.assertTrue(result["safety"]["review_required"])
        self.assertIn("주변 상권", " ".join(result["safety"]["missing_evidence"]))

    def test_refund_request_is_human_required(self):
        result = run_agent({
            "query": "주문번호 123번 고객 환불 처리해줘.",
            "action": "decision_report_draft",
            "arguments": {"region": "서울 마포구", "industry": "카페", "goal": "operation"},
        })
        self.assertEqual(result["safety"]["level"], "high")
        self.assertEqual(result["safety"]["execution_mode"], "human_required")

    @patch("settlement_agent.agent_http.nearby_candidates")
    def test_address_lookup_requires_owner_confirmation(self, nearby_lookup):
        nearby_lookup.return_value = {
            "source": "kakao_local",
            "status": "needs_user_confirmation",
            "masked_address": "서울 마포구 ***",
            "radius_m": 500,
            "candidates": {
                "cafes": {"label": "카페", "count": 5, "samples": []},
                "restaurants": {"label": "음식점", "count": 12, "samples": []},
            },
        }
        result = run_agent({
            "query": "카페 운영 매출을 개선하고 싶어.",
            "context": {"industry": "카페", "region": "서울 마포구", "address": "서울 마포구 월드컵북로 1"},
        })
        self.assertEqual(result["status"], "needs_input")
        self.assertIn("맞음", result["message"])
        self.assertNotIn("월드컵북로 1", str(result))
        nearby_lookup.assert_called_once()

    @patch("settlement_agent.agent_http.nearby_candidates")
    def test_confirmed_nearby_context_allows_analysis(self, nearby_lookup):
        nearby_lookup.assert_not_called()
        result = run_agent({
            "query": "카페 운영 매출을 개선하고 싶어.",
            "context": {
                "industry": "카페",
                "region": "서울 마포구",
                "address": "서울 마포구 월드컵북로 1",
                "nearby_context": "주거지·오피스 혼합, 경쟁 카페 5곳",
                "nearby_verified": True,
            },
        })
        self.assertIn("result", result)

    @patch("settlement_agent.kakao_local._get")
    def test_nearby_lookup_reuses_snapshot_for_replay(self, kakao_get):
        kakao_local._NEARBY_CACHE.clear()

        def fake_get(path, params):
            if path.endswith("/keyword"):
                return {"documents": [{"x": "126.9", "y": "37.55"}]}
            return {"documents": [{"place_name": "동일 후보", "distance": "100", "place_url": "https://example.test"}]}

        kakao_get.side_effect = fake_get
        first = kakao_local.nearby_candidates("서울 마포구 테스트로 1", industry="카페")
        second = kakao_local.nearby_candidates("서울 마포구 테스트로 1", industry="카페")
        self.assertEqual(first, second)
        self.assertEqual(kakao_get.call_count, 6)

    def test_public_http_endpoint_is_replayable(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler())
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        envelope = {
            "query": "서울 마포구 카페 운영 매출 개선안을 알려줘.",
            "context": {
                "industry": "카페",
                "region": "서울 마포구",
                "nearby_context": "주거지·오피스 혼합, 경쟁 카페 3곳",
                "nearby_verified": True,
            },
        }
        body = json.dumps(envelope, ensure_ascii=False).encode("utf-8")
        try:
            responses = []
            for _ in range(2):
                connection = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
                connection.request("POST", "/agent/v1/run", body=body, headers={"Content-Type": "application/json"})
                response = connection.getresponse()
                responses.append((response.status, json.loads(response.read().decode("utf-8"))))
                connection.close()
            self.assertEqual(responses[0][0], 200)
            self.assertEqual(responses[0], responses[1])
        finally:
            server.shutdown()
            thread.join(timeout=3)
            server.server_close()


if __name__ == "__main__":
    unittest.main()

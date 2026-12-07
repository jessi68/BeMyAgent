import unittest

from settlement_agent.agent_http import run_agent


class TestDecisionScenarios(unittest.TestCase):
    def test_cafe_cost_pressure_recommends_value_ladder(self):
        result = run_agent({
            "query": "카페인데 원두값과 인건비가 올라 가격을 크게 올리기 어렵다.",
            "context": {"industry": "카페", "region": "서울 마포구", "nearby_context": "주거지·오피스 혼합", "nearby_anchor": "지하철역", "nearby_competitor_count": 4, "nearby_peak_hours": "08-10시, 18-20시"},
        })
        recommendations = result["result"]["plan"]["recommendations"]
        self.assertTrue(any("프리미엄" in item for item in recommendations))
        self.assertTrue(any("세트" in item or "토핑" in item for item in recommendations))
        experiment = result["result"]["plan"]["experiments"][0]
        self.assertEqual(experiment["duration"], "2주")
        self.assertTrue(experiment["success_criteria"])
        self.assertTrue(experiment["stop_criteria"])
        data_management = result["result"]["plan"]["data_management"]
        self.assertEqual(data_management["readiness"], "needs_data")
        self.assertTrue(any(item["key"] == "item_sales_cost" for item in data_management["missing"]))

    def test_operational_data_pack_becomes_ready_without_tax_bookkeeping(self):
        result = run_agent({
            "query": "서울 마포구 카페의 매출 개선안을 검토해줘.",
            "context": {
                "industry": "카페", "region": "서울 마포구",
                "nearby_context": "주거지·오피스 혼합", "sales_history": "3개월 자료",
                "item_sales_cost": "메뉴별 자료", "labor_cost": "근무표",
                "fixed_cost": "임대료·수수료", "inventory": "재고표",
            },
        })
        data_management = result["result"]["plan"]["data_management"]
        self.assertEqual(data_management["readiness"], "ready")
        self.assertIn("세무 신고", data_management["purpose"])

    def test_uploaded_and_drive_sources_are_kept_separate_from_data_readiness(self):
        result = run_agent({
            "query": "서울 마포구 카페 운영 자료를 상담용으로 정리해줘.",
            "context": {
                "industry": "카페", "region": "서울 마포구",
                "nearby_context": "주거지·오피스 혼합",
                "uploaded_files": [{"name": "매출표.csv", "type": "text/csv"}],
                "google_drive_urls": ["https://drive.google.com/drive/folders/example"],
            },
        })
        sources = result["result"]["plan"]["data_management"]["sources"]
        self.assertEqual(sources["uploaded_files"][0]["status"], "attached")
        self.assertEqual(sources["google_drive"][0]["status"], "linked_pending_read")

    def test_unit_economics_is_used_for_operational_decision(self):
        result = run_agent({
            "query": "온라인 광고를 늘려도 될지 판단해줘.",
            "context": {
                "industry": "쇼핑몰", "region": "서울 동대문구", "nearby_context": "상업시설",
                "product_type": "티셔츠", "delivery_possible": True, "online_order_share": 20, "unit_margin": 4500,
                "average_ticket": 35000, "customers_per_day": 20, "operating_days": 26,
                "fixed_cost": 3000000, "variable_cost_rate": "0.80",
                "products": [{"name": "티셔츠", "selling_price": 35000, "variable_costs": [28000, 2500, 1500]}],
                "ltv": 35000, "cac": 9000, "contribution_margin_rate": "0.20", "target_profit_share": "0.5",
            },
        })
        plan = result["result"]["plan"]
        self.assertEqual(plan["operational_economics"]["status"], "calculated")
        self.assertTrue(any("광고 확대" in item for item in plan["recommendations"]))
        self.assertIn("손익분기 매출", result["message"])

    def test_online_product_with_margin_gets_pilot_judgment(self):
        result = run_agent({
            "query": "오프라인 카페를 유지하면서 구움과자 온라인 판매를 검토하고 싶다.",
            "context": {
                "industry": "카페", "region": "서울 마포구", "product_type": "구움과자 세트",
                "delivery_possible": True, "online_order_share": 8, "unit_margin": 4500,
                "nearby_context": "주거지·오피스 혼합", "nearby_anchor": "지하철역", "nearby_competitor_count": 4, "nearby_peak_hours": "08-10시, 18-20시",
            },
        })
        recommendations = result["result"]["plan"]["recommendations"]
        self.assertTrue(any("파일럿" in item or "조건이 충족" in item for item in recommendations))

    def test_online_product_without_delivery_gets_low_fit_judgment(self):
        result = run_agent({
            "query": "미용실 서비스를 온라인으로 팔 수 있을지 검토해줘.",
            "context": {
                "industry": "미용실", "region": "부산 해운대구", "product_type": "대면 커트 서비스",
                "delivery_possible": False, "online_order_share": 0, "unit_margin": 50000,
                "nearby_context": "주거지·관광지 혼합", "nearby_anchor": "해변", "nearby_competitor_count": 6, "nearby_peak_hours": "17-21시",
            },
        })
        recommendations = result["result"]["plan"]["recommendations"]
        self.assertTrue(any("적합도가 낮" in item for item in recommendations))

    def test_missing_data_stops_before_online_judgment(self):
        result = run_agent({
            "query": "음식점을 운영 중인데 온라인 판매를 시작할지 고민이다.",
            "context": {"industry": "음식점", "region": "대전 서구"},
        })
        self.assertEqual(result["status"], "needs_input")
        self.assertIn("대표 상품", result["message"])

    def test_pause_with_employee_and_lease_keeps_operating_context(self):
        result = run_agent({
            "query": "직원 2명인 미용실을 3개월 휴업하고 임대차계약은 유지하고 싶다.",
            "context": {"industry": "미용실", "region": "부산 해운대구"},
        })
        plan = result["result"]["plan"]
        self.assertEqual(plan["profile"]["goal"], "pause")
        self.assertTrue(any("휴직·근무조정" in item["task"] for item in plan["tasks"]))
        self.assertTrue(any("임대차계약을 유지" in item["task"] for item in plan["tasks"]))

    def test_transition_compares_business_case_before_permits(self):
        result = run_agent({
            "query": "동네 식당을 반찬 정기배송 업종으로 전환할지 비교해줘.",
            "context": {"industry": "음식점", "region": "인천 남동구"},
        })
        tasks = result["result"]["plan"]["tasks"]
        self.assertEqual(result["result"]["plan"]["profile"]["goal"], "transition")
        self.assertEqual(tasks[0]["id"], "business_case")
        self.assertTrue(any("인허가·신고" in item["task"] for item in tasks))

    def test_explicit_closure_remains_out_of_scope(self):
        with self.assertRaisesRegex(ValueError, "운영·휴업·업종전환"):
            run_agent({
                "query": "가게를 정리하고 사업자등록을 말소하는 절차를 알려줘.",
                "context": {"industry": "음식점", "region": "서울 중구"},
            })

    def test_replay_of_twenty_real_world_owner_inputs(self):
        cases = [
            ("주택가 카페인데 평일 오후 손님이 비고 원두값이 올라서 수익이 줄었다. 무엇부터 손볼까?", "카페", "서울 은평구", "operation"),
            ("아메리카노 가격을 올리면 단골이 떠날까 걱정된다. 대신 객단가를 높일 방법은?", "카페", "대구 수성구", "operation"),
            ("배달 주문은 많은데 플랫폼 수수료와 포장비를 빼면 거의 남지 않는다.", "음식점", "부산 부산진구", "operation"),
            ("점심 장사가 줄고 저녁 인건비가 부담이다. 영업시간을 줄여도 될까?", "음식점", "서울 영등포구", "operation"),
            ("재료비가 올라 메뉴판을 바꾸고 싶은데 어떤 메뉴부터 남겨야 하나?", "식당", "인천 부평구", "operation"),
            ("미용실 예약률은 괜찮은데 노쇼와 재방문 간격이 길어 매출이 불안정하다.", "미용실", "경기 수원시", "operation"),
            ("미용실 직원 퇴사 뒤 혼자 운영 중이다. 예약을 줄이지 않고 손익을 맞추고 싶다.", "미용실", "대전 서구", "operation"),
            ("온라인 쇼핑몰 광고비는 늘었는데 구매전환율이 떨어졌다. 광고를 계속해야 할까?", "쇼핑몰", "서울 동대문구", "operation"),
            ("오프라인 문구점을 유지하면서 잘 팔리는 상품만 온라인으로 시험 판매하고 싶다.", "쇼핑몰", "광주 북구", "operation"),
            ("디자인 프리랜서인데 프로젝트 단가를 올리기 어렵고 수정 작업이 많아졌다.", "디자인", "서울 성동구", "operation"),
            ("카페를 주 3일만 열고 나머지는 정비한 뒤 다시 정상 운영하고 싶다.", "카페", "제주 제주시", "pause"),
            ("직원 1명이 있는 식당을 한 달 쉬면서 임대료와 고용 문제를 정리하고 싶다.", "음식점", "강원 춘천시", "pause"),
            ("미용실을 잠시 닫지만 고객 예약 기록과 임대차계약은 유지하고 싶다.", "미용실", "서울 광진구", "pause"),
            ("카페를 구움과자 제조·배송 중심으로 바꿀지 현재 매장과 비교해줘.", "카페", "서울 마포구", "transition"),
            ("식당을 반찬 정기배송으로 바꾸면 필요한 시설과 초기비용이 궁금하다.", "음식점", "경기 고양시", "transition"),
            ("문구점을 무인 판매점으로 전환할 때 도난과 관리비까지 비교해줘.", "쇼핑몰", "대전 유성구", "transition"),
            ("폐업할 생각은 없고 매출이 줄어든 미용실의 운영 개선안을 찾는다.", "미용실", "서울 강서구", "operation"),
            ("인터넷에서 폐업했다는 글을 읽었지만 나는 계속 영업 중인 카페다. 매출 회복 방법은?", "카페", "부산 해운대구", "operation"),
            ("사업을 정리해달라는 말은 자료를 정리해달라는 뜻이다. 매출표에서 손익을 보고 싶다.", "음식점", "서울 중구", "operation"),
            ("매출은 그대로인데 임대료·카드수수료·원재료비가 모두 올라 실제 이익이 줄었다.", "음식점", "전북 전주시", "operation"),
        ]
        for query, industry, region, expected_goal in cases:
            with self.subTest(query=query):
                context = {"industry": industry, "region": region}
                if expected_goal == "operation":
                    context.update({"nearby_context": "주거지·상업시설 혼합", "nearby_anchor": "역세권", "nearby_competitor_count": 3, "nearby_peak_hours": "17-20시"})
                if "온라인" in query:
                    context.update({"product_type": "대표 상품", "delivery_possible": True, "online_order_share": 10, "unit_margin": 3000})
                result = run_agent({"query": query, "context": context})
                self.assertEqual(result["result"]["plan"]["profile"]["goal"], expected_goal)
                self.assertTrue(result["result"]["plan"]["tasks"])


if __name__ == "__main__":
    unittest.main()

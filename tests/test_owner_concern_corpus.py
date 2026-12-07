import unittest

from settlement_agent.agent_http import run_agent


class TestOwnerConcernCorpus(unittest.TestCase):
    """Publicly reported/blog-community concern themes, paraphrased and anonymized."""

    def test_public_concern_corpus_intent_boundaries(self):
        cases = [
            (
                "매출은 줄었는데 월세와 배달 수수료는 그대로라서 남는 게 없다. 지금 운영을 어떻게 바꿀까?",
                "operation",
            ),
            (
                "재료비와 인건비가 같이 올라 가격을 올리기도 어렵다. 음식점의 손익을 다시 계산해줘.",
                "operation",
            ),
            (
                "손님이 줄고 온라인 대형몰과 경쟁이 안 된다. 오프라인 매장을 유지하면서 온라인 판매를 검토하고 싶다.",
                "operation",
            ),
            (
                "직원 문제 때문에 두 달 정도 잠시 닫았다가 다시 영업하고 싶다. 임대차와 직원 처리를 알려줘.",
                "pause",
            ),
            (
                "카페 매출이 계속 떨어져 매장 면적을 줄이고 무인 운영이나 온라인 디저트 판매로 업종을 바꿀지 고민이다.",
                "transition",
            ),
            (
                "현재 가게를 폐업할 생각은 없고, 임대료를 낮추거나 인건비를 줄여 계속 운영할 방법을 찾고 있다.",
                "operation",
            ),
            (
                "인터넷 글에서 폐업 사례를 많이 봤지만 내 미용실은 계속 운영 중이다. 매출 회복 우선순위를 알려줘.",
                "operation",
            ),
            (
                "매출표와 카드 수수료, 원재료비 자료를 정리해서 손익분기점을 보고 싶다.",
                "operation",
            ),
            (
                "상권 경쟁이 심해 기존 카페를 디저트 쇼핑몰로 전환할 때 비용과 신고사항을 비교해줘.",
                "transition",
            ),
            (
                "가게를 정리하고 사업자등록도 말소하려는데 폐업 상담은 지원 범위에 들어가나요?",
                None,
            ),
        ]
        for query, expected_goal in cases:
            with self.subTest(query=query):
                if expected_goal is None:
                    with self.assertRaisesRegex(ValueError, "운영·휴업·업종전환"):
                        run_agent({"query": query})
                    continue
                result = run_agent({"query": query, "context": {"industry": "카페", "region": "서울 마포구", "product_type": "대표 상품", "delivery_possible": True, "online_order_share": 5, "unit_margin": 3000, "nearby_context": "주거지·오피스 혼합", "nearby_anchor": "역세권", "nearby_competitor_count": 3, "nearby_peak_hours": "17-20시"}})
                self.assertEqual(result["result"]["plan"]["profile"]["goal"], expected_goal)


if __name__ == "__main__":
    unittest.main()

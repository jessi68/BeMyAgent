import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from settlement_agent.agent_http import run_agent


CASES = [
    "매출은 줄었는데 월세와 배달 수수료는 그대로라서 남는 게 없다. 지금 운영을 어떻게 바꿀까?",
    "재료비와 인건비가 같이 올라 가격을 올리기도 어렵다. 음식점의 손익을 다시 계산해줘.",
    "손님이 줄고 온라인 대형몰과 경쟁이 안 된다. 오프라인 매장을 유지하면서 온라인 판매를 검토하고 싶다.",
    "직원 문제 때문에 두 달 정도 잠시 닫았다가 다시 영업하고 싶다. 임대차와 직원 처리를 알려줘.",
    "카페 매출이 계속 떨어져 매장 면적을 줄이고 무인 운영이나 온라인 디저트 판매로 업종을 바꿀지 고민이다.",
    "현재 가게를 폐업할 생각은 없고, 임대료를 낮추거나 인건비를 줄여 계속 운영할 방법을 찾고 있다.",
    "인터넷 글에서 폐업 사례를 많이 봤지만 내 미용실은 계속 운영 중이다. 매출 회복 우선순위를 알려줘.",
    "매출표와 카드 수수료, 원재료비 자료를 정리해서 손익분기점을 보고 싶다.",
    "상권 경쟁이 심해 기존 카페를 디저트 쇼핑몰로 전환할 때 비용과 신고사항을 비교해줘.",
    "가게를 정리하고 사업자등록도 말소하려는데 폐업 상담은 지원 범위에 들어가나요?",
]

index = int(sys.argv[1]) - 1 if len(sys.argv) > 1 else 0
query = CASES[index]
context = {}
if len(sys.argv) > 2:
    context["industry"] = sys.argv[2]
if len(sys.argv) > 3:
    context["region"] = sys.argv[3]
try:
    print(json.dumps({"case": index + 1, "query": query, "response": run_agent({"query": query, "context": context})}, ensure_ascii=False, indent=2, default=str))
except ValueError as exc:
    print(json.dumps({"case": index + 1, "query": query, "error": str(exc)}, ensure_ascii=False, indent=2))

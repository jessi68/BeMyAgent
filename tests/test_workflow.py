import unittest

from settlement_agent.kakao import parse_kakao_export
from settlement_agent.workflow import build_timeline


class TestProjectTimeline(unittest.TestCase):
    def test_design_lifecycle_and_delivery_risks(self):
        messages = parse_kakao_export("\n".join([
            "2026. 12. 1. 오후 1:00, 고객 : 견적 부탁드립니다.",
            "2026. 12. 2. 오후 1:00, 고객 : 계약서 서명 완료했습니다.",
            "2026. 12. 3. 오후 1:00, 프리랜서 : 시안 보내드립니다.",
            "2026. 12. 4. 오후 1:00, 고객 : 수정 부탁드립니다.",
            "2026. 12. 5. 오후 1:00, 고객 : 최종 승인합니다.",
            "2026. 12. 6. 오후 1:00, 프리랜서 : 원본 파일 전달드립니다.",
        ]))
        result = build_timeline(messages, included_revisions=0)
        self.assertEqual(result.current_stage, "source_delivered")
        self.assertEqual(result.revision_rounds, 1)
        self.assertTrue(any(r.risk_type == "revision_overage" for r in result.risks))
        self.assertTrue(any(r.risk_type == "delivery_confirmation_missing" for r in result.risks))

    def test_ax_terms_map_to_same_lifecycle(self):
        messages = parse_kakao_export("\n".join([
            "2026. 12. 1. 오후 1:00, 고객 : PoC 견적 부탁드립니다.",
            "2026. 12. 2. 오후 1:00, 프리랜서 : 데모 전달드립니다.",
            "2026. 12. 3. 오후 1:00, 고객 : 최종 확정합니다.",
        ]))
        result = build_timeline(messages)
        self.assertEqual(result.current_stage, "final_approved")
        self.assertIn("잔금 입금 증거", result.missing_steps)


if __name__ == "__main__":
    unittest.main()

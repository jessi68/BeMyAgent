
import unittest

from settlement_agent.case_store import CaseStore


class TestMobileFixture(unittest.TestCase):
    def test_mobile_case_can_be_created_in_memory(self):
        store = CaseStore()
        store.add_vendor("mobile-test-vendor", "모바일 테스트 외주사")
        case_id = store.create_case("mobile-test-vendor", "모바일 카카오 테스트", {"base_fee": "150000"}, case_id="mobile-test-case")
        self.assertEqual(store.get_case(case_id)["vendor_id"], "mobile-test-vendor")

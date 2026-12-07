import os
import unittest
from unittest.mock import patch

from settlement_agent.public_api import juso_address_search, nts_business_status, sbiz_store_search, support_program_csv_search


class TestPublicApiAdapters(unittest.TestCase):
    def test_nts_is_explicit_when_key_is_missing(self):
        with patch.dict(os.environ, {}, clear=True):
            result = nts_business_status("123-45-67890")
        self.assertFalse(result["connected"])
        self.assertEqual(result["source"], "nts")

    def test_juso_is_explicit_when_key_is_missing(self):
        with patch.dict(os.environ, {}, clear=True):
            result = juso_address_search("서울특별시 마포구")
        self.assertFalse(result["connected"])
        self.assertEqual(result["source"], "juso")

    def test_sbiz_is_explicit_when_key_is_missing(self):
        with patch.dict(os.environ, {}, clear=True):
            result = sbiz_store_search(div_id="signguCd", key="11680")
        self.assertFalse(result["connected"])
        self.assertEqual(result["source"], "sbiz_store")

    def test_support_catalog_is_explicit_when_url_is_missing(self):
        result = support_program_csv_search(url="", region="서울", industry="카페")
        self.assertFalse(result["connected"])
        self.assertEqual(result["source"], "sme_support_csv")


if __name__ == "__main__":
    unittest.main()

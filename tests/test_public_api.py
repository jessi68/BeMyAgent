import json
import os
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from settlement_agent.public_api import address_store_search, juso_address_search, nts_business_status, sbiz_store_search, support_program_csv_search


class _Response:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self):
        return self.payload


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

    def test_juso_api_error_is_returned_without_server_exception(self):
        payload = {"results": {"common": {"errorCode": "E001", "errorMessage": "invalid key"}}}
        with patch.dict(os.environ, {"JUSO_CONFM_KEY": "juso-key"}):
            with patch("settlement_agent.public_api.urlopen", return_value=_Response(payload)):
                result = juso_address_search("서울특별시 마포구")
        self.assertFalse(result["connected"])
        self.assertIn("E001", result["reason"])
        self.assertEqual(result["results"], [])

    def test_juso_missing_total_count_is_returned_without_server_exception(self):
        payload = {"results": {"common": {}, "juso": []}}
        with patch.dict(os.environ, {"JUSO_CONFM_KEY": "juso-key"}):
            with patch("settlement_agent.public_api.urlopen", return_value=_Response(payload)):
                result = juso_address_search("서울특별시 마포구")
        self.assertFalse(result["connected"])
        self.assertEqual(result["total_count"], 0)

    def test_support_catalog_is_explicit_when_url_is_missing(self):
        result = support_program_csv_search(url="", region="서울", industry="카페")
        self.assertFalse(result["connected"])
        self.assertEqual(result["source"], "sme_support_csv")


    def test_store_search_uses_decoded_key_and_official_industry_code(self):
        with patch.dict(os.environ, {"SBIZ_SERVICE_KEY": "encoded%2Bkey"}):
            with patch("settlement_agent.public_api.urlopen", return_value=_Response({"body": {"totalCount": 0, "items": {"item": []}}})) as mocked:
                sbiz_store_search(div_id="adongCd", key="11440120", industry_code="Q", count=10)
        query = parse_qs(urlparse(mocked.call_args.args[0].full_url).query)
        self.assertEqual(query["ServiceKey"], ["encoded+key"])
        self.assertEqual(query["indsLclsCd"], ["Q"])

    def test_address_store_search_chains_address_code_to_store_lookup(self):
        address_payload = {"results": {"common": {"totalCount": "1"}, "juso": [{"roadAddr": "서울 마포구 양화로 45", "admCd": "1144012000"}]}}
        store_payload = {"body": {"totalCount": 1, "items": {"item": [{"bizesNm": "테스트카페"}]}}}
        with patch.dict(os.environ, {"JUSO_CONFM_KEY": "juso-key", "SBIZ_SERVICE_KEY": "sbiz-key"}):
            with patch("settlement_agent.public_api.urlopen", side_effect=[_Response(address_payload), _Response(store_payload)]) as mocked:
                result = address_store_search(keyword="마포구 양화로 45", count=20)
        self.assertEqual(result["administrative_dong_code"], "11440120")
        self.assertEqual(result["total_count"], 1)
        self.assertEqual(result["stores"][0]["bizesNm"], "테스트카페")
        self.assertEqual(mocked.call_count, 2)


if __name__ == "__main__":
    unittest.main()

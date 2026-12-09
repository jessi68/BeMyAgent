"""Official public API adapters used by the small-business agent."""
from __future__ import annotations

import json
import csv
import io
import os
import re
from urllib.parse import unquote, urlencode
from urllib.request import Request, urlopen


class PublicApiError(RuntimeError):
    pass


def _service_key(name: str) -> str | None:
    value = os.getenv(name) or None
    # data.go.kr keys are often copied in encoded form; urlencode() must not double-encode them.
    return unquote(value) if value else None


def nts_business_status(business_registration_number: str) -> dict:
    key = _service_key("NTS_SERVICE_KEY")
    if not key:
        return {"connected": False, "source": "nts", "reason": "NTS_SERVICE_KEY is not configured"}
    number = re.sub(r"\D", "", business_registration_number)
    if len(number) != 10:
        raise ValueError("business_registration_number must contain 10 digits")
    url = "https://api.odcloud.kr/api/nts-businessman/v1/status?" + urlencode({"serviceKey": key})
    body = json.dumps({"b_no": [number]}).encode("utf-8")
    request = Request(url, data=body, headers={"Content-Type": "application/json", "Accept": "application/json"}, method="POST")
    try:
        with urlopen(request, timeout=10) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise PublicApiError(f"NTS status lookup failed: {exc}") from exc
    item = (payload.get("data") or [{}])[0]
    return {
        "connected": True,
        "verified": item.get("valid") == "01" or item.get("b_stt_cd") is not None,
        "source": "국세청 사업자등록정보 상태조회",
        "status": item.get("b_stt"),
        "status_code": item.get("b_stt_cd"),
        "tax_type": item.get("tax_type"),
        "closed_on": item.get("end_dt") or None,
        "raw_response": item,
    }


def juso_address_search(keyword: str, page: int = 1, count: int = 10) -> dict:
    key = _service_key("JUSO_CONFM_KEY")
    if not key:
        return {"connected": False, "source": "juso", "reason": "JUSO_CONFM_KEY is not configured"}
    if not str(keyword).strip():
        raise ValueError("keyword is required")
    params = {
        "confmKey": key,
        "currentPage": page,
        "countPerPage": count,
        "keyword": keyword,
        "hstryInfoYn": "N",
        "resultType": "json",
    }
    url = "https://business.juso.go.kr/addrlink/addrLinkApi.do?" + urlencode(params)
    try:
        with urlopen(Request(url, headers={"Accept": "application/json"}), timeout=10) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise PublicApiError(f"Juso address lookup failed: {exc}") from exc
    results = payload.get("results", {}) if isinstance(payload, dict) else {}
    common = results.get("common", {}) if isinstance(results, dict) else {}
    error_code = str(common.get("errorCode", "")).strip()
    total_count = common.get("totalCount")
    if error_code and error_code not in {"0", "00"}:
        return {
            "connected": False,
            "source": "juso",
            "reason": f"도로명주소 API 오류({error_code}): {common.get('errorMessage') or '인증키 또는 요청값을 확인하세요.'}",
            "results": [],
            "total_count": 0,
        }
    if total_count is None:
        return {
            "connected": False,
            "source": "juso",
            "reason": "도로명주소 API 응답에 검색 결과 수가 없습니다. 인증키 형식과 환경변수를 확인하세요.",
            "results": [],
            "total_count": 0,
        }
    return {
        "connected": True,
        "source": "행정안전부 도로명주소 검색 API",
        "total_count": int(total_count),
        "results": results.get("juso", []) if isinstance(results, dict) else [],
    }


def sbiz_store_search(*, div_id: str, key: str, industry_code: str | None = None, page: int = 1, count: int = 20) -> dict:
    """Search stores from the approved 소상공인시장진흥공단 API."""
    service_key = _service_key("SBIZ_SERVICE_KEY")
    if not service_key:
        return {"connected": False, "source": "sbiz_store", "reason": "SBIZ_SERVICE_KEY is not configured"}
    if div_id not in {"ctprvnCd", "signguCd", "adongCd"} or not str(key).strip():
        raise ValueError("div_id must be ctprvnCd, signguCd, or adongCd and key is required")
    params = {
        "ServiceKey": service_key,
        "pageNo": max(1, page),
        "numOfRows": min(max(1, count), 1000),
        "divId": div_id,
        "key": key,
        "type": "json",
    }
    if industry_code:
        params["indsLclsCd"] = industry_code
    url = "https://apis.data.go.kr/B553077/api/open/sdsc2/storeListInDong?" + urlencode(params)
    try:
        with urlopen(Request(url, headers={"Accept": "application/json"}), timeout=10) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise PublicApiError(f"SBIZ store lookup failed: {exc}") from exc
    body = payload.get("body", payload)
    return {
        "connected": True,
        "source": "소상공인시장진흥공단 상가(상권)정보 API",
        "total_count": int(body.get("totalCount", 0)),
        "items": body.get("items", {}).get("item", []) if isinstance(body.get("items"), dict) else [],
    }



def address_store_search(*, keyword: str, industry_code: str | None = None, page: int = 1, count: int = 100) -> dict:
    """Resolve an address, derive the 8-digit administrative-area code, then list stores."""
    address = juso_address_search(keyword, 1, 10)
    if not address.get("connected"):
        return {"connected": False, "source": "juso+sbiz", "address": address, "stores": [], "reason": address.get("reason")}
    candidates = address.get("results") or []
    selected = next((item for item in candidates if str(item.get("admCd", "")).strip()), None)
    if not selected:
        return {"connected": True, "source": "juso+sbiz", "address": address, "stores": [], "reason": "주소 결과에 행정구역 코드가 없습니다."}
    adm_cd = str(selected["admCd"]).strip()
    dong_code = adm_cd[:8]
    stores = sbiz_store_search(div_id="adongCd", key=dong_code, industry_code=industry_code, page=page, count=count)
    return {
        "connected": bool(stores.get("connected")),
        "source": "행정안전부 도로명주소 검색 API + 소상공인시장진흥공단 상가(상권)정보 API",
        "address": selected,
        "administrative_dong_code": dong_code,
        "stores": stores.get("items", []),
        "total_count": stores.get("total_count", 0),
        "reason": stores.get("reason"),
    }


def support_program_csv_search(*, url: str, region: str, industry: str, limit: int = 10) -> dict:
    """Search the official SME-support CSV URL configured by the deployment."""
    if not url:
        return {"connected": False, "source": "sme_support_csv", "reason": "SUPPORT_PROGRAM_CSV_URL is not configured"}
    try:
        with urlopen(Request(url, headers={"Accept": "text/csv"}), timeout=15) as response:
            raw = response.read()
        text = raw.decode("utf-8-sig", errors="replace")
        rows = list(csv.DictReader(io.StringIO(text)))
    except Exception as exc:
        raise PublicApiError(f"SME support CSV lookup failed: {exc}") from exc
    region_text = str(region).replace(" ", "")
    industry_text = str(industry).lower()
    matched = []
    for row in rows:
        haystack = " ".join(str(value or "") for value in row.values()).lower()
        if region_text and region_text not in haystack.replace(" ", "") and "전국" not in haystack:
            continue
        if industry_text and industry_text not in haystack and not any(word in haystack for word in ("소상공인", "중소기업")):
            continue
        matched.append(row)
        if len(matched) >= max(1, limit):
            break
    return {"connected": True, "source": "중소벤처기업부 중소기업지원사업목록 CSV", "total_count": len(matched), "items": matched}

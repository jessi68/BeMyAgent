"""Small, privacy-aware Kakao Local proxy adapter for nearby-market candidates."""
from __future__ import annotations

import json
import os
from copy import deepcopy
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def _get(path: str, params: dict[str, str]) -> dict:
    base = os.getenv("KSKILL_PROXY_BASE_URL", "https://k-skill-proxy.nomadamas.org").rstrip("/")
    query = urlencode(params)
    request = Request(f"{base}{path}?{query}", headers={"Accept": "application/json"})
    with urlopen(request, timeout=8) as response:
        return json.loads(response.read().decode("utf-8"))


def mask_address(address: str) -> str:
    tokens = [token for token in str(address or "").split() if token]
    if len(tokens) <= 2:
        return " ".join(tokens)
    return " ".join(tokens[:2] + ["***"])


def _documents(result: dict) -> list[dict]:
    return result.get("documents", []) if isinstance(result, dict) else []

_NEARBY_CACHE: dict[tuple[str, int, str], dict] = {}


def nearby_candidates(address: str, radius: int = 500, industry: str = "") -> dict:
    """Find candidates only; caller must obtain user confirmation before using them."""
    address = str(address or "").strip()
    if not address:
        raise ValueError("address is required")
    if radius < 100 or radius > 2000:
        raise ValueError("radius must be between 100 and 2000 meters")
    cache_key = (address, radius, str(industry).strip())
    if cache_key in _NEARBY_CACHE:
        return deepcopy(_NEARBY_CACHE[cache_key])
    geocode = _documents(_get("/v1/kakao-map/search/keyword", {"q": address, "size": "1"}))
    if not geocode:
        return {"source": "kakao_local", "status": "not_found", "masked_address": mask_address(address), "candidates": {}}
    center = geocode[0]
    x, y = str(center.get("x", "")), str(center.get("y", ""))
    if not x or not y:
        return {"source": "kakao_local", "status": "geocode_incomplete", "masked_address": mask_address(address), "candidates": {}}
    categories = {
        "cafes": {"code": "CE7", "label": "카페"},
        "restaurants": {"code": "FD6", "label": "음식점"},
        "subway": {"code": "SW8", "label": "지하철역"},
        "tourist": {"code": "AT4", "label": "관광명소"},
        "hospitals": {"code": "HP8", "label": "병원"},
    }
    candidates: dict[str, dict] = {}
    for key, spec in categories.items():
        docs = _documents(_get("/v1/kakao-map/search/category", {
            "category_group_code": spec["code"], "x": x, "y": y,
            "radius": str(radius), "sort": "distance", "size": "15",
        }))
        docs = sorted(
            docs,
            key=lambda item: (
                int(item.get("distance")) if str(item.get("distance", "")).isdigit() else 10**9,
                str(item.get("place_name") or ""),
            ),
        )
        candidates[key] = {"label": spec["label"], "count": len(docs), "samples": [
            {"name": item.get("place_name"), "distance": item.get("distance"), "url": item.get("place_url")}
            for item in docs[:5]
        ]}
    same_key = {
        "카페": "cafes",
        "음식점": "restaurants",
        "식당": "restaurants",
    }.get(str(industry).strip())
    same_industry = candidates.get(same_key) if same_key else {
        "label": str(industry).strip() or "업종 미지정",
        "count": None,
        "samples": [],
        "note": "해당 업종의 동종 분류는 사용자 확인이 필요합니다.",
    }
    adjacent_industries = [
        value for key, value in candidates.items() if key != same_key
    ]
    result = {
        "source": "kakao_local",
        "status": "needs_user_confirmation",
        "masked_address": mask_address(address),
        "radius_m": radius,
        "industry": industry,
        "same_industry": same_industry,
        "adjacent_industries": adjacent_industries,
        "candidates": candidates,
        "note": "동종·인접 업종 후보 검색 결과이며 실제 주변 상권으로 확정하지 않았습니다.",
    }
    _NEARBY_CACHE[cache_key] = deepcopy(result)
    return deepcopy(result)

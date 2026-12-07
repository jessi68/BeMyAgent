"""KakaoTalk export parsing and deterministic fallback extraction."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
import re

from .models import SettlementEvent


@dataclass(frozen=True)
class KakaoMessage:
    source_id: str
    sender: str
    text: str
    occurred_at: datetime | None = None


# Supports common KakaoTalk text export lines such as:
# 2026. 12. 6. 오후 2:30, 홍길동 : 입금 30,000원
_LINE = re.compile(r"^(?P<date>\d{4}[./년 -]+\d{1,2}[./월 -]+\d{1,2}[일.]*)\s*(?P<ampm>오전|오후)?\s*(?P<time>\d{1,2}:\d{2})?,?\s*(?P<sender>[^:]+?)\s*:\s*(?P<text>.+)$")
_AMOUNT = re.compile(r"(?P<sign>-)?(?P<amount>[0-9]+(?:\.[0-9]+)?[0-9,]*)\s*(?:원|만원|만 원)?")
_KOREAN_AMOUNT = {"일": 1, "이": 2, "삼": 3, "사": 4, "오": 5, "육": 6, "칠": 7, "팔": 8, "구": 9, "십": 10}


def parse_kakao_export(text: str) -> list[KakaoMessage]:
    messages: list[KakaoMessage] = []
    for index, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        match = _LINE.match(line)
        if not match:
            # Keep unmatched lines as evidence instead of silently dropping them.
            messages.append(KakaoMessage(f"line-{index}", "unknown", line))
            continue
        occurred_at = _parse_datetime(match.group("date"), match.group("ampm"), match.group("time"))
        messages.append(KakaoMessage(f"line-{index}", match.group("sender").strip(), match.group("text").strip(), occurred_at))
    return messages


def _parse_datetime(raw_date: str, ampm: str | None, raw_time: str | None) -> datetime | None:
    nums = [int(value) for value in re.findall(r"\d+", raw_date)]
    if len(nums) < 3:
        return None
    hour, minute = (0, 0)
    if raw_time:
        hour, minute = map(int, raw_time.split(":"))
        if ampm == "오후" and hour < 12:
            hour += 12
    return datetime(nums[0], nums[1], nums[2], hour, minute)


class KakaoRuleExtractor:
    """Conservative fallback; ambiguous amounts are left for review."""

    def extract(self, message: str, source_id: str):
        amount = _amount(message)
        confidence = Decimal("0.93")
        if any(phrase in message for phrase in ("입금하지 않았", "입금 안 했", "송금하지 않았", "수정할 필요 없", "수정 안 해도")):
            return []
        if any(word in message for word in ("API 사용료", "서버비", "툴 사용료", "외부 비용")) and amount is not None:
            return [SettlementEvent("expense", source_id, message, confidence, amount=amount, category="third_party")]
        if any(word in message for word in ("감액", "차감")) and amount is not None:
            status = "approved" if any(word in message for word in ("합의", "동의", "확정")) else "proposed"
            return [SettlementEvent("deduction", source_id, message, confidence, amount=amount, status=status)]
        if any(word in message for word in ("범위 변경", "기능 추가", "요구사항 추가")):
            status = "approved" if any(word in message for word in ("승인", "확정", "진행")) else "proposed"
            return [SettlementEvent("scope_change", source_id, message, confidence, amount=amount, status=status, work_kind="scope_change")]
        if any(word in message for word in ("납품", "전달", "배포")):
            accepted = True if any(word in message for word in ("승인", "확정", "수령")) else False
            return [SettlementEvent("delivery", source_id, message, confidence, accepted=accepted)]
        if any(word in message for word in ("검수", "반려")):
            status = "rejected" if "반려" in message else ("accepted" if any(word in message for word in ("승인", "통과", "확정")) else None)
            return [SettlementEvent("review", source_id, message, confidence, status=status)]
        if any(word in message for word in ("입금", "송금", "보냈", "이체")) and amount is not None:
            status = "proposed" if any(word in message for word in ("예정", "가능할까요", "확인 부탁", "할게요")) else None
            return [SettlementEvent("payment", source_id, message, confidence if status is None else Decimal("0.75"), amount=amount, status=status)]
        revision = re.search(r"(?:수정\s*(\d+)\s*(?:회|차)?|(\d+)\s*차\s*수정)", message)
        if revision:
            count = revision.group(1) or revision.group(2)
            confidence_value = Decimal("0.75") if any(word in message for word in ("가능할까요", "예정", "취소", "철회")) else confidence
            return [SettlementEvent("revision_request", source_id, message, confidence_value, quantity=Decimal(count))]
        if "수정" in message:
            return [SettlementEvent("revision_request", source_id, message, Decimal("0.65"))]
        if "추가" in message:
            match = re.search(r"(?P<kind>[가-힣A-Za-z]+)\s*(?P<qty>\d+(?:\.\d+)?)?\s*(?:개|건|장)?\s*추가", message)
            kind = match.group("kind") if match else None
            quantity = Decimal(match.group("qty")) if match and match.group("qty") else None
            return [SettlementEvent("extra_work", source_id, message, confidence, amount=amount, quantity=quantity, work_kind=kind)]
        return []


def _amount(text: str) -> Decimal | None:
    match = _AMOUNT.search(text)
    if match:
        number = Decimal(match.group("amount").replace(",", ""))
        if match.group("sign"):
            number = -number
    else:
        korean = re.search(r"([일이삼사오육칠팔구십])\s*만원?", text)
        if not korean:
            return None
        number = Decimal(_KOREAN_AMOUNT[korean.group(1)]) * 10000
        return number
    if "만원" in text or "만 원" in text:
        number *= 10000
    return number

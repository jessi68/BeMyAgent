"""Create or reuse an isolated SQLite case for mobile Kakao E2E testing."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from settlement_agent.case_store import CaseStore  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Bootstrap a reusable mobile Kakao test case")
    parser.add_argument("--db", default="data/mobile-test.sqlite3")
    parser.add_argument("--vendor-id", default="mobile-test-vendor")
    parser.add_argument("--vendor-name", default="모바일 테스트 외주사")
    parser.add_argument("--case-id", default="mobile-test-case")
    parser.add_argument("--title", default="모바일 카카오 정산 테스트")
    args = parser.parse_args()

    db_path = Path(args.db)
    if not db_path.is_absolute():
        db_path = ROOT / db_path
    db_path.parent.mkdir(parents=True, exist_ok=True)

    store = CaseStore(str(db_path))
    try:
        store.add_vendor(args.vendor_id, args.vendor_name)
    except sqlite3.IntegrityError:
        pass  # Re-running the bootstrap must be safe.

    try:
        store.get_case(args.case_id)
    except KeyError:
        store.create_case(
            args.vendor_id,
            args.title,
            {
                "base_fee": "150000",
                "included_revisions": 1,
                "revision_fee": "10000",
                "response_sla_days": 2,
            },
            case_id=args.case_id,
        )

    result = {
        "db": str(db_path),
        "vendor_id": args.vendor_id,
        "case_id": args.case_id,
        "powershell": [
            f'$env:SETTLEMENT_DB="{db_path}"',
            f'$env:KAKAO_DEFAULT_CASE_ID="{args.case_id}"',
            '$env:WEBHOOK_HOST="0.0.0.0"',
            '$env:WEBHOOK_PORT="8787"',
        ],
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Small SQLite case store for multi-vendor settlement workflows."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import sqlite3
from typing import Any
from uuid import uuid4


@dataclass(frozen=True)
class StoredMessage:
    message_id: str
    case_id: str
    sender: str
    text: str
    occurred_at: str | None


@dataclass(frozen=True)
class DraftRecord:
    draft_id: str
    case_id: str
    text: str
    status: str
    approved_by: str | None


class CaseStore:
    def __init__(self, path: str = ":memory:"):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS vendors (
            vendor_id TEXT PRIMARY KEY, display_name TEXT NOT NULL,
            kakao_recipient_id TEXT, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS cases (
            case_id TEXT PRIMARY KEY, vendor_id TEXT NOT NULL REFERENCES vendors(vendor_id),
            title TEXT NOT NULL, rules_json TEXT NOT NULL, status TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS messages (
            message_id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES cases(case_id),
            sender TEXT NOT NULL, text TEXT NOT NULL, occurred_at TEXT, raw_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS drafts (
            draft_id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES cases(case_id),
            text TEXT NOT NULL, status TEXT NOT NULL, approved_by TEXT, approved_at TEXT
        );
        CREATE TABLE IF NOT EXISTS chat_bindings (
            chat_id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES cases(case_id),
            bound_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS outbound_sends (
            draft_id TEXT PRIMARY KEY REFERENCES drafts(draft_id),
            provider_message_id TEXT NOT NULL, sent_at TEXT NOT NULL
        );
        """)
        self.db.commit()

    def add_vendor(self, vendor_id: str, display_name: str, kakao_recipient_id: str | None = None) -> None:
        self.db.execute("INSERT INTO vendors VALUES (?, ?, ?, ?)", (vendor_id, display_name, kakao_recipient_id, _now()))
        self.db.commit()

    def set_vendor_recipient(self, vendor_id: str, recipient_id: str) -> None:
        self.db.execute("UPDATE vendors SET kakao_recipient_id = ? WHERE vendor_id = ?", (recipient_id, vendor_id))
        self.db.commit()

    def create_case(self, vendor_id: str, title: str, rules: dict[str, Any], case_id: str | None = None) -> str:
        case_id = case_id or str(uuid4())
        self.db.execute("INSERT INTO cases VALUES (?, ?, ?, ?, ?, ?)", (case_id, vendor_id, title, json.dumps(rules, ensure_ascii=False, default=str), "open", _now()))
        self.db.commit()
        return case_id

    def get_case(self, case_id: str) -> sqlite3.Row:
        row = self.db.execute("SELECT * FROM cases WHERE case_id = ?", (case_id,)).fetchone()
        if row is None:
            raise KeyError(f"case not found: {case_id}")
        return row

    def list_cases(self, vendor_id: str | None = None) -> list[sqlite3.Row]:
        if vendor_id:
            return list(self.db.execute("SELECT * FROM cases WHERE vendor_id = ? ORDER BY created_at", (vendor_id,)))
        return list(self.db.execute("SELECT * FROM cases ORDER BY created_at"))

    def list_vendors(self) -> list[sqlite3.Row]:
        return list(self.db.execute("SELECT * FROM vendors ORDER BY created_at"))

    def bind_chat(self, chat_id: str, case_id: str) -> None:
        self.get_case(case_id)
        self.db.execute("INSERT INTO chat_bindings VALUES (?, ?, ?) ON CONFLICT(chat_id) DO UPDATE SET case_id = excluded.case_id, bound_at = excluded.bound_at", (chat_id, case_id, _now()))
        self.db.commit()

    def case_for_chat(self, chat_id: str) -> str | None:
        row = self.db.execute("SELECT case_id FROM chat_bindings WHERE chat_id = ?", (chat_id,)).fetchone()
        return row["case_id"] if row else None

    def add_message(self, case_id: str, message_id: str, sender: str, text: str, occurred_at: str | None, raw: dict[str, Any]) -> bool:
        if isinstance(occurred_at, datetime):
            occurred_at = occurred_at.isoformat(timespec="seconds")
        try:
            self.db.execute("INSERT INTO messages VALUES (?, ?, ?, ?, ?, ?)", (message_id, case_id, sender, text, occurred_at, json.dumps(raw, ensure_ascii=False, default=str)))
        except sqlite3.IntegrityError:
            return False
        self.db.commit()
        return True

    def messages(self, case_id: str) -> list[StoredMessage]:
        return [StoredMessage(row["message_id"], row["case_id"], row["sender"], row["text"], row["occurred_at"]) for row in self.db.execute("SELECT * FROM messages WHERE case_id = ? ORDER BY occurred_at, rowid", (case_id,))]

    def save_draft(self, case_id: str, text: str) -> str:
        draft_id = str(uuid4())
        self.db.execute("INSERT INTO drafts VALUES (?, ?, ?, 'pending', NULL, NULL)", (draft_id, case_id, text))
        self.db.commit()
        return draft_id

    def get_draft(self, draft_id: str) -> DraftRecord:
        row = self.db.execute("SELECT * FROM drafts WHERE draft_id = ?", (draft_id,)).fetchone()
        if row is None:
            raise KeyError(f"draft not found: {draft_id}")
        return DraftRecord(row["draft_id"], row["case_id"], row["text"], row["status"], row["approved_by"])

    def approve_draft(self, draft_id: str, approved_by: str) -> None:
        changed = self.db.execute("UPDATE drafts SET status = 'approved', approved_by = ?, approved_at = ? WHERE draft_id = ? AND status = 'pending'", (approved_by, _now(), draft_id)).rowcount
        if not changed:
            raise ValueError("draft is missing or not pending")
        self.db.commit()

    def sent_message(self, draft_id: str) -> str | None:
        row = self.db.execute("SELECT provider_message_id FROM outbound_sends WHERE draft_id = ?", (draft_id,)).fetchone()
        return row["provider_message_id"] if row else None

    def record_sent_message(self, draft_id: str, provider_message_id: str) -> None:
        self.db.execute("INSERT OR IGNORE INTO outbound_sends VALUES (?, ?, ?)", (draft_id, provider_message_id, _now()))
        self.db.commit()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")

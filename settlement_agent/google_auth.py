"""Minimal Google OAuth + read-only Drive adapter for the deployable MVP.

Tokens are held in memory for this MVP. Production deployment should replace the
session store with encrypted, expiring server-side storage.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
from urllib.parse import urlencode, urlparse, parse_qs
from urllib.request import Request, urlopen

AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
USERINFO_ENDPOINT = "https://openidconnect.googleapis.com/v1/userinfo"
DRIVE_FILES_ENDPOINT = "https://www.googleapis.com/drive/v3/files"
SCOPES = "openid email profile https://www.googleapis.com/auth/drive.readonly"
_pending: dict[str, float] = {}
_sessions: dict[str, dict] = {}


def configured() -> bool:
    return bool(os.getenv("GOOGLE_CLIENT_ID") and os.getenv("GOOGLE_CLIENT_SECRET") and os.getenv("GOOGLE_REDIRECT_URI"))


def _request_json(request: Request, data: bytes | None = None) -> dict:
    with urlopen(request, data=data, timeout=15) as response:
        return json.loads(response.read().decode("utf-8"))


def begin_login() -> str:
    if not configured():
        raise RuntimeError("Google OAuth 환경변수(GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_REDIRECT_URI)가 필요합니다.")
    state = secrets.token_urlsafe(32)
    _pending[state] = time.time()
    query = urlencode({
        "client_id": os.environ["GOOGLE_CLIENT_ID"],
        "redirect_uri": os.environ["GOOGLE_REDIRECT_URI"],
        "response_type": "code",
        "scope": SCOPES,
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    })
    return f"{AUTH_ENDPOINT}?{query}"


def finish_login(code: str, state: str) -> tuple[str, dict]:
    created = _pending.pop(state, None)
    if not created or time.time() - created > 600:
        raise ValueError("OAuth state가 만료되었거나 일치하지 않습니다.")
    payload = urlencode({
        "code": code,
        "client_id": os.environ["GOOGLE_CLIENT_ID"],
        "client_secret": os.environ["GOOGLE_CLIENT_SECRET"],
        "redirect_uri": os.environ["GOOGLE_REDIRECT_URI"],
        "grant_type": "authorization_code",
    }).encode("utf-8")
    token = _request_json(Request(TOKEN_ENDPOINT, data=payload, headers={"Content-Type": "application/x-www-form-urlencoded"}))
    access_token = str(token.get("access_token", ""))
    if not access_token:
        raise ValueError("Google access token을 받지 못했습니다.")
    user = _request_json(Request(USERINFO_ENDPOINT, headers={"Authorization": f"Bearer {access_token}"}))
    session_id = secrets.token_urlsafe(32)
    _sessions[session_id] = {
        "access_token": access_token,
        "refresh_token": token.get("refresh_token"),
        "expires_at": time.time() + int(token.get("expires_in", 3600)),
        "user": {"sub": user.get("sub"), "email": user.get("email"), "name": user.get("name"), "picture": user.get("picture")},
    }
    return session_id, _sessions[session_id]["user"]


def session(session_id: str | None) -> dict | None:
    if not session_id or session_id not in _sessions:
        return None
    return _sessions[session_id]


def logout(session_id: str | None) -> None:
    if session_id:
        _sessions.pop(session_id, None)


def _folder_id(value: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme in {"http", "https"}:
        parts = [part for part in parsed.path.split("/") if part]
        if "folders" in parts:
            return parts[parts.index("folders") + 1]
        query_id = parse_qs(parsed.query).get("id", [""])[0]
        if query_id:
            return query_id
    return value.strip()


def list_drive_files(session_data: dict, folder_or_url: str = "") -> dict:
    token = str(session_data.get("access_token", ""))
    if not token:
        raise ValueError("Google Drive access token이 없습니다.")
    params = {"pageSize": "100", "fields": "files(id,name,mimeType,modifiedTime,webViewLink),nextPageToken", "orderBy": "modifiedTime desc"}
    folder_id = _folder_id(folder_or_url) if folder_or_url else ""
    if folder_id:
        params["q"] = f"'{folder_id}' in parents and trashed = false"
    query = urlencode(params)
    result = _request_json(Request(f"{DRIVE_FILES_ENDPOINT}?{query}", headers={"Authorization": f"Bearer {token}"}))
    return {"connected": True, "source": "google_drive", "items": result.get("files", []), "next_page_token": result.get("nextPageToken")}

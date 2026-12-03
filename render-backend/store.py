"""SQLite persistence layer for the Render deployment of Hey Chatbot.

Stores permanent user accounts, 15-minute password reset codes, synced
calendar meetings, and redacted triage events with explicit connection closing.
"""

from __future__ import annotations

import contextlib
import sqlite3
import time
from pathlib import Path
from typing import Any, Iterator


class RenderStateStore:
    """Thread-safe per-operation SQLite store for Render Web Service."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._init_schema()

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY,
                    email TEXT UNIQUE NOT NULL,
                    display_name TEXT NOT NULL,
                    password_hash TEXT,
                    auth_provider TEXT NOT NULL DEFAULT 'password',
                    active_profile TEXT NOT NULL DEFAULT 'Internship & Placement',
                    alarm_lead_minutes INTEGER NOT NULL DEFAULT 1,
                    auto_open_meeting_link INTEGER NOT NULL DEFAULT 1,
                    accent_color_hex TEXT NOT NULL DEFAULT '#10B981',
                    mail_calendar_mode TEXT NOT NULL DEFAULT 'permissions',
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS reset_codes (
                    email TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    code_hash TEXT NOT NULL,
                    expires_at INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS meetings (
                    event_id TEXT PRIMARY KEY,
                    date_iso TEXT NOT NULL,
                    title TEXT NOT NULL,
                    start_iso TEXT NOT NULL,
                    end_iso TEXT NOT NULL,
                    meeting_url TEXT,
                    updated_at INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS triage_events (
                    message_id TEXT PRIMARY KEY,
                    category TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    meeting_url TEXT,
                    created_at INTEGER NOT NULL
                )
                """
            )

    @staticmethod
    def _row_to_profile(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "userId": row["user_id"],
            "email": row["email"],
            "displayName": row["display_name"],
            "passwordHash": row["password_hash"],
            "authProvider": row["auth_provider"],
            "activeProfile": row["active_profile"],
            "alarmLeadMinutes": int(row["alarm_lead_minutes"]),
            "autoOpenMeetingLink": bool(row["auto_open_meeting_link"]),
            "accentColorHex": row["accent_color_hex"] or "#10B981",
            "mailCalendarMode": row["mail_calendar_mode"] or "permissions",
            "createdAt": int(row["created_at"]),
            "updatedAt": int(row["updated_at"]),
        }

    def get_user_by_id(self, user_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        return self._row_to_profile(row) if row else None

    def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE email = ?",
                (email.lower(),),
            ).fetchone()
        return self._row_to_profile(row) if row else None

    def lookup_user(self, identifier: str) -> dict[str, Any] | None:
        ident = identifier.strip()
        if "@" in ident:
            return self.get_user_by_email(ident)
        return self.get_user_by_id(ident)

    def upsert_user(self, item: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO users (
                    user_id, email, display_name, password_hash, auth_provider,
                    active_profile, alarm_lead_minutes, auto_open_meeting_link,
                    accent_color_hex, mail_calendar_mode, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    display_name = excluded.display_name,
                    password_hash = excluded.password_hash,
                    active_profile = excluded.active_profile,
                    alarm_lead_minutes = excluded.alarm_lead_minutes,
                    auto_open_meeting_link = excluded.auto_open_meeting_link,
                    accent_color_hex = excluded.accent_color_hex,
                    mail_calendar_mode = excluded.mail_calendar_mode,
                    updated_at = excluded.updated_at
                """,
                (
                    item["userId"],
                    item["email"],
                    item["displayName"],
                    item.get("passwordHash"),
                    item.get("authProvider", "password"),
                    item.get("activeProfile", "Internship & Placement"),
                    int(item.get("alarmLeadMinutes", 1)),
                    1 if item.get("autoOpenMeetingLink", True) else 0,
                    item.get("accentColorHex", "#10B981"),
                    item.get("mailCalendarMode", "permissions"),
                    int(item.get("createdAt", time.time())),
                    int(item.get("updatedAt", time.time())),
                ),
            )

    def save_reset_code(self, email: str, user_id: str, code_hash: str, expires_at: int) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO reset_codes (email, user_id, code_hash, expires_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(email) DO UPDATE SET
                    user_id = excluded.user_id,
                    code_hash = excluded.code_hash,
                    expires_at = excluded.expires_at
                """,
                (email.lower(), user_id, code_hash, expires_at),
            )

    def get_reset_code(self, email: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT email, user_id, code_hash, expires_at FROM reset_codes WHERE email = ?",
                (email.lower(),),
            ).fetchone()
        return dict(row) if row else None

    def delete_reset_code(self, email: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM reset_codes WHERE email = ?", (email.lower(),))

    def save_meetings(self, date_iso: str, events: list[dict[str, Any]]) -> None:
        now = int(time.time())
        with self._connect() as conn:
            conn.execute("DELETE FROM meetings WHERE date_iso = ?", (date_iso,))
            for ev in events:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO meetings (
                        event_id, date_iso, title, start_iso, end_iso, meeting_url, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(ev["eventId"]),
                        date_iso,
                        str(ev["title"]),
                        str(ev["startIso"]),
                        str(ev.get("endIso") or ev["startIso"]),
                        ev.get("meetingUrl"),
                        now,
                    ),
                )

    def list_meetings(self, date_iso: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT event_id, title, start_iso, end_iso, meeting_url FROM meetings WHERE date_iso = ?",
                (date_iso,),
            ).fetchall()
        return [
            {
                "eventId": r["event_id"],
                "title": r["title"],
                "startIso": r["start_iso"],
                "endIso": r["end_iso"],
                "meetingUrl": r["meeting_url"],
            }
            for r in rows
        ]

    def save_triage_event(self, payload: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO triage_events (
                    message_id, category, summary, meeting_url, created_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    str(payload.get("messageId") or ""),
                    str(payload.get("category") or "GENERAL"),
                    str(payload.get("summary") or ""),
                    payload.get("meetingUrl"),
                    int(time.time()),
                ),
            )

    def list_recent_triage(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT message_id, category, summary, meeting_url, created_at
                FROM triage_events ORDER BY created_at DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [
            {
                "messageId": r["message_id"],
                "category": r["category"],
                "summary": r["summary"],
                "meetingUrl": r["meeting_url"],
                "createdAt": int(r["created_at"]),
            }
            for r in rows
        ]

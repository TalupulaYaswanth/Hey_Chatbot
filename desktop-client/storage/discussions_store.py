"""Local discussion storage for Hey Chatbot laptop application.

Persists discussions per user in local SQLite (data/discussions.db) AND writes
human-readable JSON/Markdown files inside data/discussions/<userId>/ so users
always own their discussion files locally.
"""

from __future__ import annotations

import contextlib
import json
import re
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

DESKTOP_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = DESKTOP_ROOT / "data" / "discussions.db"
DEFAULT_FILES_DIR = DESKTOP_ROOT / "data" / "discussions"

DISCUSSION_CATEGORIES: tuple[str, ...] = (
    "CODING_MENTOR",
    "MEETING_INVITE",
    "INTERNSHIP_URGENT",
    "ACADEMIC",
    "GENERAL",
)


@dataclass
class DiscussionRecord:
    discussion_id: str
    user_id: str
    title: str
    category: str
    messages: list[dict[str, Any]] = field(default_factory=list)
    created_at: int = 0
    updated_at: int = 0
    file_path: str = ""


class DiscussionsStore:
    """Manages local discussion files and analytics for charts."""

    def __init__(
        self,
        db_path: Path = DEFAULT_DB_PATH,
        files_dir: Path = DEFAULT_FILES_DIR,
    ) -> None:
        self.db_path = db_path
        self.files_dir = files_dir
        self._init_db()

    @contextlib.contextmanager
    def _connect_db(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.files_dir.mkdir(parents=True, exist_ok=True)
        with self._connect_db() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS discussions (
                    discussion_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    category TEXT NOT NULL,
                    messages_json TEXT NOT NULL,
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    file_path TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def _user_dir(self, user_id: str) -> Path:
        safe_uid = "".join(ch for ch in user_id if ch.isalnum() or ch in ("_", "-", ".")) or "default"
        path = self.files_dir / safe_uid
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _write_local_files(self, record: DiscussionRecord) -> Path:
        user_dir = self._user_dir(record.user_id)
        json_path = user_dir / f"{record.discussion_id}.json"
        md_path = user_dir / f"{record.discussion_id}.md"

        json_payload = {
            "discussionId": record.discussion_id,
            "userId": record.user_id,
            "title": record.title,
            "category": record.category,
            "createdAt": record.created_at,
            "updatedAt": record.updated_at,
            "messages": record.messages,
        }
        json_path.write_text(json.dumps(json_payload, indent=2), encoding="utf-8")

        md_lines = [
            f"# {record.title}",
            "",
            f"- Category: `{record.category}`",
            f"- User: `{record.user_id}`",
            f"- Updated: `{datetime.fromtimestamp(record.updated_at, tz=timezone.utc).isoformat()}`",
            "",
        ]
        for msg in record.messages:
            role = str(msg.get("role", "user")).upper()
            text = str(msg.get("text", ""))
            ts = msg.get("ts", "")
            md_lines.append(f"### {role} ({ts})")
            md_lines.append(text)
            md_lines.append("")
        md_path.write_text("\n".join(md_lines), encoding="utf-8")
        return json_path

    def create_discussion(
        self,
        user_id: str,
        title: str,
        category: str = "GENERAL",
        initial_message: str | None = None,
        role: str = "user",
    ) -> DiscussionRecord:
        now = int(time.time())
        clean_cat = category if category in DISCUSSION_CATEGORIES else "GENERAL"
        disc_id = f"disc_{now}_{uuid.uuid4().hex[:6]}"
        messages: list[dict[str, Any]] = []
        if initial_message and initial_message.strip():
            messages.append(
                {
                    "role": role,
                    "text": initial_message.strip(),
                    "ts": datetime.fromtimestamp(now, tz=timezone.utc).isoformat(),
                }
            )

        record = DiscussionRecord(
            discussion_id=disc_id,
            user_id=user_id,
            title=title.strip()[:120] or "Untitled Discussion",
            category=clean_cat,
            messages=messages,
            created_at=now,
            updated_at=now,
        )
        file_path = self._write_local_files(record)
        record.file_path = str(file_path)

        with self._connect_db() as conn:
            conn.execute(
                """
                INSERT INTO discussions (
                    discussion_id, user_id, title, category,
                    messages_json, created_at, updated_at, file_path
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.discussion_id,
                    record.user_id,
                    record.title,
                    record.category,
                    json.dumps(record.messages),
                    record.created_at,
                    record.updated_at,
                    record.file_path,
                ),
            )
            conn.commit()
        return record

    def append_message(
        self,
        discussion_id: str,
        role: str,
        text: str,
    ) -> DiscussionRecord:
        record = self.get_discussion(discussion_id)
        if record is None:
            raise KeyError(f"Discussion not found: {discussion_id}")

        now = int(time.time())
        record.messages.append(
            {
                "role": role,
                "text": text.strip(),
                "ts": datetime.fromtimestamp(now, tz=timezone.utc).isoformat(),
            }
        )
        record.updated_at = now
        file_path = self._write_local_files(record)
        record.file_path = str(file_path)

        with self._connect_db() as conn:
            conn.execute(
                """
                UPDATE discussions
                SET messages_json = ?, updated_at = ?, file_path = ?
                WHERE discussion_id = ?
                """,
                (json.dumps(record.messages), record.updated_at, record.file_path, discussion_id),
            )
            conn.commit()
        return record

    def get_discussion(self, discussion_id: str) -> DiscussionRecord | None:
        with self._connect_db() as conn:
            row = conn.execute(
                """
                SELECT discussion_id, user_id, title, category,
                       messages_json, created_at, updated_at, file_path
                FROM discussions WHERE discussion_id = ?
                """,
                (discussion_id,),
            ).fetchone()
        if not row:
            return None
        return DiscussionRecord(
            discussion_id=row[0],
            user_id=row[1],
            title=row[2],
            category=row[3],
            messages=json.loads(row[4]),
            created_at=int(row[5]),
            updated_at=int(row[6]),
            file_path=row[7],
        )

    def list_discussions(self, user_id: str, query: str = "") -> list[DiscussionRecord]:
        with self._connect_db() as conn:
            rows = conn.execute(
                """
                SELECT discussion_id, user_id, title, category,
                       messages_json, created_at, updated_at, file_path
                FROM discussions
                WHERE user_id = ?
                ORDER BY updated_at DESC
                """,
                (user_id,),
            ).fetchall()
        results: list[DiscussionRecord] = []
        q = query.strip().lower()
        for row in rows:
            rec = DiscussionRecord(
                discussion_id=row[0],
                user_id=row[1],
                title=row[2],
                category=row[3],
                messages=json.loads(row[4]),
                created_at=int(row[5]),
                updated_at=int(row[6]),
                file_path=row[7],
            )
            if q and q not in rec.title.lower() and q not in rec.category.lower():
                continue
            results.append(rec)
        return results

    def delete_discussion(self, discussion_id: str) -> None:
        existing = self.get_discussion(discussion_id)
        if existing and existing.file_path:
            json_p = Path(existing.file_path)
            md_p = json_p.with_suffix(".md")
            for p in (json_p, md_p):
                if p.is_file():
                    p.unlink()
        with self._connect_db() as conn:
            conn.execute("DELETE FROM discussions WHERE discussion_id = ?", (discussion_id,))
            conn.commit()

    def get_analytics(self, user_id: str) -> dict[str, Any]:
        """Compute category breakdown and 7-day trend counts for UI charts."""
        records = self.list_discussions(user_id)
        by_category: dict[str, int] = {cat: 0 for cat in DISCUSSION_CATEGORIES}
        total_messages = 0

        today = datetime.now(timezone.utc).date()
        last_7_days: dict[str, int] = {
            (today - timedelta(days=offset)).isoformat(): 0
            for offset in range(6, -1, -1)
        }

        for rec in records:
            by_category[rec.category] = by_category.get(rec.category, 0) + 1
            total_messages += len(rec.messages)
            day_key = datetime.fromtimestamp(rec.updated_at, tz=timezone.utc).date().isoformat()
            if day_key in last_7_days:
                last_7_days[day_key] += 1

        return {
            "totalDiscussions": len(records),
            "totalMessages": total_messages,
            "byCategory": by_category,
            "last7Days": last_7_days,
            "storageDir": str(self._user_dir(user_id)),
        }

    def get_or_create_chat_thread(self, user_id: str) -> DiscussionRecord:
        existing = next((r for r in self.list_discussions(user_id) if r.title == "AI Co-Pilot Chat"), None)
        return existing or self.create_discussion(user_id=user_id, title="AI Co-Pilot Chat", category="GENERAL")

    @staticmethod
    def classify_category(text: str) -> str:
        lower = text.lower()
        if any(w in lower for w in ("intern", "placement", "interview", "shortlist", "resume")):
            return "INTERNSHIP_URGENT"
        if any(w in lower for w in ("meet", "zoom", "teams", "calendar", "alarm", "remind", "schedule")):
            return "MEETING_INVITE"
        if any(w in lower for w in ("leetcode", "codeforces", "algorithm", "coding", "dsa", "dp", "graph")):
            return "CODING_MENTOR"
        if any(w in lower for w in ("staff", "professor", "faculty", "assignment", "exam", "class", "lecture", "deadline", "submission")):
            return "ACADEMIC"
        return "GENERAL"

    def build_local_context_summary(self, user_id: str, max_items: int = 6) -> str:
        records = self.list_discussions(user_id)[:max_items]
        lines: list[str] = []
        for rec in records:
            snippet = " | ".join(f"{m.get('role', 'user')}: {str(m.get('text', ''))[:120]}" for m in rec.messages[-2:])
            lines.append(f"- [{rec.category}] {rec.title}: {snippet}")
        return "\n".join(lines)

    def save_chat_and_trigger(
        self,
        user_id: str,
        prompt: str,
        reply: str,
        actions: list[dict[str, Any]] | None = None,
    ) -> DiscussionRecord | None:
        thread = self.get_or_create_chat_thread(user_id)
        if prompt.strip():
            self.append_message(thread.discussion_id, "user", prompt)
        if reply.strip():
            self.append_message(thread.discussion_id, "assistant", reply)

        lower = prompt.lower()
        has_trigger = any((a.get("type") == "save_discussion") for a in (actions or [])) or any(
            w in lower for w in ("save", "store", "remember", "note", "staff", "track", "monitor", "assignment", "deadline", "internship", "remind")
        )
        if not has_trigger:
            return None

        clean_title = re.sub(
            r"(?i)^(?:hey\s+chatbot[,:\s]*|save|store|remember|note|track|monitor)\s*",
            "",
            prompt.strip(),
        ).strip()[:64] or "Monitored Update"
        return self.create_discussion(
            user_id=user_id,
            title=clean_title,
            category=self.classify_category(prompt),
            initial_message=f"Saved locally from chat:\nUser: {prompt}\nHey Chatbot: {reply}",
        )

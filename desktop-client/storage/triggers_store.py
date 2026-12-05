"""Device-local Link Triggers & Installed App Triggers for Hey Chatbot Windows Desktop.

Persists triggers in local SQLite (data/triggers.db) and data/triggers/<userId>.json
with zero server storage. Discovers installed Windows Start Menu apps + lets users
pick a Link or an Installed App and execute actions on trigger.
"""

from __future__ import annotations

import contextlib
import ipaddress
import json
import os
import sqlite3
import subprocess
import sys
import time
import uuid
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator
from urllib.parse import urlparse

DESKTOP_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TRIGGERS_DB = DESKTOP_ROOT / "data" / "triggers.db"
DEFAULT_TRIGGERS_DIR = DESKTOP_ROOT / "data" / "triggers"


@dataclass
class LocalTrigger:
    trigger_id: str
    user_id: str
    kind: str  # "LINK" or "APP"
    title: str
    target_url: str = ""
    app_name: str = ""
    app_target: str = ""
    action_mode: str = "OPEN_NOW"  # "OPEN_NOW", "OPEN_WITH_ALARM", "VOICE_ANNOUNCE"
    trigger_phrase: str = ""
    created_at: int = 0


def is_safe_https_trigger_url(candidate: str) -> bool:
    """Validate that a Link Trigger uses HTTPS with a valid public hostname."""
    trimmed = candidate.strip()
    parsed = urlparse(trimmed)
    if parsed.scheme.lower() != "https":
        return False
    if parsed.username or parsed.password:
        return False
    host = (parsed.hostname or "").strip().lower()
    if not host or host == "localhost":
        return False
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        pass
    return "." in host


def discover_installed_windows_apps() -> list[dict[str, str]]:
    """Return sorted list of installed Start Menu apps & common Windows executables."""
    discovered: dict[str, str] = {}
    if sys.platform == "win32":
        roots = [
            Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
            Path(os.environ.get("PROGRAMDATA", "C:\\ProgramData")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        ]
        for root in roots:
            if not root.is_dir():
                continue
            try:
                for lnk in root.rglob("*.lnk"):
                    name = lnk.stem.strip()
                    lower_n = name.lower()
                    if not name or any(skip in lower_n for skip in ("uninstall", "readme", "help", "license")):
                        continue
                    discovered.setdefault(name, str(lnk))
            except Exception:
                continue

        for label, exe in (
            ("Notepad", "notepad.exe"),
            ("Calculator", "calc.exe"),
            ("File Explorer", "explorer.exe"),
            ("PowerShell", "powershell.exe"),
            ("Microsoft Edge", "msedge.exe"),
        ):
            discovered.setdefault(label, exe)
    else:
        for label, cmd in (("Browser", "xdg-open"), ("Terminal", "sh")):
            discovered.setdefault(label, cmd)

    return [
        {"appName": name, "appTarget": target}
        for name, target in sorted(discovered.items(), key=lambda kv: kv[0].lower())
    ]


class AppTriggersStore:
    """Manages device-local Link and App triggers."""

    def __init__(
        self,
        db_path: Path = DEFAULT_TRIGGERS_DB,
        files_dir: Path = DEFAULT_TRIGGERS_DIR,
    ) -> None:
        self.db_path = db_path
        self.files_dir = files_dir
        self._init_db()

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        self.files_dir.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS triggers (
                    trigger_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    target_url TEXT NOT NULL,
                    app_name TEXT NOT NULL,
                    app_target TEXT NOT NULL,
                    action_mode TEXT NOT NULL,
                    trigger_phrase TEXT NOT NULL,
                    created_at INTEGER NOT NULL
                )
                """
            )
            conn.commit()

    def _export_json(self, user_id: str) -> None:
        safe_uid = "".join(ch for ch in user_id if ch.isalnum() or ch in ("_", "-", ".")) or "default"
        items = [
            {
                "triggerId": t.trigger_id,
                "userId": t.user_id,
                "kind": t.kind,
                "title": t.title,
                "targetUrl": t.target_url,
                "appName": t.app_name,
                "appTarget": t.app_target,
                "actionMode": t.action_mode,
                "triggerPhrase": t.trigger_phrase,
                "createdAt": t.created_at,
            }
            for t in self.list_triggers(user_id)
        ]
        (self.files_dir / f"{safe_uid}.json").write_text(json.dumps(items, indent=2), encoding="utf-8")

    def add_link_trigger(
        self,
        user_id: str,
        title: str,
        url: str,
        action_mode: str = "OPEN_NOW",
        trigger_phrase: str = "",
    ) -> LocalTrigger:
        clean_url = url.strip()
        if not is_safe_https_trigger_url(clean_url):
            raise ValueError("Please enter a valid https:// link.")
        host = urlparse(clean_url).hostname or "Meeting Link"
        rec = LocalTrigger(
            trigger_id=f"trg_{int(time.time())}_{uuid.uuid4().hex[:6]}",
            user_id=user_id,
            kind="LINK",
            title=(title.strip() or host)[:80],
            target_url=clean_url,
            action_mode=action_mode,
            trigger_phrase=trigger_phrase.strip(),
            created_at=int(time.time()),
        )
        self._insert(rec)
        return rec

    def add_app_trigger(
        self,
        user_id: str,
        title: str,
        app_name: str,
        app_target: str,
        action_mode: str = "OPEN_NOW",
        trigger_phrase: str = "",
    ) -> LocalTrigger:
        clean_target = app_target.strip()
        if not clean_target:
            raise ValueError("Please select an installed application first.")
        rec = LocalTrigger(
            trigger_id=f"trg_{int(time.time())}_{uuid.uuid4().hex[:6]}",
            user_id=user_id,
            kind="APP",
            title=(title.strip() or app_name.strip())[:80],
            app_name=app_name.strip() or Path(clean_target).stem,
            app_target=clean_target,
            action_mode=action_mode,
            trigger_phrase=trigger_phrase.strip(),
            created_at=int(time.time()),
        )
        self._insert(rec)
        return rec

    def _insert(self, rec: LocalTrigger) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO triggers (
                    trigger_id, user_id, kind, title, target_url,
                    app_name, app_target, action_mode, trigger_phrase, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec.trigger_id,
                    rec.user_id,
                    rec.kind,
                    rec.title,
                    rec.target_url,
                    rec.app_name,
                    rec.app_target,
                    rec.action_mode,
                    rec.trigger_phrase,
                    rec.created_at,
                ),
            )
            conn.commit()
        self._export_json(rec.user_id)

    def list_triggers(self, user_id: str) -> list[LocalTrigger]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT trigger_id, user_id, kind, title, target_url,
                       app_name, app_target, action_mode, trigger_phrase, created_at
                FROM triggers
                WHERE user_id = ?
                ORDER BY created_at DESC
                """,
                (user_id,),
            ).fetchall()
        return [
            LocalTrigger(
                trigger_id=r[0],
                user_id=r[1],
                kind=r[2],
                title=r[3],
                target_url=r[4],
                app_name=r[5],
                app_target=r[6],
                action_mode=r[7],
                trigger_phrase=r[8],
                created_at=int(r[9]),
            )
            for r in rows
        ]

    def delete_trigger(self, user_id: str, trigger_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM triggers WHERE trigger_id = ? AND user_id = ?",
                (trigger_id, user_id),
            )
            conn.commit()
        self._export_json(user_id)

    def find_matching_trigger(self, user_id: str, query: str) -> LocalTrigger | None:
        lower = query.lower()
        for trig in self.list_triggers(user_id):
            if trig.trigger_phrase and trig.trigger_phrase.lower() in lower:
                return trig
            if len(trig.title) >= 3 and trig.title.lower() in lower:
                return trig
            if len(trig.app_name) >= 3 and trig.app_name.lower() in lower:
                return trig
        return None

    def execute_trigger(
        self,
        trig: LocalTrigger,
        speak_fn: Callable[[str], None] | None = None,
        alarm_fn: Callable[[str], None] | None = None,
    ) -> str:
        if trig.action_mode == "OPEN_WITH_ALARM" and alarm_fn is not None:
            alarm_fn(f"Reminder triggered: {trig.title}")
        if trig.action_mode == "VOICE_ANNOUNCE" and speak_fn is not None:
            speak_fn(f"Triggering {trig.title}")

        if trig.kind == "LINK":
            if not is_safe_https_trigger_url(trig.target_url):
                return "Blocked unsafe URL."
            webbrowser.open(trig.target_url)
            return f"Opened link: {trig.title}"

        if sys.platform == "win32":
            if hasattr(os, "startfile") and (trig.app_target.lower().endswith(".lnk") or Path(trig.app_target).is_file()):
                os.startfile(trig.app_target)  # type: ignore[attr-defined]
            else:
                subprocess.Popen([trig.app_target], shell=False)
        else:
            subprocess.Popen([trig.app_target], shell=False)
        return f"Launched app: {trig.app_name}"

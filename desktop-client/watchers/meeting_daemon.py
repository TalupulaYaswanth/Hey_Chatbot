"""Meeting daemon syncing DynamoDB calendar state to SQLite + APScheduler.

Schedules T - 1 minute jobs for today's meetings, verifies video-conferencing
URLs against trusted domains (meet.google.com, zoom.us, teams.microsoft.com),
speaks a voice alert, and opens the meeting link in the default browser.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import logging
import sqlite3
import subprocess
import sys
import time
import webbrowser
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Awaitable, Callable, Iterator
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import boto3
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.date import DateTrigger
from boto3.dynamodb.conditions import Key
from botocore.config import Config

from actions.safe_tools import DEFAULT_TOOL_CONTEXT, SafeToolContext

logger = logging.getLogger(__name__)

DESKTOP_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SQLITE_PATH = DESKTOP_ROOT / "data" / "meetings.db"

_BOTO_CONFIG = Config(
    retries={"total_max_attempts": 3, "mode": "standard"},
    connect_timeout=5,
    read_timeout=10,
)

_TRUSTED_MEETING_DOMAINS: tuple[str, ...] = (
    "meet.google.com",
    "zoom.us",
    "teams.microsoft.com",
)


def is_trusted_meeting_url(url: str | None) -> tuple[bool, str]:
    """Verify URL is HTTPS and matches trusted video-conferencing domains only."""
    if not url or not isinstance(url, str):
        return False, "Missing meeting URL"

    candidate = url.strip()
    if any(ch in candidate for ch in ("\r", "\n", "\x00")):
        return False, "Control characters in URL"

    parsed = urlparse(candidate)
    if parsed.scheme.lower() != "https":
        return False, f"Disallowed scheme: {parsed.scheme}"
    if parsed.username or parsed.password:
        return False, "Embedded credentials forbidden"
    if not parsed.hostname:
        return False, "Missing hostname"
    if parsed.port not in (None, 443):
        return False, f"Disallowed port: {parsed.port}"

    host = parsed.hostname.lower().rstrip(".")
    try:
        ipaddress.ip_address(host)
        return False, "Raw IP meeting URLs are blocked"
    except ValueError:
        pass

    for domain in _TRUSTED_MEETING_DOMAINS:
        if domain == "meet.google.com":
            if host == "meet.google.com":
                return True, "Trusted meet.google.com"
        elif host == domain or host.endswith(f".{domain}"):
            return True, f"Trusted {domain}"

    return False, f"Untrusted meeting domain: {host}"


def _default_windows_voice_alert(text: str) -> None:
    """Speak a short alert on Windows via System.Speech without blocking main thread."""
    if sys.platform != "win32":
        logger.info("Voice alert: %s", text)
        return

    safe_text = text.replace("'", " ")
    ps_cmd = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.Speak('{safe_text}')"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            check=False,
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception as exc:
        logger.warning("Failed Windows voice alert (%s)", exc)


@dataclass
class MeetingDaemon:
    """Synchronizes DynamoDB calendar events into SQLite and launches T-1m alerts."""

    db_path: Path = DEFAULT_SQLITE_PATH
    table_name: str = "HeyChatbotState"
    region_name: str = "ap-south-1"
    timezone_name: str = "Asia/Kolkata"
    tool_ctx: SafeToolContext = field(default_factory=lambda: DEFAULT_TOOL_CONTEXT)
    url_opener: Callable[[str], bool] = field(default=lambda u: webbrowser.open(u, new=2))
    voice_alert_fn: Callable[[str], None] | Callable[[str], Awaitable[None]] = field(
        default=_default_windows_voice_alert
    )
    _scheduler: AsyncIOScheduler | None = field(default=None, init=False, repr=False)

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
        with self._connect_db() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS meetings (
                    event_id TEXT PRIMARY KEY,
                    date_iso TEXT NOT NULL,
                    title TEXT NOT NULL,
                    start_iso TEXT NOT NULL,
                    end_iso TEXT NOT NULL,
                    meeting_url TEXT,
                    launched INTEGER NOT NULL DEFAULT 0,
                    synced_at INTEGER NOT NULL
                )
                """
            )
            conn.commit()

    def start(self) -> None:
        self._init_db()
        if self._scheduler is None:
            self._scheduler = AsyncIOScheduler(timezone=ZoneInfo(self.timezone_name))
            self._scheduler.start()

    def stop(self) -> None:
        if self._scheduler is not None:
            self._scheduler.shutdown(wait=False)
            self._scheduler = None

    def upsert_meetings(self, date_iso: str, events: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Persist meeting records into local SQLite and return all unlaunched rows for today."""
        self._init_db()
        now_ts = int(time.time())
        with self._connect_db() as conn:
            for ev in events:
                event_id = str(ev.get("eventId") or "")
                start_iso = str(ev.get("startIso") or "")
                if not event_id or not start_iso:
                    continue
                conn.execute(
                    """
                    INSERT INTO meetings (event_id, date_iso, title, start_iso, end_iso, meeting_url, launched, synced_at)
                    VALUES (?, ?, ?, ?, ?, ?, 0, ?)
                    ON CONFLICT(event_id) DO UPDATE SET
                        date_iso = excluded.date_iso,
                        title = excluded.title,
                        start_iso = excluded.start_iso,
                        end_iso = excluded.end_iso,
                        meeting_url = excluded.meeting_url,
                        synced_at = excluded.synced_at
                    """,
                    (
                        event_id,
                        date_iso,
                        str(ev.get("title") or "Scheduled Meeting"),
                        start_iso,
                        str(ev.get("endIso") or start_iso),
                        ev.get("meetingUrl"),
                        now_ts,
                    ),
                )
            conn.commit()
            rows = conn.execute(
                """
                SELECT event_id, title, start_iso, end_iso, meeting_url, launched
                FROM meetings
                WHERE date_iso = ? AND launched = 0
                """,
                (date_iso,),
            ).fetchall()

        return [
            {
                "eventId": r[0],
                "title": r[1],
                "startIso": r[2],
                "endIso": r[3],
                "meetingUrl": r[4],
                "launched": r[5],
            }
            for r in rows
        ]

    def _mark_launched(self, event_id: str) -> None:
        with self._connect_db() as conn:
            conn.execute("UPDATE meetings SET launched = 1 WHERE event_id = ?", (event_id,))
            conn.commit()

    async def launch_meeting_job(self, event_id: str, title: str, meeting_url: str | None) -> bool:
        """Speak voice alert and open meeting link ONLY if URL passes domain check."""
        trusted, reason = is_trusted_meeting_url(meeting_url)
        if not trusted or not meeting_url:
            self.tool_ctx.write_audit(
                "meeting_auto_launch",
                {"eventId": event_id, "url": str(meeting_url or "")[:160]},
                "DENIED",
                reason,
            )
            logger.warning("Blocked untrusted meeting URL for event=%s: %s", event_id, reason)
            return False

        alert_text = f"Your meeting {title} starts in one minute. Launching meeting link now."
        alert_res = self.voice_alert_fn(alert_text)
        if asyncio.iscoroutine(alert_res):
            await alert_res

        opened = bool(await asyncio.to_thread(self.url_opener, meeting_url.strip()))
        if opened:
            self._mark_launched(event_id)
        self.tool_ctx.write_audit(
            "meeting_auto_launch",
            {"eventId": event_id, "title": title[:80], "url": meeting_url.strip()},
            "ALLOWED" if opened else "ERROR",
            reason,
        )
        return opened

    def schedule_meetings(self, meetings: list[dict[str, Any]]) -> int:
        """Schedule T - 1 minute APScheduler jobs for unlaunched meetings."""
        if self._scheduler is None:
            self.start()
        assert self._scheduler is not None

        tz = ZoneInfo(self.timezone_name)
        now_dt = datetime.now(tz)
        scheduled_count = 0

        for meeting in meetings:
            event_id = str(meeting.get("eventId") or "")
            start_raw = str(meeting.get("startIso") or "")
            meeting_url = meeting.get("meetingUrl")
            if not event_id or not start_raw or not meeting_url:
                continue

            try:
                start_dt = datetime.fromisoformat(start_raw.replace("Z", "+00:00"))
            except ValueError:
                continue
            if start_dt.tzinfo is None:
                start_dt = start_dt.replace(tzinfo=tz)

            trigger_dt = start_dt - timedelta(minutes=1)
            if start_dt < now_dt:
                # Meeting already started; do not auto-launch stale events.
                continue
            if trigger_dt <= now_dt:
                trigger_dt = now_dt + timedelta(seconds=1)

            self._scheduler.add_job(
                func=self.launch_meeting_job,
                trigger=DateTrigger(run_date=trigger_dt),
                args=[event_id, str(meeting.get("title") or "Meeting"), meeting_url],
                id=f"meeting:{event_id}",
                replace_existing=True,
            )
            scheduled_count += 1

        return scheduled_count

    async def sync_events(self, events: list[dict[str, Any]]) -> int:
        """Persist pushed events in SQLite and schedule T - 1m APScheduler jobs."""
        today_iso = datetime.now(ZoneInfo(self.timezone_name)).date().isoformat()
        pending = await asyncio.to_thread(self.upsert_meetings, today_iso, events)
        return self.schedule_meetings(pending)

    def fetch_today_from_dynamodb(self) -> list[dict[str, Any]]:
        """Query today's CALENDAR#<date> items directly from AWS DynamoDB."""
        today_iso = datetime.now(ZoneInfo(self.timezone_name)).date().isoformat()
        dynamodb = boto3.resource(
            "dynamodb",
            region_name=self.region_name,
            config=_BOTO_CONFIG,
        )
        table = dynamodb.Table(self.table_name)
        items: list[dict[str, Any]] = []
        query_kwargs: dict[str, Any] = {
            "KeyConditionExpression": Key("pk").eq(f"CALENDAR#{today_iso}"),
        }
        while True:
            page = table.query(**query_kwargs)
            items.extend(page.get("Items", []))
            last_key = page.get("LastEvaluatedKey")
            if not last_key:
                break
            query_kwargs["ExclusiveStartKey"] = last_key
        return items

    async def sync_from_dynamodb(self) -> int:
        """Pull today's meetings from DynamoDB, update SQLite, and schedule T-1m jobs."""
        items = await asyncio.to_thread(self.fetch_today_from_dynamodb)
        with self.tool_ctx._lock:
            self.tool_ctx.upcoming_meetings = items
        return await self.sync_events(items)

    async def run_periodic_sync(
        self,
        stop_event: asyncio.Event,
        interval_seconds: float = 300.0,
    ) -> None:
        """Periodically sync DynamoDB meetings into local SQLite while app runs."""
        self.start()
        try:
            while not stop_event.is_set():
                try:
                    await self.sync_from_dynamodb()
                except Exception as exc:
                    logger.warning("DynamoDB meeting sync skipped/failed: %s", exc)
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=interval_seconds)
                except asyncio.TimeoutError:
                    continue
        finally:
            self.stop()

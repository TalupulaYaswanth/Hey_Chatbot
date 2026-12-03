"""EventBridge 15-minute scheduled Lambda syncing today's Google Calendar events.

Fetches today's primary calendar events using minimal calendar.readonly scope,
validates and normalizes them with Pydantic, persists 24-hour TTL state in
DynamoDB, and pushes updates to active WebSocket desktop connections.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import boto3
import requests
from boto3.dynamodb.conditions import Key
from botocore.config import Config
from botocore.exceptions import ClientError
from google.auth.transport import requests as google_requests
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from pydantic import BaseModel, Field, field_validator

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

_BOTO_CONFIG = Config(
    retries={"total_max_attempts": 3, "mode": "standard"},
    connect_timeout=5,
    read_timeout=10,
)

_STATE_TABLE_NAME = os.environ["STATE_TABLE_NAME"]
_GOOGLE_OAUTH_SECRET_ARN = os.environ["GOOGLE_OAUTH_CLIENT_SECRET_ARN"]
_WS_MGMT_ENDPOINT = os.environ.get("WEBSOCKET_MANAGEMENT_ENDPOINT") or None
_CALENDAR_TIMEZONE = os.environ.get("CALENDAR_TIMEZONE", "Asia/Kolkata")
_TTL_SECONDS = int(os.environ.get("TTL_SECONDS", "86400"))

CALENDAR_SCOPES: tuple[str, ...] = (
    "https://www.googleapis.com/auth/calendar.readonly",
)

_ALLOWED_MEETING_HOSTS = (
    "meet.google.com",
    "zoom.us",
    "teams.microsoft.com",
)

_RE_MEETING_URL = re.compile(r"https://[^\s<>\"']+")
_RE_OTP = re.compile(
    r"(?i)\b(?:otp|one[- ]?time[- ]?pass(?:code|word)?|verification\s+code|pin)\b[\s:is#-]*\b\d{4,8}\b"
)
_RE_SECRET_ASSIGN = re.compile(
    r"(?i)\b(?:password|passwd|pwd|passcode|secret|token)\b[\s:=]+[\"']?[^\s\"']{4,}[\"']?"
)
_RE_LONG_DIGITS = re.compile(r"\b(?:\d[ -]?){9,19}\d\b")

_dynamodb = boto3.resource("dynamodb", config=_BOTO_CONFIG)
_table = _dynamodb.Table(_STATE_TABLE_NAME)
_secrets_client = boto3.client("secretsmanager", config=_BOTO_CONFIG)
_apigw_mgmt = boto3.client(
    "apigatewaymanagementapi",
    endpoint_url=_WS_MGMT_ENDPOINT,
    config=_BOTO_CONFIG,
)

_google_transport_request = google_requests.Request(session=requests.Session())
_SECRET_CACHE: dict[str, tuple[str, float]] = {}
_SECRET_CACHE_TTL_SECONDS = 300


class CalendarEventItem(BaseModel):
    event_id: str
    title: str = Field(max_length=200)
    start_iso: str
    end_iso: str
    status: str = "confirmed"
    meeting_url: str | None = None

    @field_validator("meeting_url")
    @classmethod
    def _validate_meeting_url(cls, value: str | None) -> str | None:
        if not value:
            return None
        candidate = value.strip().rstrip(".,;)")
        parsed = urlparse(candidate)
        if parsed.scheme.lower() != "https" or not parsed.hostname:
            return None
        host = parsed.hostname.lower()
        for allowed in _ALLOWED_MEETING_HOSTS:
            if host == allowed or host.endswith(f".{allowed}"):
                return candidate
        return None


def _redact_text(text: str) -> str:
    cleaned = _RE_OTP.sub("[REDACTED_OTP]", text)
    cleaned = _RE_SECRET_ASSIGN.sub("[REDACTED_SECRET]", cleaned)
    cleaned = _RE_LONG_DIGITS.sub("[REDACTED_ACCOUNT]", cleaned)
    return cleaned.strip()


def _get_google_oauth_config() -> dict[str, Any]:
    now = time.time()
    cached = _SECRET_CACHE.get(_GOOGLE_OAUTH_SECRET_ARN)
    if cached and now < cached[1]:
        raw = cached[0]
    else:
        resp = _secrets_client.get_secret_value(SecretId=_GOOGLE_OAUTH_SECRET_ARN)
        raw = resp.get("SecretString") or ""
        if not raw:
            raise ValueError("GOOGLE_OAUTH_CLIENT secret string is empty")
        _SECRET_CACHE[_GOOGLE_OAUTH_SECRET_ARN] = (raw, now + _SECRET_CACHE_TTL_SECONDS)

    parsed = json.loads(raw)
    if "installed" in parsed and isinstance(parsed["installed"], dict):
        return {**parsed["installed"], **{k: v for k, v in parsed.items() if k != "installed"}}
    if "web" in parsed and isinstance(parsed["web"], dict):
        return {**parsed["web"], **{k: v for k, v in parsed.items() if k != "web"}}
    return parsed


def _build_calendar_service(oauth_cfg: dict[str, Any]) -> Any:
    refresh_token = oauth_cfg.get("refresh_token")
    client_id = oauth_cfg.get("client_id")
    client_secret = oauth_cfg.get("client_secret")
    if not (refresh_token and client_id and client_secret):
        raise ValueError("GOOGLE_OAUTH_CLIENT must contain client_id, client_secret, and refresh_token")

    creds = Credentials(
        token=oauth_cfg.get("token"),
        refresh_token=refresh_token,
        token_uri=oauth_cfg.get("token_uri", "https://oauth2.googleapis.com/token"),
        client_id=client_id,
        client_secret=client_secret,
        scopes=list(CALENDAR_SCOPES),
    )
    if not creds.valid:
        creds.refresh(_google_transport_request)

    return build("calendar", "v3", credentials=creds, cache_discovery=False)


def _extract_verified_meeting_url(raw_event: dict[str, Any]) -> str | None:
    candidates: list[str] = []
    if raw_event.get("hangoutLink"):
        candidates.append(str(raw_event["hangoutLink"]))

    conf_data = raw_event.get("conferenceData") or {}
    for entry in conf_data.get("entryPoints") or []:
        if isinstance(entry, dict) and entry.get("uri"):
            candidates.append(str(entry["uri"]))

    for field_name in ("location", "description"):
        val = raw_event.get(field_name)
        if isinstance(val, str):
            candidates.extend(_RE_MEETING_URL.findall(val))

    for url in candidates:
        parsed = urlparse(url.strip().rstrip(".,;)"))
        if parsed.scheme.lower() == "https" and parsed.hostname:
            host = parsed.hostname.lower()
            if any(host == a or host.endswith(f".{a}") for a in _ALLOWED_MEETING_HOSTS):
                return url.strip().rstrip(".,;)")
    return None


def _today_window(tz_name: str) -> tuple[str, str, str]:
    tz = ZoneInfo(tz_name)
    now_local = datetime.now(tz)
    start_of_day = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    end_of_day = start_of_day + timedelta(days=1) - timedelta(seconds=1)
    return start_of_day.date().isoformat(), start_of_day.isoformat(), end_of_day.isoformat()


def _broadcast_calendar_update(today_iso: str, events: list[dict[str, Any]], synced_at: int) -> int:
    if not _WS_MGMT_ENDPOINT:
        return 0

    payload = json.dumps(
        {
            "action": "calendar_sync",
            "date": today_iso,
            "syncedAt": synced_at,
            "events": events,
        }
    ).encode("utf-8")

    delivered = 0
    query_kwargs: dict[str, Any] = {
        "KeyConditionExpression": Key("pk").eq("CONN#ACTIVE"),
    }
    while True:
        page = _table.query(**query_kwargs)
        for conn in page.get("Items", []):
            conn_id = conn.get("connectionId")
            if not conn_id:
                continue
            try:
                _apigw_mgmt.post_to_connection(ConnectionId=conn_id, Data=payload)
                delivered += 1
            except _apigw_mgmt.exceptions.GoneException:
                _table.delete_item(Key={"pk": "CONN#ACTIVE", "sk": f"CONN#{conn_id}"})
        last_key = page.get("LastEvaluatedKey")
        if not last_key:
            break
        query_kwargs["ExclusiveStartKey"] = last_key
    return delivered


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """Sync today's Google Calendar events on EventBridge 15-minute schedule."""
    try:
        oauth_cfg = _get_google_oauth_config()
        calendar_service = _build_calendar_service(oauth_cfg)

        today_iso, time_min, time_max = _today_window(_CALENDAR_TIMEZONE)
        resp = (
            calendar_service.events()
            .list(
                calendarId="primary",
                timeMin=time_min,
                timeMax=time_max,
                singleEvents=True,
                orderBy="startTime",
                maxResults=50,
            )
            .execute()
        )

        now = int(time.time())
        synced_events: list[dict[str, Any]] = []

        for raw_item in resp.get("items", []):
            if raw_item.get("status") == "cancelled":
                continue

            start_obj = raw_item.get("start") or {}
            end_obj = raw_item.get("end") or {}
            start_iso = str(start_obj.get("dateTime") or start_obj.get("date") or "")
            end_iso = str(end_obj.get("dateTime") or end_obj.get("date") or "")
            event_id = str(raw_item.get("id") or "")
            if not event_id or not start_iso:
                continue

            safe_title = _redact_text(str(raw_item.get("summary") or "(Untitled event)"))[:200]
            validated = CalendarEventItem(
                event_id=event_id,
                title=safe_title,
                start_iso=start_iso,
                end_iso=end_iso or start_iso,
                status=str(raw_item.get("status") or "confirmed"),
                meeting_url=_extract_verified_meeting_url(raw_item),
            )

            db_item: dict[str, Any] = {
                "pk": f"CALENDAR#{today_iso}",
                "sk": f"EVENT#{validated.event_id}",
                "eventId": validated.event_id,
                "title": validated.title,
                "startIso": validated.start_iso,
                "endIso": validated.end_iso,
                "status": validated.status,
                "syncedAt": now,
                "ttl": now + _TTL_SECONDS,
            }
            if validated.meeting_url:
                db_item["meetingUrl"] = validated.meeting_url

            _table.put_item(Item=db_item)
            synced_events.append(
                {
                    "eventId": validated.event_id,
                    "title": validated.title,
                    "startIso": validated.start_iso,
                    "endIso": validated.end_iso,
                    "meetingUrl": validated.meeting_url,
                }
            )

        notified = _broadcast_calendar_update(today_iso, synced_events, now)
        logger.info(
            "Synced %d calendar events for %s; notified_clients=%d",
            len(synced_events),
            today_iso,
            notified,
        )
        return {
            "statusCode": 200,
            "date": today_iso,
            "eventCount": len(synced_events),
            "notifiedClients": notified,
        }
    except (ClientError, HttpError, ValueError):
        logger.exception("Failed calendar sync")
        raise

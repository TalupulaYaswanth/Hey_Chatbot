"""Gemini Function Calling tools with strict security guardrails and audit logging.

Guardrails:
- open_url: HTTPS only, strict domain allowlist, rejects raw IP URLs and userinfo.
- create_gmail_draft: Draft-only (never sends), requires explicit Windows HITL click.
- toggle_screen_mentor / get_upcoming_meetings: Local state & read-only schedule.
- All tool calls are appended with UTC timestamps to logs/audit.log.
"""

from __future__ import annotations

import base64
import ctypes
import ipaddress
import json
import logging
import os
import re
import sys
import threading
import webbrowser
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from google.genai import types

logger = logging.getLogger(__name__)

_DESKTOP_ROOT = Path(__file__).resolve().parents[1]
_DEFAULT_AUDIT_LOG = _DESKTOP_ROOT / "logs" / "audit.log"

_EXACT_ALLOWED_HOSTS = frozenset(
    {
        "meet.google.com",
        "mail.google.com",
        "calendar.google.com",
    }
)
_SUFFIX_ALLOWED_HOSTS = (
    "codeforces.com",
    "leetcode.com",
    "zoom.us",
    "teams.microsoft.com",
)

_RE_EMAIL = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
_RE_OTP_OR_SECRET = re.compile(
    r"(?i)\b(?:otp|password|passwd|pwd|secret|token|pin)\b[\s:=#-]*\S+"
)

GMAIL_DRAFT_SCOPES: tuple[str, ...] = (
    "https://www.googleapis.com/auth/gmail.compose",
)


def _redact_audit_preview(text: str, max_len: int = 120) -> str:
    cleaned = _RE_OTP_OR_SECRET.sub("[REDACTED]", text).replace("\r", " ").replace("\n", " ")
    return cleaned[:max_len]


@dataclass
class SafeToolContext:
    """Shared runtime state and dependencies for desktop client tool execution."""

    audit_log_path: Path = field(default_factory=lambda: _DEFAULT_AUDIT_LOG)
    screen_mentor_active: bool = False
    upcoming_meetings: list[dict[str, Any]] = field(default_factory=list)
    confirm_callback: Callable[[str, str], bool] | None = None
    gmail_draft_creator: Callable[[str, str, str], str] | None = None
    url_opener: Callable[[str], bool] | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def write_audit(self, tool_name: str, args_summary: dict[str, Any], outcome: str, detail: str = "") -> None:
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "tool": tool_name,
            "args": args_summary,
            "outcome": outcome,
            "detail": detail,
        }
        with self._lock:
            self.audit_log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.audit_log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=True) + "\n")


def is_allowed_url(url: str) -> tuple[bool, str]:
    """Validate URL against strict HTTPS domain allowlist and reject raw IP URLs."""
    if not isinstance(url, str) or not url.strip():
        return False, "Empty URL"

    candidate = url.strip()
    if any(ch in candidate for ch in ("\r", "\n", "\x00")):
        return False, "Control characters not allowed in URL"

    parsed = urlparse(candidate)
    if parsed.scheme.lower() != "https":
        return False, f"Disallowed URL scheme: {parsed.scheme or 'none'}"
    if parsed.username or parsed.password:
        return False, "Embedded credentials in URL are forbidden"
    if not parsed.hostname:
        return False, "Missing hostname"
    if parsed.port not in (None, 443):
        return False, f"Non-standard port disallowed: {parsed.port}"

    host = parsed.hostname.lower().rstrip(".")
    # Block raw IPv4/IPv6 URLs (including bracketed IPv6)
    try:
        ipaddress.ip_address(host)
        return False, "Raw IP address URLs are blocked"
    except ValueError:
        pass

    if host in _EXACT_ALLOWED_HOSTS:
        return True, "Allowed exact host"

    for allowed_domain in _SUFFIX_ALLOWED_HOSTS:
        if host == allowed_domain or host.endswith(f".{allowed_domain}"):
            return True, f"Allowed domain {allowed_domain}"

    return False, f"Domain not in allowlist: {host}"


def validate_trusted_https_url(url: str) -> bool:
    """Return True when *url* passes strict HTTPS and host allowlist validation."""
    return is_allowed_url(url)[0]


def _windows_confirm_dialog(title: str, message: str) -> bool:
    """Display a native Windows MessageBoxW Yes/No confirmation prompt (fail closed elsewhere)."""
    if sys.platform != "win32":
        logger.warning("Refusing HITL confirmation on non-Windows platform without confirm_callback")
        return False

    # MB_YESNO (0x04) | MB_ICONQUESTION (0x20) | MB_DEFBUTTON2 (0x100) | MB_TOPMOST (0x40000)
    flags = 0x04 | 0x20 | 0x100 | 0x40000
    result = ctypes.windll.user32.MessageBoxW(0, message, title, flags)
    # IDYES == 6
    return result == 6


def _default_create_gmail_draft(to: str, subject: str, body: str) -> str:
    """Create a Gmail draft via google-api-python-client using gmail.compose scope only."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from security.vault import (
        KEY_GOOGLE_OAUTH_CLIENT_ID,
        KEY_GOOGLE_OAUTH_CLIENT_SECRET,
        SecretVault,
    )

    vault = SecretVault()
    refresh_token = vault.get_google_oauth_refresh_token()
    client_id = vault.get_secret(KEY_GOOGLE_OAUTH_CLIENT_ID)
    client_secret = vault.get_secret(KEY_GOOGLE_OAUTH_CLIENT_SECRET)

    if refresh_token and client_id and client_secret:
        creds = Credentials(
            token=None,
            refresh_token=refresh_token,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=client_id,
            client_secret=client_secret,
            scopes=list(GMAIL_DRAFT_SCOPES),
        )
    else:
        token_path = Path(
            os.environ.get("HEY_CHATBOT_GMAIL_TOKEN_PATH", _DESKTOP_ROOT / "secrets" / "gmail_token.json")
        )
        if not token_path.exists():
            raise FileNotFoundError(
                "Google OAuth credentials not found in Windows Credential Manager or token file."
            )
        creds = Credentials.from_authorized_user_file(str(token_path), scopes=list(GMAIL_DRAFT_SCOPES))

    if not creds.valid:
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            raise PermissionError("Google OAuth credentials are invalid or expired")

    service = build("gmail", "v1", credentials=creds, cache_discovery=False)
    msg = EmailMessage()
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    encoded_raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")

    # Draft creation ONLY; never calls messages().send().
    draft = (
        service.users()
        .drafts()
        .create(userId="me", body={"message": {"raw": encoded_raw}})
        .execute()
    )
    return str(draft.get("id", ""))


def open_url(url: str, ctx: SafeToolContext | None = None) -> dict[str, Any]:
    """Open an allowlisted HTTPS URL in the user's browser."""
    tool_ctx = ctx or DEFAULT_TOOL_CONTEXT
    allowed, reason = is_allowed_url(url)
    if not allowed:
        tool_ctx.write_audit("open_url", {"url": url[:200]}, "DENIED", reason)
        return {"ok": False, "error": reason}

    opener = tool_ctx.url_opener or (lambda target: webbrowser.open(target, new=2))
    opened = bool(opener(url.strip()))
    outcome = "ALLOWED" if opened else "ERROR"
    tool_ctx.write_audit("open_url", {"url": url.strip()}, outcome, reason)
    return {"ok": opened, "url": url.strip()}


def create_gmail_draft(
    to: str,
    subject: str,
    body: str,
    ctx: SafeToolContext | None = None,
) -> dict[str, Any]:
    """Create a Gmail draft ONLY after explicit Windows user confirmation click."""
    tool_ctx = ctx or DEFAULT_TOOL_CONTEXT
    clean_to = (to or "").strip()
    clean_subject = (subject or "").strip()
    clean_body = body or ""

    if any(ch in clean_to + clean_subject for ch in ("\r", "\n")):
        tool_ctx.write_audit(
            "create_gmail_draft",
            {"to": _redact_audit_preview(clean_to)},
            "DENIED",
            "Header newline injection blocked",
        )
        return {"ok": False, "error": "Invalid characters in recipient or subject"}

    if not _RE_EMAIL.match(clean_to):
        tool_ctx.write_audit(
            "create_gmail_draft",
            {"to": _redact_audit_preview(clean_to)},
            "DENIED",
            "Invalid email address",
        )
        return {"ok": False, "error": "Invalid recipient email address"}

    prompt_text = (
        "Hey Chatbot wants to create a Gmail DRAFT (it will NOT send the email).\n\n"
        f"To: {clean_to}\n"
        f"Subject: {clean_subject}\n\n"
        f"Body preview:\n{clean_body[:300]}\n\n"
        "Click Yes to create this draft, or No to cancel."
    )
    confirm_fn = tool_ctx.confirm_callback or _windows_confirm_dialog
    approved = bool(confirm_fn("Hey Chatbot - Confirm Gmail Draft", prompt_text))

    audit_args = {
        "to": clean_to,
        "subject": _redact_audit_preview(clean_subject, 80),
        "body_len": len(clean_body),
    }

    if not approved:
        tool_ctx.write_audit(
            "create_gmail_draft",
            audit_args,
            "CANCELLED",
            "User declined HITL confirmation",
        )
        return {"ok": False, "status": "cancelled_by_user"}

    creator = tool_ctx.gmail_draft_creator or _default_create_gmail_draft
    try:
        draft_id = creator(clean_to, clean_subject, clean_body)
        tool_ctx.write_audit(
            "create_gmail_draft",
            audit_args,
            "ALLOWED",
            f"Draft created draft_id={draft_id}",
        )
        return {"ok": True, "draft_id": draft_id, "status": "draft_created"}
    except Exception as exc:
        tool_ctx.write_audit("create_gmail_draft", audit_args, "ERROR", str(exc)[:200])
        return {"ok": False, "error": str(exc)}


def toggle_screen_mentor(active: bool, ctx: SafeToolContext | None = None) -> dict[str, Any]:
    """Enable or disable Screen Mentor assistance state."""
    tool_ctx = ctx or DEFAULT_TOOL_CONTEXT
    with tool_ctx._lock:
        tool_ctx.screen_mentor_active = bool(active)
        current = tool_ctx.screen_mentor_active

    tool_ctx.write_audit(
        "toggle_screen_mentor",
        {"active": current},
        "ALLOWED",
        f"screen_mentor_active={current}",
    )
    return {"ok": True, "screen_mentor_active": current}


def get_upcoming_meetings(ctx: SafeToolContext | None = None) -> dict[str, Any]:
    """Return today's synced upcoming meetings from local client state."""
    tool_ctx = ctx or DEFAULT_TOOL_CONTEXT
    now_utc = datetime.now(timezone.utc)
    upcoming: list[dict[str, Any]] = []

    with tool_ctx._lock:
        snapshot = list(tool_ctx.upcoming_meetings)

    for event in snapshot:
        end_raw = str(event.get("endIso") or event.get("startIso") or "")
        if end_raw:
            try:
                end_dt = datetime.fromisoformat(end_raw.replace("Z", "+00:00"))
                if end_dt.tzinfo is None:
                    end_dt = end_dt.replace(tzinfo=timezone.utc)
                if end_dt < now_utc:
                    continue
            except ValueError:
                pass
        upcoming.append(
            {
                "eventId": event.get("eventId"),
                "title": event.get("title"),
                "startIso": event.get("startIso"),
                "endIso": event.get("endIso"),
                "meetingUrl": event.get("meetingUrl"),
            }
        )

    tool_ctx.write_audit(
        "get_upcoming_meetings",
        {},
        "ALLOWED",
        f"returned_count={len(upcoming)}",
    )
    return {"ok": True, "meetings": upcoming}


DEFAULT_TOOL_CONTEXT = SafeToolContext()


def get_gemini_tools() -> list[types.Tool]:
    """Return Gemini Function Calling tool declarations for safe_tools."""
    return [
        types.Tool(
            function_declarations=[
                types.FunctionDeclaration(
                    name="open_url",
                    description=(
                        "Open an allowlisted HTTPS URL in the browser "
                        "(codeforces.com, leetcode.com, meet.google.com, zoom.us, "
                        "teams.microsoft.com, mail.google.com, calendar.google.com)."
                    ),
                    parameters=types.Schema(
                        type=types.Type.OBJECT,
                        properties={
                            "url": types.Schema(
                                type=types.Type.STRING,
                                description="The HTTPS URL to open.",
                            )
                        },
                        required=["url"],
                    ),
                ),
                types.FunctionDeclaration(
                    name="create_gmail_draft",
                    description=(
                        "Create a Gmail draft (never sends automatically; prompts the user on Windows for confirmation)."
                    ),
                    parameters=types.Schema(
                        type=types.Type.OBJECT,
                        properties={
                            "to": types.Schema(type=types.Type.STRING, description="Recipient email address."),
                            "subject": types.Schema(type=types.Type.STRING, description="Email subject line."),
                            "body": types.Schema(type=types.Type.STRING, description="Plain-text email draft body."),
                        },
                        required=["to", "subject", "body"],
                    ),
                ),
                types.FunctionDeclaration(
                    name="toggle_screen_mentor",
                    description="Enable or disable Screen Mentor live coding/screen guidance mode.",
                    parameters=types.Schema(
                        type=types.Type.OBJECT,
                        properties={
                            "active": types.Schema(
                                type=types.Type.BOOLEAN,
                                description="True to enable Screen Mentor, False to disable.",
                            )
                        },
                        required=["active"],
                    ),
                ),
                types.FunctionDeclaration(
                    name="get_upcoming_meetings",
                    description="Get the user's upcoming synced Google Calendar meetings for today.",
                    parameters=types.Schema(
                        type=types.Type.OBJECT,
                        properties={},
                    ),
                ),
            ]
        )
    ]


def dispatch_tool_call(
    name: str,
    args: dict[str, Any] | None,
    ctx: SafeToolContext | None = None,
) -> dict[str, Any]:
    """Execute a validated Gemini function call and return a JSON-serializable result."""
    tool_ctx = ctx or DEFAULT_TOOL_CONTEXT
    call_args = args or {}

    if name == "open_url":
        return open_url(url=str(call_args.get("url", "")), ctx=tool_ctx)
    if name == "create_gmail_draft":
        return create_gmail_draft(
            to=str(call_args.get("to", "")),
            subject=str(call_args.get("subject", "")),
            body=str(call_args.get("body", "")),
            ctx=tool_ctx,
        )
    if name == "toggle_screen_mentor":
        return toggle_screen_mentor(active=bool(call_args.get("active", False)), ctx=tool_ctx)
    if name == "get_upcoming_meetings":
        return get_upcoming_meetings(ctx=tool_ctx)

    tool_ctx.write_audit(name, {}, "DENIED", "Unknown tool requested")
    return {"ok": False, "error": f"Unknown tool: {name}"}

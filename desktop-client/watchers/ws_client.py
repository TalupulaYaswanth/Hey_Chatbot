"""Auto-reconnecting WebSocket client for Hey Chatbot AWS API Gateway.

Mints short-lived signed bearer tokens from Windows Credential Manager
(security/vault.py), maintains a persistent connection with ping heartbeats,
displays interactive winotify Windows Toasts on INTERNSHIP_URGENT alerts, and
forwards calendar_sync updates to the meeting daemon.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import random
import socket
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

import websockets

DESKTOP_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = DESKTOP_ROOT / "src"
for _p in (DESKTOP_ROOT, SRC_ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from actions.safe_tools import DEFAULT_TOOL_CONTEXT, SafeToolContext  # noqa: E402
from auth_token import create_signed_bearer_token  # noqa: E402
from security.vault import KEY_WEBSOCKET_URL, SecretVault  # noqa: E402

logger = logging.getLogger(__name__)

MAIL_INBOX_URL = "https://mail.google.com/mail/u/0/#inbox"
MAIL_DRAFT_URL = "https://mail.google.com/mail/?view=cm&fs=1"
HEARTBEAT_INTERVAL_SECONDS = 240.0


def show_internship_toast(
    alert: dict[str, Any],
    toast_factory: Callable[..., Any] | None = None,
) -> Any:
    """Show an interactive Windows Toast with 'Open Mail' and 'Draft Reply' buttons."""
    summary = str(alert.get("summary") or "Urgent internship update received.")[:220]
    meeting_url = alert.get("meetingUrl")
    message = f"{summary}\nMeeting: {meeting_url}" if meeting_url else summary

    if toast_factory is None:
        from winotify import Notification, audio  # type: ignore[import-untyped]

        toast = Notification(
            app_id="Hey Chatbot",
            title="INTERNSHIP URGENT",
            msg=message,
            duration="long",
        )
        toast.set_audio(audio.Default, loop=False)
    else:
        toast = toast_factory(
            app_id="Hey Chatbot",
            title="INTERNSHIP URGENT",
            msg=message,
            duration="long",
        )

    toast.add_actions(label="Open Mail", launch=MAIL_INBOX_URL)
    toast.add_actions(label="Draft Reply", launch=MAIL_DRAFT_URL)
    toast.show()
    return toast


def _connect_headers_kwarg(headers: dict[str, str]) -> dict[str, Any]:
    params = inspect.signature(websockets.connect).parameters
    if "additional_headers" in params:
        return {"additional_headers": headers}
    return {"extra_headers": headers}


@dataclass
class WsClient:
    """Auto-reconnecting WebSocket client to AWS API Gateway WebSocket API."""

    ws_url: str | None = None
    vault: SecretVault = field(default_factory=SecretVault)
    tool_ctx: SafeToolContext = field(default_factory=lambda: DEFAULT_TOOL_CONTEXT)
    subject: str = field(default_factory=lambda: socket.gethostname() or "windows-client")
    on_calendar_sync: Callable[[list[dict[str, Any]]], Awaitable[None]] | None = None
    toast_fn: Callable[[dict[str, Any]], Any] = show_internship_toast
    heartbeat_interval: float = HEARTBEAT_INTERVAL_SECONDS
    _connected: bool = field(default=False, init=False)
    _active_ws: Any = field(default=None, init=False, repr=False)
    _pending_token_future: asyncio.Future[str] | None = field(default=None, init=False, repr=False)

    @property
    def is_connected(self) -> bool:
        return self._connected

    def _resolve_url_and_secret(self) -> tuple[str, str]:
        url = self.ws_url or self.vault.get_secret(KEY_WEBSOCKET_URL)
        signing_key = self.vault.get_websocket_auth_token()
        if not url:
            raise ValueError("WebSocket URL not found in WsClient or Windows Credential Manager")
        if not signing_key:
            raise ValueError("WEBSOCKET_AUTH_TOKEN not found in Windows Credential Manager")
        return url, signing_key

    async def handle_message(self, raw_message: str) -> None:
        """Process a JSON payload pushed by AWS API Gateway."""
        try:
            payload = json.loads(raw_message)
        except json.JSONDecodeError:
            logger.warning("Ignoring non-JSON WebSocket message")
            return

        if not isinstance(payload, dict):
            return

        action = payload.get("action")
        if action == "gmail_triage":
            category = payload.get("category")
            if category == "INTERNSHIP_URGENT":
                logger.info("INTERNSHIP_URGENT alert received; raising Windows Toast.")
                await asyncio.to_thread(self.toast_fn, payload)
                self.tool_ctx.write_audit(
                    "ws_gmail_triage_alert",
                    {"category": category, "messageId": payload.get("messageId")},
                    "ALLOWED",
                    "Displayed INTERNSHIP_URGENT toast",
                )
        elif action == "calendar_sync":
            events = payload.get("events")
            if isinstance(events, list):
                with self.tool_ctx._lock:
                    self.tool_ctx.upcoming_meetings = events
                if self.on_calendar_sync is not None:
                    await self.on_calendar_sync(events)
        elif action == "gemini_token":
            token = payload.get("token")
            if isinstance(token, str) and token and self._pending_token_future and not self._pending_token_future.done():
                self._pending_token_future.set_result(token)
        elif action == "pong":
            logger.debug("Received WebSocket pong ts=%s", payload.get("ts"))

    async def request_gemini_ephemeral_token(self, timeout: float = 10.0) -> str:
        """Request a single-use Gemini Live ephemeral token from AWS (keeps master key server-side)."""
        if not self._connected or self._active_ws is None:
            raise RuntimeError("WebSocket is not connected; cannot request ephemeral Gemini token")

        loop = asyncio.get_running_loop()
        self._pending_token_future = loop.create_future()
        await self._active_ws.send(json.dumps({"action": "get_gemini_token"}))
        return await asyncio.wait_for(self._pending_token_future, timeout=timeout)

    async def _heartbeat_loop(self, ws: Any, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            await asyncio.sleep(self.heartbeat_interval)
            if stop_event.is_set():
                break
            await ws.send(json.dumps({"action": "ping"}))

    async def run(self, stop_event: asyncio.Event) -> None:
        """Maintain persistent connection with exponential backoff + jitter."""
        backoff = 1.0
        max_backoff = 60.0

        while not stop_event.is_set():
            try:
                url, signing_key = self._resolve_url_and_secret()
                bearer = create_signed_bearer_token(signing_key=signing_key, subject=self.subject)
                header_kwargs = _connect_headers_kwarg({"Authorization": f"Bearer {bearer}"})

                async with websockets.connect(url, **header_kwargs) as ws:
                    self._active_ws = ws
                    self._connected = True
                    backoff = 1.0
                    logger.info("Connected to Hey Chatbot WebSocket API.")

                    heartbeat_task = asyncio.create_task(self._heartbeat_loop(ws, stop_event))
                    try:
                        async for message in ws:
                            if stop_event.is_set():
                                break
                            if isinstance(message, bytes):
                                message = message.decode("utf-8", errors="replace")
                            await self.handle_message(message)
                    finally:
                        heartbeat_task.cancel()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning("WebSocket disconnected (%s); reconnecting in %.1fs", exc, backoff)
            finally:
                self._connected = False
                self._active_ws = None

            if stop_event.is_set():
                break
            jitter = random.uniform(0.0, 0.5)
            await asyncio.sleep(backoff + jitter)
            backoff = min(max_backoff, backoff * 2.0)

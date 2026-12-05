"""Hey Chatbot Windows Desktop Co-Pilot entrypoint (pystray + asyncio orchestrator).

System Tray Status States:
- Idle: offline wake-word listening only (zero audio/screen egress)
- Listening: wake word (> 0.5) or push-to-talk active with Gemini Live
- Screen Sharing: Screen Mentor streaming changed 1024x576 frames (auto-paused on sensitive titles)

Emergency Privacy Kill Switch:
- Global hotkey Ctrl+Shift+M or tray menu item instantly mutes microphone and halts screen capture.

PyInstaller build command for Windows Startup:
    pyinstaller --noconfirm --onefile --windowed --name HeyChatbot ^
      --hidden-import=keyring.backends.Windows ^
      --hidden-import=pystray._win32 ^
      main.py
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import threading
from enum import Enum
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw
import pystray

DESKTOP_ROOT = Path(__file__).resolve().parent
if str(DESKTOP_ROOT) not in sys.path:
    sys.path.insert(0, str(DESKTOP_ROOT))

from actions.safe_tools import (  # noqa: E402
    DEFAULT_TOOL_CONTEXT,
    SafeToolContext,
    toggle_screen_mentor,
)
from security.auth_client import (  # noqa: E402
    DEFAULT_RENDER_HTTP_URL,
    DEFAULT_RENDER_WS_URL,
    AuthClient,
)
from security.onboarding import prompt_user_setup_gui  # noqa: E402
from security.vault import (  # noqa: E402
    KEY_HTTP_API_URL,
    KEY_WEBSOCKET_URL,
    SecretVault,
)
from ui.branding import render_logo_image  # noqa: E402
from ui.desktop_studio import HeyChatbotDesktopStudio  # noqa: E402
from voice.gemini_live import build_live_client, run_live_session  # noqa: E402
from voice.wake_word import WakeWordGate  # noqa: E402
from watchers.meeting_daemon import MeetingDaemon  # noqa: E402
from watchers.ws_client import WsClient  # noqa: E402

logger = logging.getLogger(__name__)


class TrayStatus(str, Enum):
    IDLE = "Idle"
    LISTENING = "Listening"
    SCREEN_SHARING = "Screen Sharing"


_STATUS_COLORS: dict[TrayStatus, tuple[int, int, int]] = {
    TrayStatus.IDLE: (71, 85, 105),
    TrayStatus.LISTENING: (16, 185, 129),
    TrayStatus.SCREEN_SHARING: (245, 158, 11),
}


def build_status_icon(status: TrayStatus, muted: bool = False) -> Image.Image:
    """Generate a 64x64 tray icon image purely in memory."""
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    color = (220, 38, 38) if muted else _STATUS_COLORS[status]
    draw.ellipse((6, 6, 58, 58), fill=color, outline=(255, 255, 255), width=3)
    return img


class HeyChatbotApp:
    """Coordinates pystray system tray UI, background asyncio loop, and kill switch."""

    def __init__(
        self,
        vault: SecretVault | None = None,
        tool_ctx: SafeToolContext | None = None,
    ) -> None:
        self.vault = vault or SecretVault()
        if not self.vault.allow_non_windows_backend:
            if not self.vault.get_secret(KEY_HTTP_API_URL):
                self.vault.set_secret(KEY_HTTP_API_URL, DEFAULT_RENDER_HTTP_URL)
            if not self.vault.get_secret(KEY_WEBSOCKET_URL):
                self.vault.set_secret(KEY_WEBSOCKET_URL, DEFAULT_RENDER_WS_URL)
        self.auth_client = AuthClient(vault=self.vault)
        self.tool_ctx = tool_ctx or DEFAULT_TOOL_CONTEXT
        self.gate = WakeWordGate()
        self.meeting_daemon = MeetingDaemon(tool_ctx=self.tool_ctx)
        self.ws_client = WsClient(
            vault=self.vault,
            tool_ctx=self.tool_ctx,
            on_calendar_sync=self._handle_calendar_sync,
        )

        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_event: asyncio.Event | None = None
        self._bg_thread: threading.Thread | None = None
        self._tray_icon: pystray.Icon | None = None
        self._studio: HeyChatbotDesktopStudio | None = None
        self._hotkey_handle: Any = None
        self._current_status: TrayStatus = TrayStatus.IDLE
        self._logged_in_event = threading.Event()
        if self.auth_client.current_session_profile() is not None:
            self._logged_in_event.set()

    async def _handle_calendar_sync(self, events: list[dict[str, Any]]) -> None:
        await self.meeting_daemon.sync_events(events)

    def current_status(self) -> TrayStatus:
        if self.tool_ctx.screen_mentor_active and not self.gate.is_emergency_muted:
            return TrayStatus.SCREEN_SHARING
        if self.gate.is_egress_allowed:
            return TrayStatus.LISTENING
        return TrayStatus.IDLE

    def activate_privacy_kill_switch(self) -> None:
        """Emergency Privacy Kill Switch (Ctrl+Shift+M): mute mic and halt screen capture."""
        self.gate.emergency_mute()
        toggle_screen_mentor(False, ctx=self.tool_ctx)
        self.tool_ctx.write_audit(
            "emergency_privacy_kill_switch",
            {"hotkey": "Ctrl+Shift+M"},
            "ALLOWED",
            "Mic muted and screen capture halted",
        )
        self._refresh_tray_visuals()
        logger.warning("Emergency Privacy Kill Switch executed.")

    def resume_from_privacy_mute(self) -> None:
        """Clear emergency mute so offline wake-word listening can resume."""
        self.gate.clear_emergency_mute()
        self.tool_ctx.write_audit(
            "resume_from_privacy_mute",
            {},
            "ALLOWED",
            "Offline wake-word listening re-enabled",
        )
        self._refresh_tray_visuals()

    def _toggle_screen_mentor_menu(self, _icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        if self.gate.is_emergency_muted:
            self.gate.clear_emergency_mute()
        next_state = not self.tool_ctx.screen_mentor_active
        toggle_screen_mentor(next_state, ctx=self.tool_ctx)
        if next_state:
            self.gate.open_gate()
        self._refresh_tray_visuals()

    def _trigger_ptt_menu(self, _icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        if self.gate.is_emergency_muted:
            self.gate.clear_emergency_mute()
        self.gate.trigger_push_to_talk()
        self._refresh_tray_visuals()

    def _kill_switch_menu(self, _icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        self.activate_privacy_kill_switch()

    def _resume_menu(self, _icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        self.resume_from_privacy_mute()

    def _configure_login_menu(self, _icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        threading.Thread(
            target=prompt_user_setup_gui,
            args=(self.vault,),
            daemon=True,
        ).start()

    def _open_studio_menu(self, _icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        if self._studio is not None:
            self._studio.root.after(0, self._studio.bring_to_front)

    def _quit_menu(self, icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        self.shutdown()
        if self._studio is not None:
            self._studio.root.after(0, self._studio.root.destroy)
        icon.stop()

    def _refresh_tray_visuals(self) -> None:
        if self._tray_icon is None:
            return
        status = self.current_status()
        muted = self.gate.is_emergency_muted
        self._current_status = status
        label = f"Hey Chatbot - {status.value}" + (" (Muted)" if muted else "")
        self._tray_icon.title = label
        self._tray_icon.icon = build_status_icon(status, muted=muted)
        self._tray_icon.update_menu()

    async def _voice_session_loop(self, stop_event: asyncio.Event) -> None:
        self.gate.start()
        try:
            while not stop_event.is_set():
                if not self.gate.is_egress_allowed:
                    await asyncio.sleep(0.1)
                    continue

                try:
                    # Prefer short-lived ephemeral token minted by AWS so master GEMINI_API_KEY never leaves AWS.
                    if self.ws_client.is_connected:
                        session_token = await self.ws_client.request_gemini_ephemeral_token()
                    else:
                        session_token = self.vault.get_gemini_api_key() or os.environ.get("GEMINI_API_KEY")

                    if not session_token:
                        logger.warning("Waiting for AWS WebSocket connection to mint ephemeral Gemini token.")
                        await asyncio.sleep(1.0)
                        continue

                    client = build_live_client(api_key=session_token)
                    await run_live_session(
                        client=client,
                        gate=self.gate,
                        tool_ctx=self.tool_ctx,
                        stop_event=stop_event,
                    )
                except Exception:
                    logger.exception("Voice Live session error; closing gate and retrying on next wake.")
                    self.gate.close_gate()
                    await asyncio.sleep(1.0)
        finally:
            self.gate.stop()

    async def _status_monitor_loop(self, stop_event: asyncio.Event) -> None:
        last_key = (self.current_status(), self.gate.is_emergency_muted)
        while not stop_event.is_set():
            await asyncio.sleep(0.5)
            curr_key = (self.current_status(), self.gate.is_emergency_muted)
            if curr_key != last_key:
                last_key = curr_key
                self._refresh_tray_visuals()

    async def _run_async_services(self) -> None:
        assert self._loop is not None
        self._stop_event = asyncio.Event()
        # Enforce strict login gate: hold backend/mic services until user logs in.
        while not self._stop_event.is_set() and not self._logged_in_event.is_set():
            await asyncio.sleep(0.25)
        if self._stop_event.is_set():
            return
        tasks = [
            asyncio.create_task(self.ws_client.run(self._stop_event)),
            asyncio.create_task(self.meeting_daemon.run_periodic_sync(self._stop_event)),
            asyncio.create_task(self._voice_session_loop(self._stop_event)),
            asyncio.create_task(self._status_monitor_loop(self._stop_event)),
        ]
        await self._stop_event.wait()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def _start_background_loop(self) -> None:
        def _runner() -> None:
            self._loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self._loop)
            try:
                self._loop.run_until_complete(self._run_async_services())
            finally:
                self._loop.close()

        self._bg_thread = threading.Thread(target=_runner, name="hey-chatbot-asyncio", daemon=True)
        self._bg_thread.start()

    def _register_kill_switch_hotkey(self) -> None:
        try:
            import keyboard

            self._hotkey_handle = keyboard.add_hotkey(
                "ctrl+shift+m",
                self.activate_privacy_kill_switch,
            )
            logger.info("Registered Emergency Privacy Kill Switch hotkey: Ctrl+Shift+M")
        except Exception as exc:
            logger.warning("Global Ctrl+Shift+M hotkey unavailable (%s).", exc)

    def shutdown(self) -> None:
        if self._hotkey_handle is not None:
            try:
                import keyboard

                keyboard.remove_hotkey(self._hotkey_handle)
            except Exception:
                pass
            self._hotkey_handle = None

        self.gate.stop()
        toggle_screen_mentor(False, ctx=self.tool_ctx)
        if self._loop and self._stop_event:
            self._loop.call_soon_threadsafe(self._stop_event.set)
        if self._bg_thread and self._bg_thread.is_alive():
            self._bg_thread.join(timeout=3.0)

    def run(self) -> None:
        """Launch Studio UI (with Auth Gate + Side Header + Siri/Gravity pill), tray, and asyncio."""
        self._start_background_loop()
        self._register_kill_switch_hotkey()

        menu = pystray.Menu(
            pystray.MenuItem(
                lambda _item: (
                    f"Status: {self.current_status().value}"
                    + (" (Muted)" if self.gate.is_emergency_muted else "")
                ),
                None,
                enabled=False,
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Open Hey Chatbot Studio", self._open_studio_menu, default=True),
            pystray.MenuItem("Configure Email & Calendar Login", self._configure_login_menu),
            pystray.MenuItem("Push-to-Talk (Listen)", self._trigger_ptt_menu),
            pystray.MenuItem(
                "Screen Sharing Mentor",
                self._toggle_screen_mentor_menu,
                checked=lambda _item: self.tool_ctx.screen_mentor_active,
            ),
            pystray.MenuItem(
                "Emergency Privacy Kill Switch (Ctrl+Shift+M)",
                self._kill_switch_menu,
            ),
            pystray.MenuItem(
                "Resume Mic (Clear Mute)",
                self._resume_menu,
                visible=lambda _item: self.gate.is_emergency_muted,
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", self._quit_menu),
        )

        self._tray_icon = pystray.Icon(
            name="HeyChatbot",
            icon=render_logo_image(64),
            title="Hey Chatbot - Idle",
            menu=menu,
        )
        threading.Thread(target=self._tray_icon.run, name="hey-chatbot-tray", daemon=True).start()

        self._studio = HeyChatbotDesktopStudio(
            vault=self.vault,
            auth_client=self.auth_client,
            gate=self.gate,
            tool_ctx=self.tool_ctx,
            on_kill_switch=self.activate_privacy_kill_switch,
            on_authenticated=lambda _p: self._logged_in_event.set(),
            on_logged_out=lambda: self._logged_in_event.clear(),
        )
        try:
            self._studio.run()
        finally:
            if self._tray_icon is not None:
                self._tray_icon.stop()
            self.shutdown()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    app = HeyChatbotApp()
    app.run()


if __name__ == "__main__":
    main()

"""Unit tests for SecretVault, WsClient, MeetingDaemon, and HeyChatbotApp kill switch."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

DESKTOP_ROOT = Path(__file__).resolve().parents[1]
if str(DESKTOP_ROOT) not in sys.path:
    sys.path.insert(0, str(DESKTOP_ROOT))

from actions.safe_tools import SafeToolContext  # noqa: E402
from security.auth_client import AuthClient  # noqa: E402
from security.onboarding import ensure_user_credentials, has_required_user_credentials  # noqa: E402
from security.vault import (  # noqa: E402
    KEY_GOOGLE_OAUTH_CLIENT_ID,
    KEY_GOOGLE_OAUTH_CLIENT_SECRET,
    KEY_WEBSOCKET_URL,
    SecretVault,
)
from watchers.meeting_daemon import MeetingDaemon, is_trusted_meeting_url  # noqa: E402
from watchers.ws_client import WsClient, show_internship_toast  # noqa: E402


class _InMemoryKeyring:
    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def set_password(self, service: str, key: str, value: str) -> None:
        self.store[(service, key)] = value

    def get_password(self, service: str, key: str) -> str | None:
        return self.store.get((service, key))

    def delete_password(self, service: str, key: str) -> None:
        self.store.pop((service, key), None)


class TestVaultAndWsClient(unittest.TestCase):
    def test_secret_vault_stores_and_reads_via_keyring(self) -> None:
        mem_ring = _InMemoryKeyring()
        vault = SecretVault(allow_non_windows_backend=True)
        with patch("security.vault.keyring.set_password", mem_ring.set_password), patch(
            "security.vault.keyring.get_password", mem_ring.get_password
        ):
            vault.set_websocket_auth_token("ws-secret-123")
            vault.set_google_oauth_refresh_token("refresh-xyz")
            self.assertEqual(vault.get_websocket_auth_token(), "ws-secret-123")
            self.assertEqual(vault.get_google_oauth_refresh_token(), "refresh-xyz")

    def test_internship_urgent_toast_buttons(self) -> None:
        fake_toast = MagicMock()
        show_internship_toast(
            {
                "category": "INTERNSHIP_URGENT",
                "summary": "OA invite due in 24 hours",
                "meetingUrl": "https://meet.google.com/abc-defg-hij",
            },
            toast_factory=lambda **_kwargs: fake_toast,
        )
        labels = [c.kwargs["label"] for c in fake_toast.add_actions.call_args_list]
        self.assertEqual(labels, ["Open Mail", "Draft Reply"])
        fake_toast.show.assert_called_once()

    def test_ws_client_dispatches_internship_urgent_and_calendar_sync(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            ctx = SafeToolContext(audit_log_path=Path(tmpdir) / "audit.log")
            toast_mock = MagicMock()
            cal_mock = AsyncMock()
            client = WsClient(
                ws_url="wss://example.execute-api.ap-south-1.amazonaws.com/prod",
                vault=SecretVault(allow_non_windows_backend=True),
                tool_ctx=ctx,
                on_calendar_sync=cal_mock,
                toast_fn=toast_mock,
            )

            asyncio.run(
                client.handle_message(
                    json.dumps(
                        {
                            "action": "gmail_triage",
                            "messageId": "m-9",
                            "category": "INTERNSHIP_URGENT",
                            "summary": "Interview confirmation",
                        }
                    )
                )
            )
            toast_mock.assert_called_once()

            asyncio.run(
                client.handle_message(
                    json.dumps(
                        {
                            "action": "calendar_sync",
                            "events": [{"eventId": "ev-1", "title": "Standup"}],
                        }
                    )
                )
            )
            cal_mock.assert_awaited_once()
            self.assertEqual(len(ctx.upcoming_meetings), 1)


class TestMeetingDaemonAndKillSwitch(unittest.TestCase):
    def test_trusted_meeting_url_validation(self) -> None:
        self.assertTrue(is_trusted_meeting_url("https://meet.google.com/abc-defg-hij")[0])
        self.assertTrue(is_trusted_meeting_url("https://us04web.zoom.us/j/123456")[0])
        self.assertTrue(is_trusted_meeting_url("https://teams.microsoft.com/l/meetup-join/1")[0])
        self.assertFalse(is_trusted_meeting_url("https://evil.example.com/zoom.us")[0])
        self.assertFalse(is_trusted_meeting_url("https://10.0.0.1/meet")[0])
        self.assertFalse(is_trusted_meeting_url("http://meet.google.com/abc-defg-hij")[0])

    def test_sqlite_sync_t_minus_1_scheduling_and_launch_guardrail(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            ctx = SafeToolContext(audit_log_path=tmp_path / "audit.log")
            opened: list[str] = []
            spoken: list[str] = []

            async def _run() -> None:
                daemon = MeetingDaemon(
                    db_path=tmp_path / "meetings.db",
                    tool_ctx=ctx,
                    url_opener=lambda u: opened.append(u) or True,
                    voice_alert_fn=lambda msg: spoken.append(msg),
                )
                daemon.start()
                try:
                    start_dt = datetime.now(ZoneInfo("Asia/Kolkata")) + timedelta(minutes=10)
                    scheduled = await daemon.sync_events(
                        [
                            {
                                "eventId": "ev-101",
                                "title": "Backend Interview",
                                "startIso": start_dt.isoformat(),
                                "endIso": (start_dt + timedelta(minutes=30)).isoformat(),
                                "meetingUrl": "https://meet.google.com/aaa-bbbb-ccc",
                            }
                        ]
                    )
                    self.assertEqual(scheduled, 1)
                    job = daemon._scheduler.get_job("meeting:ev-101")
                    self.assertIsNotNone(job)

                    # Verify T-1m launch speaks alert and opens trusted URL
                    ok = await daemon.launch_meeting_job(
                        "ev-101",
                        "Backend Interview",
                        "https://meet.google.com/aaa-bbbb-ccc",
                    )
                    self.assertTrue(ok)
                    self.assertEqual(len(spoken), 1)
                    self.assertEqual(opened, ["https://meet.google.com/aaa-bbbb-ccc"])

                    # Verify untrusted URL is blocked
                    blocked = await daemon.launch_meeting_job(
                        "ev-bad",
                        "Phishing",
                        "https://evil-phish.example.com/meet",
                    )
                    self.assertFalse(blocked)
                finally:
                    daemon.stop()

                with sqlite3.connect(tmp_path / "meetings.db") as conn:
                    launched_val = conn.execute(
                        "SELECT launched FROM meetings WHERE event_id = 'ev-101'"
                    ).fetchone()[0]
                    self.assertEqual(launched_val, 1)

            asyncio.run(_run())

    def test_tray_status_and_emergency_privacy_kill_switch(self) -> None:
        from main import HeyChatbotApp, TrayStatus

        with tempfile.TemporaryDirectory() as tmpdir:
            ctx = SafeToolContext(audit_log_path=Path(tmpdir) / "audit.log")
            app = HeyChatbotApp(
                vault=SecretVault(allow_non_windows_backend=True),
                tool_ctx=ctx,
            )
            self.assertEqual(app.current_status(), TrayStatus.IDLE)

    def test_per_user_onboarding_prompts_when_email_calendar_missing(self) -> None:
        mem_ring = _InMemoryKeyring()
        vault = SecretVault(allow_non_windows_backend=True)
        prompt_calls: list[bool] = []

        def fake_prompt(v: SecretVault) -> bool:
            prompt_calls.append(True)
            v.set_secret(KEY_WEBSOCKET_URL, "wss://example.execute-api.ap-south-1.amazonaws.com/prod")
            v.set_websocket_auth_token("ws-tok")
            v.set_secret(KEY_GOOGLE_OAUTH_CLIENT_ID, "cid")
            v.set_secret(KEY_GOOGLE_OAUTH_CLIENT_SECRET, "csec")
            v.set_google_oauth_refresh_token("rtok")
            return True

        with patch("security.vault.keyring.set_password", mem_ring.set_password), patch(
            "security.vault.keyring.get_password", mem_ring.get_password
        ):
            self.assertFalse(has_required_user_credentials(vault))
            self.assertTrue(ensure_user_credentials(vault, prompt_fn=fake_prompt))
            self.assertEqual(len(prompt_calls), 1)
            # Second launch skips prompt because user credentials exist in Credential Manager
            self.assertTrue(ensure_user_credentials(vault, prompt_fn=fake_prompt))
            self.assertEqual(len(prompt_calls), 1)
            # Shared Gemini key is never stored in the user's vault
            self.assertIsNone(vault.get_gemini_api_key())

    def test_ws_client_receives_ephemeral_gemini_token(self) -> None:
        client = WsClient(
            ws_url="wss://example.execute-api.ap-south-1.amazonaws.com/prod",
            vault=SecretVault(allow_non_windows_backend=True),
        )
        client._connected = True
        client._active_ws = AsyncMock()

        async def _run() -> str:
            req_task = asyncio.create_task(client.request_gemini_ephemeral_token(timeout=2.0))
            await asyncio.sleep(0.01)
            await client.handle_message(
                json.dumps({"action": "gemini_token", "token": "auth_tokens/single-use-123"})
            )
            return await req_task

        token = asyncio.run(_run())
        self.assertEqual(token, "auth_tokens/single-use-123")

            app.gate.trigger_push_to_talk()
            self.assertEqual(app.current_status(), TrayStatus.LISTENING)

            ctx.screen_mentor_active = True
            self.assertEqual(app.current_status(), TrayStatus.SCREEN_SHARING)

            app.activate_privacy_kill_switch()
            self.assertTrue(app.gate.is_emergency_muted)
            self.assertFalse(app.gate.is_egress_allowed)
            self.assertFalse(ctx.screen_mentor_active)
            self.assertEqual(app.current_status(), TrayStatus.IDLE)

    def test_per_user_onboarding_prompts_when_email_calendar_missing(self) -> None:
        mem_ring = _InMemoryKeyring()
        vault = SecretVault(allow_non_windows_backend=True)
        prompt_calls: list[bool] = []

        def fake_prompt(v: SecretVault) -> bool:
            prompt_calls.append(True)
            v.set_secret(KEY_WEBSOCKET_URL, "wss://example.execute-api.ap-south-1.amazonaws.com/prod")
            v.set_websocket_auth_token("ws-tok")
            v.set_secret(KEY_GOOGLE_OAUTH_CLIENT_ID, "cid")
            v.set_secret(KEY_GOOGLE_OAUTH_CLIENT_SECRET, "csec")
            v.set_google_oauth_refresh_token("rtok")
            return True

        with patch("security.vault.keyring.set_password", mem_ring.set_password), patch(
            "security.vault.keyring.get_password", mem_ring.get_password
        ):
            self.assertFalse(has_required_user_credentials(vault))
            self.assertTrue(ensure_user_credentials(vault, prompt_fn=fake_prompt))
            self.assertEqual(len(prompt_calls), 1)
            # Second launch skips prompt because user credentials exist in Credential Manager
            self.assertTrue(ensure_user_credentials(vault, prompt_fn=fake_prompt))
            self.assertEqual(len(prompt_calls), 1)
            # Shared Gemini key is never stored in the user's vault
            self.assertIsNone(vault.get_gemini_api_key())

    def test_ws_client_receives_ephemeral_gemini_token(self) -> None:
        client = WsClient(
            ws_url="wss://example.execute-api.ap-south-1.amazonaws.com/prod",
            vault=SecretVault(allow_non_windows_backend=True),
        )
        client._connected = True
        client._active_ws = AsyncMock()

        async def _run() -> str:
            req_task = asyncio.create_task(client.request_gemini_ephemeral_token(timeout=2.0))
            await asyncio.sleep(0.01)
            await client.handle_message(
                json.dumps({"action": "gemini_token", "token": "auth_tokens/single-use-123"})
            )
            return await req_task

        token = asyncio.run(_run())
        self.assertEqual(token, "auth_tokens/single-use-123")

    def test_auth_client_signup_login_google_reset_profile_and_logout(self) -> None:
        mem_ring = _InMemoryKeyring()
        vault = SecretVault(allow_non_windows_backend=True)
        with tempfile.TemporaryDirectory() as tmpdir, patch(
            "security.vault.keyring.set_password", mem_ring.set_password
        ), patch("security.vault.keyring.get_password", mem_ring.get_password), patch(
            "security.vault.keyring.delete_password", mem_ring.delete_password
        ):
            client = AuthClient(vault=vault, db_path=Path(tmpdir) / "accounts.db")
            prof = client.signup("yaswanth1", "yaswanth@example.com", "PassWord99")
            self.assertEqual(prof.user_id, "yaswanth1")
            self.assertIsNotNone(client.current_session_profile())

            prof.display_name = "Yaswanth T"
            prof.alarm_lead_minutes = 5
            prof.accent_color_hex = "#A855F7"
            prof.mail_calendar_mode = "api_key"
            updated = client.update_profile(prof)
            self.assertEqual(updated.display_name, "Yaswanth T")
            self.assertEqual(updated.accent_color_hex, "#A855F7")
            self.assertEqual(updated.mail_calendar_mode, "api_key")

            from ui.branding import render_circular_avatar, render_logo_image

            self.assertEqual(render_logo_image(64, "#A855F7").size, (64, 64))
            self.assertEqual(render_circular_avatar(None, "Yaswanth", 48, "#A855F7").size, (48, 48))

            code = client.request_password_reset("yaswanth@example.com")
            self.assertIsNotNone(code)
            client.confirm_password_reset("yaswanth@example.com", code or "", "NewPassWord88")

            client.logout()
            self.assertIsNone(client.current_session_profile())

            logged_in = client.login("yaswanth1", "NewPassWord88")
            self.assertEqual(logged_in.display_name, "Yaswanth T")

            google_prof = client.continue_with_google("googleuser@gmail.com", "Google User")
            self.assertEqual(google_prof.auth_provider, "google")


if __name__ == "__main__":
    unittest.main()

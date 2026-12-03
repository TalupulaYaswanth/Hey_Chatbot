"""Unit tests for ScreenNavigator privacy auto-pause, resizing, and pixel diff."""

from __future__ import annotations

import asyncio
import io
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

DESKTOP_ROOT = Path(__file__).resolve().parents[1]
if str(DESKTOP_ROOT) not in sys.path:
    sys.path.insert(0, str(DESKTOP_ROOT))


class TestScreenNavigator(unittest.TestCase):
    def test_sensitive_window_keywords_trigger_auto_pause(self) -> None:
        from watchers.screen_navigator import is_sensitive_window

        sensitive_titles = [
            "Reset Password - Chrome",
            "Bitwarden Vault",
            "1Password",
            "HDFC NetBanking - Bank Portal",
            "UPI Payment Gateway",
            ".env - Visual Studio Code",
            "AWS Credentials Manager",
            "InPrivate - Microsoft Edge",
            "New Incognito Tab - Google Chrome",
            "WhatsApp Desktop",
        ]
        for title in sensitive_titles:
            flagged, keyword = is_sensitive_window(title)
            self.assertTrue(flagged, f"Expected privacy pause for title={title!r}")
            self.assertIsNotNone(keyword)

        safe_flagged, _ = is_sensitive_window("Codeforces - Problemset - Google Chrome")
        self.assertFalse(safe_flagged)

    def test_in_memory_1024x576_jpeg_and_pixel_diff_gating(self) -> None:
        import numpy as np
        from PIL import Image
        from actions.safe_tools import SafeToolContext
        from watchers.screen_navigator import ScreenNavigator

        ctx = SafeToolContext(screen_mentor_active=True)
        frame_a = np.full((720, 1280, 3), 20, dtype=np.uint8).tobytes()
        frame_b = np.full((720, 1280, 3), 220, dtype=np.uint8).tobytes()
        frames = [frame_a, frame_a, frame_b]
        titles = [
            "Codeforces - Google Chrome",
            "Codeforces - Google Chrome",
            "Codeforces - Google Chrome",
        ]

        session = MagicMock()
        session.send_realtime_input = AsyncMock()
        nav = ScreenNavigator(
            tool_ctx=ctx,
            window_title_fn=lambda: titles.pop(0),
            capture_fn=lambda: (frames.pop(0), (1280, 720)),
        )

        # First frame sent
        self.assertTrue(asyncio.run(nav.process_single_tick(session)))
        # Identical second frame suppressed by pixel-diff detector
        self.assertFalse(asyncio.run(nav.process_single_tick(session)))
        # Changed third frame sent
        self.assertTrue(asyncio.run(nav.process_single_tick(session)))

        self.assertEqual(session.send_realtime_input.await_count, 2)
        sent_blob = session.send_realtime_input.await_args_list[0].kwargs["video"]
        self.assertEqual(sent_blob.mime_type, "image/jpeg")
        decoded = Image.open(io.BytesIO(sent_blob.data))
        self.assertEqual(decoded.size, (1024, 576))

    def test_privacy_pause_skips_capture_and_notifies_once(self) -> None:
        from actions.safe_tools import SafeToolContext
        from watchers.screen_navigator import PRIVACY_PAUSE_AUDIO_MESSAGE, ScreenNavigator

        ctx = SafeToolContext(screen_mentor_active=True)
        capture_mock = MagicMock()
        notifications: list[str] = []

        async def record_notify(msg: str) -> None:
            notifications.append(msg)

        titles = ["Bitwarden - Chrome", "Bitwarden - Chrome"]
        nav = ScreenNavigator(
            tool_ctx=ctx,
            window_title_fn=lambda: titles.pop(0),
            capture_fn=capture_mock,
            notify_audio_fn=record_notify,
        )
        session = MagicMock()
        session.send_realtime_input = AsyncMock()

        self.assertFalse(asyncio.run(nav.process_single_tick(session)))
        self.assertFalse(asyncio.run(nav.process_single_tick(session)))

        capture_mock.assert_not_called()
        self.assertTrue(nav.is_privacy_paused)
        self.assertEqual(notifications, [PRIVACY_PAUSE_AUDIO_MESSAGE])


if __name__ == "__main__":
    unittest.main()

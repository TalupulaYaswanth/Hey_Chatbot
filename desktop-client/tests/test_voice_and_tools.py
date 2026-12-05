"""Unit tests for desktop-client safe_tools and offline wake_word gate."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

DESKTOP_ROOT = Path(__file__).resolve().parents[1]
if str(DESKTOP_ROOT) not in sys.path:
    sys.path.insert(0, str(DESKTOP_ROOT))

from actions.safe_tools import (  # noqa: E402
    SafeToolContext,
    create_gmail_draft,
    get_upcoming_meetings,
    open_url,
    toggle_screen_mentor,
)


class TestSafeTools(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.audit_log = Path(self._tmpdir.name) / "logs" / "audit.log"

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_open_url_allowlist_and_ip_blocking(self) -> None:
        opened_urls: list[str] = []
        ctx = SafeToolContext(
            audit_log_path=self.audit_log,
            url_opener=lambda u: opened_urls.append(u) or True,
        )

        self.assertTrue(open_url("https://codeforces.com/contests", ctx=ctx)["ok"])
        self.assertTrue(open_url("https://meet.google.com/abc-defg-hij", ctx=ctx)["ok"])
        self.assertTrue(open_url("https://us02web.zoom.us/j/123456", ctx=ctx)["ok"])

        self.assertFalse(open_url("https://evil-phish.example.com", ctx=ctx)["ok"])
        self.assertFalse(open_url("https://sites.google.com/view/phish", ctx=ctx)["ok"])
        self.assertFalse(open_url("https://192.168.1.10/login", ctx=ctx)["ok"])
        self.assertFalse(open_url("https://[::1]/", ctx=ctx)["ok"])
        self.assertFalse(open_url("http://leetcode.com/problems", ctx=ctx)["ok"])
        self.assertFalse(open_url("https://user:pass@leetcode.com", ctx=ctx)["ok"])

        self.assertEqual(len(opened_urls), 3)
        lines = self.audit_log.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 9)
        self.assertEqual(json.loads(lines[3])["outcome"], "DENIED")

    def test_create_gmail_draft_requires_hitl_confirmation(self) -> None:
        creator = MagicMock(return_value="draft-99")
        ctx_deny = SafeToolContext(
            audit_log_path=self.audit_log,
            confirm_callback=lambda _title, _msg: False,
            gmail_draft_creator=creator,
        )
        res_cancel = create_gmail_draft(
            to="mentor@example.com",
            subject="Weekly update",
            body="Progress attached.",
            ctx=ctx_deny,
        )
        self.assertFalse(res_cancel["ok"])
        self.assertEqual(res_cancel["status"], "cancelled_by_user")
        creator.assert_not_called()

        ctx_allow = SafeToolContext(
            audit_log_path=self.audit_log,
            confirm_callback=lambda _title, _msg: True,
            gmail_draft_creator=creator,
        )
        res_ok = create_gmail_draft(
            to="mentor@example.com",
            subject="Weekly update",
            body="Progress attached.",
            ctx=ctx_allow,
        )
        self.assertTrue(res_ok["ok"])
        self.assertEqual(res_ok["draft_id"], "draft-99")
        creator.assert_called_once()

    def test_toggle_screen_mentor_and_meetings_audit(self) -> None:
        ctx = SafeToolContext(
            audit_log_path=self.audit_log,
            upcoming_meetings=[
                {
                    "eventId": "ev-1",
                    "title": "System Design Sync",
                    "startIso": "2099-01-01T10:00:00+05:30",
                    "endIso": "2099-01-01T11:00:00+05:30",
                    "meetingUrl": "https://meet.google.com/xyz-abcd-efg",
                }
            ],
        )
        self.assertTrue(toggle_screen_mentor(True, ctx=ctx)["screen_mentor_active"])
        meetings = get_upcoming_meetings(ctx=ctx)
        self.assertEqual(len(meetings["meetings"]), 1)
        self.assertEqual(len(self.audit_log.read_text(encoding="utf-8").splitlines()), 2)


class TestWakeWordPrivacyGate(unittest.TestCase):
    def test_zero_audio_egress_until_score_gt_half_or_hotkey(self) -> None:
        import numpy as np
        from voice.wake_word import WakeWordGate

        gate = WakeWordGate()
        fake_model = MagicMock()
        gate._model = fake_model

        frame = np.zeros(1280, dtype=np.int16)

        # Score == 0.5 must NOT open the gate (must strictly exceed 0.5)
        fake_model.predict.return_value = {"hey_chatbot": 0.50}
        self.assertFalse(gate.process_audio_frame(frame))
        self.assertFalse(gate.is_egress_allowed)
        self.assertIsNone(gate.read_outbound_chunk(timeout=0.01))

        # Score > 0.5 opens gate and allows chunk egress
        fake_model.predict.return_value = {"hey_chatbot": 0.72}
        self.assertTrue(gate.process_audio_frame(frame))
        self.assertTrue(gate.is_egress_allowed)
        self.assertIsNotNone(gate.read_outbound_chunk(timeout=0.01))

        # Closing gate purges buffered audio and blocks egress again
        gate.close_gate()
        self.assertFalse(gate.is_egress_allowed)
        self.assertIsNone(gate.read_outbound_chunk(timeout=0.01))

        # Push-to-talk hotkey opens gate without wake word
        gate.trigger_push_to_talk()
        self.assertTrue(gate.process_audio_frame(frame))
        self.assertIsNotNone(gate.read_outbound_chunk(timeout=0.01))

    def test_single_turn_lifecycle_and_rms_vad(self) -> None:
        import numpy as np
        from voice.wake_word import TurnState, WakeWordGate, frame_rms_db

        quiet = np.zeros(1280, dtype=np.int16)
        loud = np.full(1280, 12000, dtype=np.int16)
        self.assertLess(frame_rms_db(quiet), -60.0)
        self.assertGreater(frame_rms_db(loud), -15.0)

        gate = WakeWordGate(single_turn_timeout_seconds=0.05)
        self.assertEqual(gate.turn_state, TurnState.KWS_STANDBY)
        gate.open_gate()
        self.assertEqual(gate.turn_state, TurnState.SINGLE_TURN_ACTIVE)
        gate.finish_single_turn()
        self.assertEqual(gate.turn_state, TurnState.KWS_STANDBY)
        self.assertFalse(gate.is_egress_allowed)
        self.assertEqual(len(gate._ring_buffer), 0)


if __name__ == "__main__":
    unittest.main()

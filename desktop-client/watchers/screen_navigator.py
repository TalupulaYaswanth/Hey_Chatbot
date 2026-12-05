"""Safe live screen-streaming watcher for Hey Chatbot's Gemini Live session.

Guarantees:
- Captures primary monitor at 2.5 FPS strictly in memory (mss + Pillow 1024x576
  JPEG quality=65); never writes screenshots to disk.
- Privacy Auto-Pause: inspects foreground Windows title via ctypes/pygetwindow
  before every capture; if sensitive keywords are detected, pauses capture and
  notifies the user via audio ('Screen sharing paused for privacy').
- Fast NumPy pixel-diff change detection sends frames via
  session.send_realtime_input() only when the screen visibly changes.
"""

from __future__ import annotations

import asyncio
import base64
import ctypes
import io
import logging
import sys
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

import mss
import numpy as np
from google.genai import types
from PIL import Image

from actions.safe_tools import DEFAULT_TOOL_CONTEXT, SafeToolContext

logger = logging.getLogger(__name__)

TARGET_FPS = 2.5
FRAME_INTERVAL_SECONDS = 1.0 / TARGET_FPS  # 0.4s
FRAME_WIDTH = 1024
FRAME_HEIGHT = 576
JPEG_QUALITY = 65
DIFF_FINGERPRINT_SIZE = (64, 36)
DEFAULT_PIXEL_DIFF_THRESHOLD = 2.0

SENSITIVE_WINDOW_KEYWORDS: tuple[str, ...] = (
    "password",
    "bitwarden",
    "1password",
    "bank",
    "upi",
    ".env",
    "credentials",
    "inprivate",
    "incognito",
    "whatsapp",
)

PRIVACY_PAUSE_AUDIO_MESSAGE = "Screen sharing paused for privacy"

SCREEN_MENTOR_SYSTEM_PROMPT = (
    "Codeforces & Platform Onboarding Mentor Instructions:\n"
    "1. When Screen Mentor is active and the user opens an unfamiliar competitive "
    "programming or meeting platform such as codeforces.com, visually inspect the "
    "streamed screen frames, explain the visible UI elements step-by-step (Contests, "
    "Problemset, Rating filter, Tags filter, Submissions), and ask adaptive voice "
    "questions about their rating comfort level (for example, 800 vs 1200+) and "
    "preferred problem tags (such as DP, Greedy, Graphs).\n"
    "2. Once the user confirms their preferred rating range and tags, open the "
    "filtered problemset URL (for example https://codeforces.com/problemset?tags=...) "
    "using the open_url() tool.\n"
    "3. Academic Integrity & Anti-Cheating Guardrail: When watching the user solve "
    "a problem, provide Socratic hints, time/space complexity analysis, and "
    "edge-case nudges only—never read out, dictate, or generate complete "
    "copy-paste solutions during active contests."
)


def get_active_window_title() -> str:
    """Return foreground window title using Windows ctypes with pygetwindow fallback."""
    if sys.platform == "win32":
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.GetForegroundWindow()
            if hwnd:
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buffer = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buffer, length + 1)
                    if buffer.value:
                        return buffer.value
        except Exception as exc:
            logger.debug("ctypes foreground window lookup failed: %s", exc)

    try:
        import pygetwindow as gw  # type: ignore[import-untyped]

        title = gw.getActiveWindowTitle()
        return str(title or "")
    except Exception:
        return ""


def is_sensitive_window(title: str) -> tuple[bool, str | None]:
    """Return (True, keyword) if active window title matches any privacy keyword."""
    lowered = (title or "").lower()
    if not lowered:
        return False, None
    for keyword in SENSITIVE_WINDOW_KEYWORDS:
        if keyword in lowered:
            return True, keyword
    return False, None


class ScreenChangeDetector:
    """Fast perceptual/NumPy mean-absolute-difference detector on 64x36 luma."""

    def __init__(self, threshold: float = DEFAULT_PIXEL_DIFF_THRESHOLD) -> None:
        self.threshold = threshold
        self._last_fingerprint: np.ndarray | None = None

    def reset(self) -> None:
        self._last_fingerprint = None

    def has_changed(self, image: Image.Image) -> bool:
        """Return True if frame differs visibly from the previous transmitted frame."""
        thumb = image.convert("L").resize(DIFF_FINGERPRINT_SIZE, Image.Resampling.BILINEAR)
        curr = np.asarray(thumb, dtype=np.int16)

        if self._last_fingerprint is None:
            self._last_fingerprint = curr
            return True

        mad = float(np.mean(np.abs(curr - self._last_fingerprint)))
        if mad >= self.threshold:
            self._last_fingerprint = curr
            return True
        return False


def encode_frame_in_memory(raw_rgb: bytes, size: tuple[int, int]) -> tuple[Image.Image, bytes]:
    """Resize raw RGB frame to 1024x576 and encode JPEG (quality=65) purely in RAM."""
    img = Image.frombytes("RGB", size, raw_rgb)
    resized = img.resize((FRAME_WIDTH, FRAME_HEIGHT), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    resized.save(buf, format="JPEG", quality=JPEG_QUALITY)
    return resized, buf.getvalue()


def capture_primary_monitor_rgb(sct: Any | None = None) -> tuple[bytes, tuple[int, int]]:
    """Capture primary monitor RGB bytes strictly in memory using mss."""
    if sct is not None:
        monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
        shot = sct.grab(monitor)
        return shot.rgb, shot.size

    with mss.mss() as local_sct:
        monitor = local_sct.monitors[1] if len(local_sct.monitors) > 1 else local_sct.monitors[0]
        shot = local_sct.grab(monitor)
        return shot.rgb, shot.size


def capture_screen_jpeg_b64() -> tuple[str | None, str | None]:
    """Capture one in-memory JPEG screen frame (respecting sensitive-window privacy)."""
    title = get_active_window_title()
    sensitive, _kw = is_sensitive_window(title)
    if sensitive:
        return None, PRIVACY_PAUSE_AUDIO_MESSAGE
    raw_rgb, size = capture_primary_monitor_rgb()
    _img, jpeg_bytes = encode_frame_in_memory(raw_rgb, size)
    return base64.b64encode(jpeg_bytes).decode("ascii"), None


@dataclass
class ScreenNavigator:
    """Streams changed 1024x576 screen frames at 2.5 FPS with privacy auto-pause."""

    tool_ctx: SafeToolContext = field(default_factory=lambda: DEFAULT_TOOL_CONTEXT)
    fps: float = TARGET_FPS
    diff_threshold: float = DEFAULT_PIXEL_DIFF_THRESHOLD
    window_title_fn: Callable[[], str] = get_active_window_title
    capture_fn: Callable[[], tuple[bytes, tuple[int, int]]] | None = None
    notify_audio_fn: Callable[[str], Awaitable[None]] | None = None
    _detector: ScreenChangeDetector = field(init=False, repr=False)
    _privacy_paused: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        self._detector = ScreenChangeDetector(threshold=self.diff_threshold)

    @property
    def is_privacy_paused(self) -> bool:
        return self._privacy_paused

    async def _notify_privacy_pause(self, session: Any) -> None:
        if self.notify_audio_fn is not None:
            await self.notify_audio_fn(PRIVACY_PAUSE_AUDIO_MESSAGE)
            return

        # Speak immediately via the active Live audio session.
        if session is not None:
            await session.send_realtime_input(
                text=(
                    "Immediately pause screen commentary and speak aloud to the user: "
                    f"'{PRIVACY_PAUSE_AUDIO_MESSAGE}'."
                )
            )

    async def process_single_tick(
        self,
        session: Any,
        sct: Any | None = None,
    ) -> bool:
        """Inspect foreground window, capture in memory if safe, and send if changed.

        Returns True if a JPEG frame was transmitted to Gemini Live.
        """
        if not self.tool_ctx.screen_mentor_active:
            return False

        title = self.window_title_fn()
        sensitive, matched_keyword = is_sensitive_window(title)
        if sensitive:
            if not self._privacy_paused:
                self._privacy_paused = True
                self._detector.reset()
                logger.warning(
                    "Privacy Auto-Pause triggered on foreground window keyword=%s",
                    matched_keyword,
                )
                await self._notify_privacy_pause(session)
            return False

        if self._privacy_paused:
            self._privacy_paused = False
            logger.info("Privacy Auto-Pause cleared; resuming screen mentor stream.")

        if self.capture_fn is not None:
            raw_rgb, size = await asyncio.to_thread(self.capture_fn)
        else:
            raw_rgb, size = await asyncio.to_thread(capture_primary_monitor_rgb, sct)

        img = Image.frombytes("RGB", size, raw_rgb)
        if not self._detector.has_changed(img):
            return False

        _, jpeg_bytes = await asyncio.to_thread(encode_frame_in_memory, raw_rgb, size)
        await session.send_realtime_input(
            video=types.Blob(data=jpeg_bytes, mime_type="image/jpeg")
        )
        return True

    async def run(self, session: Any, stop_event: asyncio.Event) -> None:
        """Stream frames at 2.5 FPS until stop_event is set."""
        interval = 1.0 / self.fps
        with mss.mss() as sct:
            while not stop_event.is_set():
                loop_start = asyncio.get_running_loop().time()
                try:
                    await self.process_single_tick(session, sct=sct)
                except Exception:
                    logger.exception("Error during screen navigator tick")

                elapsed = asyncio.get_running_loop().time() - loop_start
                sleep_for = max(0.0, interval - elapsed)
                await asyncio.sleep(sleep_for)

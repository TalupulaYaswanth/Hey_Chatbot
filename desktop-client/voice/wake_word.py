"""100% offline local wake-word and push-to-talk audio gate.

Uses openWakeWord + sounddevice (16 kHz mono int16 PCM, 80 ms frames).
Zero microphone audio leaves this module unless either:
  1. An openWakeWord model score strictly exceeds 0.5, OR
  2. The user triggers the push-to-talk hotkey.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from enum import Enum
import logging
import math
import queue
import threading
import time
from typing import Any, Callable

import numpy as np
import openwakeword
from openwakeword.model import Model
import sounddevice as sd

logger = logging.getLogger(__name__)

SAMPLE_RATE_HZ = 16000
CHANNELS = 1
FRAME_SAMPLES = 1280  # 80 ms at 16 kHz (optimal for openWakeWord)
WAKE_SCORE_THRESHOLD = 0.5
DEFAULT_SINGLE_TURN_TIMEOUT_SECONDS = 10.0


class TurnState(str, Enum):
    """Hey-Google-style Single-Turn Voice Lifecycle State."""

    KWS_STANDBY = "kws_standby"
    SINGLE_TURN_ACTIVE = "single_turn_active"
    RESPONDING = "responding"
    PRIVACY_MUTED = "privacy_muted"


def frame_rms_db(pcm_int16: np.ndarray) -> float:
    """Compute acoustic RMS level (dBFS) for lightweight local Energy VAD."""
    arr = np.asarray(pcm_int16, dtype=np.float64).reshape(-1)
    if arr.size == 0:
        return -96.0
    rms = float(np.sqrt(np.mean(arr * arr)))
    if rms <= 1e-6:
        return -96.0
    return 20.0 * math.log10(rms / 32768.0)


@dataclass
class WakeWordGate:
    """Offline microphone listener gating outbound PCM audio."""

    wakeword_models: list[str] | None = None
    score_threshold: float = WAKE_SCORE_THRESHOLD
    push_to_talk_hotkey: str = "ctrl+shift+space"
    single_turn_timeout_seconds: float = DEFAULT_SINGLE_TURN_TIMEOUT_SECONDS
    on_wake_triggered: Callable[[str, float], None] | None = None
    _model: Any | None = field(default=None, init=False, repr=False)
    _stream: Any | None = field(default=None, init=False, repr=False)
    _hotkey_handle: Any | None = field(default=None, init=False, repr=False)
    _turn_state: TurnState = field(default=TurnState.KWS_STANDBY, init=False, repr=False)
    _turn_opened_at: float = field(default=0.0, init=False, repr=False)
    _ring_buffer: deque[bytes] = field(default_factory=lambda: deque(maxlen=20), init=False, repr=False)
    _egress_allowed: threading.Event = field(default_factory=threading.Event, init=False, repr=False)
    _push_to_talk_active: threading.Event = field(default_factory=threading.Event, init=False, repr=False)
    _emergency_muted: threading.Event = field(default_factory=threading.Event, init=False, repr=False)
    _outbound_queue: queue.Queue[bytes] = field(
        default_factory=lambda: queue.Queue(maxsize=250),
        init=False,
        repr=False,
    )

    @property
    def turn_state(self) -> TurnState:
        if self._emergency_muted.is_set():
            return TurnState.PRIVACY_MUTED
        return self._turn_state

    @property
    def is_emergency_muted(self) -> bool:
        """Return True when the Emergency Privacy Kill Switch is active."""
        return self._emergency_muted.is_set()

    @property
    def is_egress_allowed(self) -> bool:
        """Return True only when unmuted AND wake word (> 0.5) or push-to-talk triggered."""
        if self._emergency_muted.is_set():
            return False
        return self._egress_allowed.is_set() or self._push_to_talk_active.is_set()

    def _ensure_model(self) -> Any:
        if self._model is None:
            if not self.wakeword_models:
                openwakeword.utils.download_models()
                self._model = Model(inference_framework="onnx")
            else:
                self._model = Model(
                    wakeword_models=self.wakeword_models,
                    inference_framework="onnx",
                )
        return self._model

    def trigger_push_to_talk(self) -> None:
        """Open outbound audio gate via user push-to-talk hotkey."""
        if self._emergency_muted.is_set():
            logger.warning("Push-to-talk ignored: Emergency Privacy Kill Switch is active.")
            return
        self._push_to_talk_active.set()
        self.open_gate()
        logger.info("Push-to-talk activated; outbound audio gate opened.")

    def emergency_mute(self) -> None:
        """Engage Emergency Privacy Kill Switch: mute mic and purge queued audio."""
        self._emergency_muted.set()
        self.close_gate()
        self._turn_state = TurnState.PRIVACY_MUTED
        logger.warning("Emergency Privacy Kill Switch engaged: microphone muted.")

    def clear_emergency_mute(self) -> None:
        """Disengage Emergency Privacy Kill Switch so local wake-word listening resumes."""
        self._emergency_muted.clear()
        self._turn_state = TurnState.KWS_STANDBY
        logger.info("Emergency Privacy Kill Switch cleared.")

    def release_push_to_talk(self) -> None:
        """Close push-to-talk gate and purge any queued audio."""
        self._push_to_talk_active.clear()
        self.close_gate()

    def open_gate(self) -> None:
        """Allow subsequent microphone frames into the outbound queue for one turn."""
        self._turn_opened_at = time.monotonic()
        self._turn_state = TurnState.SINGLE_TURN_ACTIVE
        self._egress_allowed.set()

    def mark_turn_activity(self) -> None:
        """Extend the active single-turn window while speech/tool response is ongoing."""
        self._turn_opened_at = time.monotonic()

    def is_single_turn_expired(self) -> bool:
        """Return True when the active window exceeded single-turn Endpointer timeout."""
        if not self.is_egress_allowed or self._push_to_talk_active.is_set():
            return False
        if self._turn_opened_at <= 0.0:
            return False
        return (time.monotonic() - self._turn_opened_at) > self.single_turn_timeout_seconds

    def finish_single_turn(self) -> None:
        """Close the active single-turn window and return cleanly to KWS_STANDBY."""
        self.close_gate()

    def close_gate(self) -> None:
        """Close outbound audio gate and flush any buffered/ring-buffer PCM frames."""
        self._egress_allowed.clear()
        self._push_to_talk_active.clear()
        self._turn_opened_at = 0.0
        self._turn_state = TurnState.PRIVACY_MUTED if self._emergency_muted.is_set() else TurnState.KWS_STANDBY
        self._ring_buffer.clear()
        while not self._outbound_queue.empty():
            try:
                self._outbound_queue.get_nowait()
            except queue.Empty:
                break

    def process_audio_frame(self, pcm_int16: np.ndarray) -> bool:
        """Process a single 16 kHz mono int16 PCM frame locally.

        Returns True iff outbound egress is allowed for this frame.
        When the gate is closed, the frame is evaluated strictly in-memory by
        openWakeWord and never placed onto the outbound queue.
        """
        frame = np.asarray(pcm_int16, dtype=np.int16).reshape(-1)

        if self._emergency_muted.is_set():
            return False

        if not self.is_egress_allowed:
            self._ring_buffer.append(frame.tobytes())
            model = self._ensure_model()
            predictions = model.predict(frame)
            for wake_name, score in predictions.items():
                if float(score) > self.score_threshold:
                    self.open_gate()
                    logger.info(
                        "Offline wake word detected (%s, score=%.3f > %.2f).",
                        wake_name,
                        float(score),
                        self.score_threshold,
                    )
                    if self.on_wake_triggered:
                        self.on_wake_triggered(str(wake_name), float(score))
                    break

        if self._emergency_muted.is_set():
            return False

        if not self.is_egress_allowed:
            # Hard privacy guarantee: discard pre-wake audio, zero egress.
            return False

        if self.is_single_turn_expired():
            self.finish_single_turn()
            return False

        pcm_bytes = frame.tobytes()
        try:
            self._outbound_queue.put_nowait(pcm_bytes)
        except queue.Full:
            # Drop oldest frame under backpressure to keep voice latency low.
            try:
                self._outbound_queue.get_nowait()
            except queue.Empty:
                pass
            try:
                self._outbound_queue.put_nowait(pcm_bytes)
            except queue.Full:
                pass
        return True

    def read_outbound_chunk(self, timeout: float = 0.1) -> bytes | None:
        """Pop the next gated PCM chunk if egress is open, else return None."""
        if self._emergency_muted.is_set():
            return False

        if not self.is_egress_allowed:
            return None
        try:
            return self._outbound_queue.get(timeout=timeout)
        except queue.Empty:
            return None

    def _audio_callback(
        self,
        indata: np.ndarray,
        frames: int,
        time_info: Any,
        status: sd.CallbackFlags,
    ) -> None:
        if status:
            logger.debug("sounddevice input status: %s", status)
        mono_pcm = indata[:, 0].astype(np.int16)
        self.process_audio_frame(mono_pcm)

    def _register_hotkey(self) -> None:
        try:
            import keyboard  # Optional global Windows hotkey listener

            self._hotkey_handle = keyboard.add_hotkey(
                self.push_to_talk_hotkey,
                self.trigger_push_to_talk,
            )
            logger.info("Registered push-to-talk hotkey: %s", self.push_to_talk_hotkey)
        except Exception as exc:
            logger.warning("Push-to-talk global hotkey unavailable (%s); programmatic trigger still active.", exc)

    def start(self) -> None:
        """Start 100% offline 16 kHz mono PCM listener."""
        self._ensure_model()
        self._register_hotkey()
        self._stream = sd.InputStream(
            samplerate=SAMPLE_RATE_HZ,
            channels=CHANNELS,
            dtype="int16",
            blocksize=FRAME_SAMPLES,
            callback=self._audio_callback,
        )
        self._stream.start()
        logger.info("Offline WakeWordGate listening at %d Hz mono PCM.", SAMPLE_RATE_HZ)

    def stop(self) -> None:
        """Stop microphone stream and close outbound gate."""
        self.close_gate()
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None
        if self._hotkey_handle is not None:
            try:
                import keyboard

                keyboard.remove_hotkey(self._hotkey_handle)
            except Exception:
                pass
            self._hotkey_handle = None

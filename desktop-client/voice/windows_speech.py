"""Built-in Windows System.Speech TTS + Voice Recognition helpers (zero API keys)."""

from __future__ import annotations

import logging
import subprocess
import sys

logger = logging.getLogger(__name__)


def speak_text_async(text: str) -> None:
    """Speak response aloud asynchronously using Windows SAPI System.Speech."""
    clean = " ".join(text.strip().split())[:420]
    if not clean or sys.platform != "win32":
        return
    escaped = clean.replace("'", "''")
    ps_script = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.Speak('{escaped}')"
    )
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_script],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )
    except Exception as exc:
        logger.debug("TTS unavailable: %s", exc)


def listen_once_speech(timeout_seconds: int = 7) -> str:
    """Listen for one spoken command (including 'Hey Chatbot') using Windows SpeechRecognition."""
    if sys.platform != "win32":
        return ""
    secs = max(3, min(15, int(timeout_seconds)))
    ps_script = (
        "Add-Type -AssemblyName System.Speech; "
        "$rec = New-Object System.Speech.Recognition.SpeechRecognitionEngine; "
        "$rec.SetInputToDefaultAudioDevice(); "
        "$gb = New-Object System.Speech.Recognition.GrammarBuilder; "
        "$gb.Append('Hey Chatbot'); "
        "$rec.LoadGrammar((New-Object System.Speech.Recognition.Grammar $gb)); "
        "$rec.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar)); "
        f"$res = $rec.Recognize([TimeSpan]::FromSeconds({secs})); "
        "if ($res -and $res.Text) { Write-Output $res.Text }"
    )
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=secs + 5,
            creationflags=creationflags,
        )
        return (proc.stdout or "").strip()
    except Exception as exc:
        logger.debug("Speech recognition unavailable: %s", exc)
        return ""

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


def listen_wake_phrase_offline(wake_phrase: str = "Hey Chatbot", timeout_seconds: int = 4) -> str:
    """Offline Edge-KWS gate using strict GrammarBuilder ONLY (no DictationGrammar).

    All non-wake room conversation is ignored completely locally and never transcribed.
    """
    if sys.platform != "win32":
        return ""
    clean = " ".join((wake_phrase or "Hey Chatbot").strip().split())[:48] or "Hey Chatbot"
    secs = max(2, min(10, int(timeout_seconds)))
    candidates = list(dict.fromkeys([clean, "Hey Chatbot", "Hey Chat bot"]))
    choices_ps = ",".join(f"'{c.replace(chr(39), chr(39)*2)}'" for c in candidates)
    ps_script = (
        "Add-Type -AssemblyName System.Speech; "
        "$rec = New-Object System.Speech.Recognition.SpeechRecognitionEngine; "
        "$rec.SetInputToDefaultAudioDevice(); "
        f"$choices = New-Object System.Speech.Recognition.Choices(@({choices_ps})); "
        "$gb = New-Object System.Speech.Recognition.GrammarBuilder; "
        "$gb.Append($choices); "
        "$rec.LoadGrammar((New-Object System.Speech.Recognition.Grammar $gb)); "
        f"$res = $rec.Recognize([TimeSpan]::FromSeconds({secs})); "
        "if ($res -and $res.Confidence -ge 0.45 -and $res.Text) { Write-Output $res.Text }"
    )
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=secs + 4,
            creationflags=creationflags,
        )
        return (proc.stdout or "").strip()
    except Exception as exc:
        logger.debug("Offline wake listener unavailable: %s", exc)
        return ""

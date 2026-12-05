"""First-launch Windows permission prompt for Email, Calendar, Microphone, and Alarms.

Prompts once when entering the downloaded Windows app, asking only for user email
and OS/Google permissions—never asking for backend URLs, auth tokens, OAuth
client secrets, or Gemini API keys.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Callable

from google_auth_oauthlib.flow import InstalledAppFlow

DESKTOP_ROOT = Path(__file__).resolve().parents[1]
if str(DESKTOP_ROOT) not in sys.path:
    sys.path.insert(0, str(DESKTOP_ROOT))

from security.vault import (  # noqa: E402
    KEY_GOOGLE_OAUTH_CLIENT_ID,
    KEY_GOOGLE_OAUTH_CLIENT_SECRET,
    KEY_USER_EMAIL,
    KEY_WEBSOCKET_URL,
    SecretVault,
)

KEY_LAUNCH_PERMISSIONS_PROMPTED = "LAUNCH_PERMISSIONS_PROMPTED"

USER_GOOGLE_SCOPES: list[str] = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/calendar.readonly",
]


def has_required_user_credentials(vault: SecretVault) -> bool:
    """Return True if this user has Email/Calendar OAuth + WebSocket auth in Vault."""
    return bool(
        vault.get_websocket_auth_token()
        and vault.get_secret(KEY_WEBSOCKET_URL)
        and vault.get_google_oauth_refresh_token()
        and vault.get_secret(KEY_GOOGLE_OAUTH_CLIENT_ID)
        and vault.get_secret(KEY_GOOGLE_OAUTH_CLIENT_SECRET)
    )


def run_google_oauth_browser_flow(
    client_id: str,
    client_secret: str,
    scopes: list[str] | None = None,
) -> str:
    """Launch Google's browser OAuth flow and return the user's refresh_token."""
    client_config = {
        "installed": {
            "client_id": client_id.strip(),
            "client_secret": client_secret.strip(),
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": ["http://localhost"],
        }
    }
    flow = InstalledAppFlow.from_client_config(
        client_config,
        scopes=scopes or USER_GOOGLE_SCOPES,
    )
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    if not creds.refresh_token:
        raise RuntimeError(
            "Google did not return a refresh_token. Revoke prior app consent and try again."
        )
    return str(creds.refresh_token)


def prompt_user_setup_gui(
    vault: SecretVault,
    oauth_flow_fn: Callable[[str, str], str] | None = None,  # noqa: ARG001
) -> bool:
    """Show a compact first-entry permissions prompt asking Email & consent (zero API keys)."""
    import tkinter as tk
    from tkinter import messagebox

    bg = "#0F172A"
    card_bg = "#1E293B"
    fg = "#F8FAFC"
    muted = "#94A3B8"
    accent = "#10B981"
    input_bg = "#0B1220"

    result = {"saved": False}
    root = tk.Tk()
    root.title("Hey Chatbot - App Permissions")
    root.geometry("480x310")
    root.configure(bg=bg)
    root.resizable(False, False)

    user_email_var = tk.StringVar(value=vault.get_secret(KEY_USER_EMAIL) or "")

    container = tk.Frame(root, bg=bg, padx=24, pady=22)
    container.pack(fill="both", expand=True)

    tk.Label(
        container,
        text="Allow Hey Chatbot Permissions",
        font=("Segoe UI", 15, "bold"),
        bg=bg,
        fg=fg,
        anchor="w",
    ).pack(fill="x")

    tk.Label(
        container,
        text="Allow Microphone (voice wake-word), Desktop Meeting Alarms, and Gmail & Calendar access for your email.",
        font=("Segoe UI", 9),
        bg=bg,
        fg=muted,
        wraplength=430,
        justify="left",
        anchor="w",
    ).pack(fill="x", pady=(6, 14))

    card = tk.Frame(container, bg=card_bg, padx=16, pady=14)
    card.pack(fill="x")
    tk.Label(
        card,
        text="Your Email ID (for Gmail & Calendar Permissions)",
        font=("Segoe UI", 9, "bold"),
        bg=card_bg,
        fg=fg,
        anchor="w",
    ).pack(fill="x", pady=(0, 6))
    tk.Entry(
        card,
        textvariable=user_email_var,
        font=("Segoe UI", 10),
        bg=input_bg,
        fg=fg,
        insertbackground=fg,
        relief="flat",
    ).pack(fill="x", ipady=6)

    actions = tk.Frame(container, bg=bg, pady=16)
    actions.pack(fill="x")

    def _skip() -> None:
        vault.set_secret(KEY_LAUNCH_PERMISSIONS_PROMPTED, "skipped")
        root.destroy()

    def _allow() -> None:
        clean_email = user_email_var.get().strip().lower()
        if "@" not in clean_email:
            messagebox.showwarning("Email Required", "Please enter your valid email ID.")
            return
        vault.set_secret(KEY_USER_EMAIL, clean_email)
        vault.set_secret(KEY_LAUNCH_PERMISSIONS_PROMPTED, "granted")
        result["saved"] = True
        root.destroy()

    tk.Button(
        actions,
        text="Not Now",
        command=_skip,
        bg=card_bg,
        fg=muted,
        relief="flat",
        padx=14,
        pady=8,
        font=("Segoe UI", 9),
    ).pack(side="left")

    tk.Button(
        actions,
        text="Allow Permissions",
        command=_allow,
        bg=accent,
        fg="#06281E",
        relief="flat",
        padx=16,
        pady=8,
        font=("Segoe UI", 9, "bold"),
    ).pack(side="right")

    root.mainloop()
    return result["saved"]


def ensure_user_credentials(
    vault: SecretVault,
    prompt_fn: Callable[[SecretVault], bool] = prompt_user_setup_gui,
) -> bool:
    """Check local Windows Credential Manager and prompt user if Email/Calendar setup is missing."""
    if has_required_user_credentials(vault):
        return True
    return prompt_fn(vault)

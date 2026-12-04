"""Polished Windows UI/UX onboarding dialog for per-user Email & Calendar setup.

Prompts every user in a clean desktop GUI for their own Google Email/Calendar
OAuth credentials and backend WebSocket connection, runs Google's browser OAuth
flow off the UI thread so the window stays responsive, and saves tokens inside
Windows Credential Manager (keyring). Never asks for the shared GEMINI_API_KEY.
"""

from __future__ import annotations

import json
import sys
import threading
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
    oauth_flow_fn: Callable[[str, str], str] = run_google_oauth_browser_flow,
) -> bool:
    """Display the interactive Hey Chatbot Windows setup UI for Email & Calendar."""
    import tkinter as tk
    from tkinter import filedialog, messagebox

    bg = "#0F172A"
    card_bg = "#1E293B"
    fg = "#F8FAFC"
    muted = "#94A3B8"
    accent = "#10B981"
    input_bg = "#0B1220"

    result = {"saved": False}
    root = tk.Tk()
    root.title("Hey Chatbot - Connect Your Email & Calendar")
    root.geometry("620x520")
    root.configure(bg=bg)
    root.resizable(False, False)

    ws_url_var = tk.StringVar(
        value=vault.get_secret(KEY_WEBSOCKET_URL) or "wss://hey-chatbot-backend.onrender.com/ws"
    )
    user_email_var = tk.StringVar(value=vault.get_secret(KEY_USER_EMAIL) or "")
    ws_token_var = tk.StringVar(value=vault.get_websocket_auth_token() or "")
    client_id_var = tk.StringVar(value=vault.get_secret(KEY_GOOGLE_OAUTH_CLIENT_ID) or "")
    client_secret_var = tk.StringVar(value=vault.get_secret(KEY_GOOGLE_OAUTH_CLIENT_SECRET) or "")
    show_secrets_var = tk.BooleanVar(value=False)

    email_ok = bool(vault.get_google_oauth_refresh_token())
    status_text = (
        "Email & Calendar: Connected in Windows Credential Manager"
        if email_ok
        else "Email & Calendar: Not connected yet"
    )
    status_var = tk.StringVar(value=status_text)

    container = tk.Frame(root, bg=bg, padx=24, pady=20)
    container.pack(fill="both", expand=True)

    tk.Label(
        container,
        text="Hey Chatbot Setup",
        font=("Segoe UI", 16, "bold"),
        bg=bg,
        fg=fg,
        anchor="w",
    ).pack(fill="x")

    tk.Label(
        container,
        text="Connect your personal Gmail & Google Calendar so your co-pilot can triage emails and track meetings.\n"
        "Shared Gemini AI is provided securely by the server; you never need a Gemini API key.",
        font=("Segoe UI", 9),
        bg=bg,
        fg=muted,
        justify="left",
        anchor="w",
    ).pack(fill="x", pady=(4, 14))

    badge = tk.Label(
        container,
        textvariable=status_var,
        font=("Segoe UI", 9, "bold"),
        bg=card_bg,
        fg=accent if email_ok else "#F59E0B",
        padx=12,
        pady=8,
        anchor="w",
    )
    badge.pack(fill="x", pady=(0, 14))

    card = tk.Frame(container, bg=card_bg, padx=16, pady=14)
    card.pack(fill="x")

    secret_entries: list[tk.Entry] = []

    def _add_field(row: int, label_text: str, var: tk.StringVar, is_secret: bool = False) -> None:
        tk.Label(
            card,
            text=label_text,
            font=("Segoe UI", 9, "bold"),
            bg=card_bg,
            fg=fg,
            anchor="w",
        ).grid(row=row * 2, column=0, columnspan=2, sticky="w", pady=(6, 2))
        entry = tk.Entry(
            card,
            textvariable=var,
            font=("Consolas", 9),
            bg=input_bg,
            fg=fg,
            insertbackground=fg,
            relief="flat",
            width=62,
            show="*" if is_secret else "",
        )
        entry.grid(row=row * 2 + 1, column=0, columnspan=2, sticky="ew", ipady=5)
        if is_secret:
            secret_entries.append(entry)

    _add_field(0, "Your Email ID (for Gmail & Calendar Permissions)", user_email_var, False)
    _add_field(1, "Backend URL (Render wss://hey-chatbot-backend.onrender.com/ws)", ws_url_var, False)
    _add_field(2, "Your Backend Client Auth Token", ws_token_var, True)
    _add_field(3, "Your Google OAuth Client ID (Desktop App)", client_id_var, False)
    _add_field(4, "Your Google OAuth Client Secret", client_secret_var, True)

    def _toggle_visibility() -> None:
        mask = "" if show_secrets_var.get() else "*"
        for ent in secret_entries:
            ent.configure(show=mask)

    tk.Checkbutton(
        card,
        text="Show secret fields",
        variable=show_secrets_var,
        command=_toggle_visibility,
        bg=card_bg,
        fg=muted,
        selectcolor=input_bg,
        activebackground=card_bg,
        activeforeground=fg,
        font=("Segoe UI", 9),
    ).grid(row=8, column=0, sticky="w", pady=(10, 0))

    actions = tk.Frame(container, bg=bg, pady=16)
    actions.pack(fill="x")

    def _browse_client_json() -> None:
        file_path = filedialog.askopenfilename(
            title="Select Google Desktop OAuth client_secret.json",
            filetypes=[("JSON files", "*.json")],
        )
        if not file_path:
            return
        try:
            data = json.loads(Path(file_path).read_text(encoding="utf-8"))
            section = data.get("installed") or data.get("web") or data
            client_id_var.set(str(section.get("client_id", "")))
            client_secret_var.set(str(section.get("client_secret", "")))
            status_var.set("Imported client_secret.json — click Sign In with Google to connect.")
            badge.configure(fg=accent)
        except Exception as exc:
            messagebox.showerror("Invalid File", f"Could not parse OAuth JSON: {exc}")

    import_btn = tk.Button(
        actions,
        text="Import client_secret.json",
        command=_browse_client_json,
        bg=card_bg,
        fg=fg,
        relief="flat",
        padx=12,
        pady=8,
        font=("Segoe UI", 9),
    )
    import_btn.pack(side="left")

    submit_btn = tk.Button(
        actions,
        text="Sign In with Google & Save",
        bg=accent,
        fg="#06281E",
        relief="flat",
        padx=14,
        pady=8,
        font=("Segoe UI", 9, "bold"),
    )
    submit_btn.pack(side="right")

    def _save_and_login() -> None:
        user_email = user_email_var.get().strip().lower()
        ws_url = ws_url_var.get().strip()
        ws_token = ws_token_var.get().strip()
        cid = client_id_var.get().strip()
        csec = client_secret_var.get().strip()

        if "@" not in user_email or not (ws_url and ws_token and cid and csec):
            messagebox.showwarning(
                "Missing Fields",
                "Please enter your valid Email ID, Backend URL, Client Auth Token, and Google OAuth credentials.",
            )
            return

        submit_btn.configure(state="disabled", text="Waiting for Google Sign-In...")
        import_btn.configure(state="disabled")
        status_var.set("Opening browser for Google Email & Calendar permission...")
        badge.configure(fg="#38BDF8")

        def _worker() -> None:
            try:
                refresh_token = oauth_flow_fn(cid, csec)
            except Exception as exc:
                def _on_err() -> None:
                    submit_btn.configure(state="normal", text="Sign In with Google & Save")
                    import_btn.configure(state="normal")
                    status_var.set(f"Sign-In failed: {exc}")
                    badge.configure(fg="#EF4444")
                    messagebox.showerror("Google Sign-In Failed", str(exc))

                root.after(0, _on_err)
                return

            def _on_ok() -> None:
                vault.set_secret(KEY_USER_EMAIL, user_email)
                vault.set_secret(KEY_WEBSOCKET_URL, ws_url)
                vault.set_websocket_auth_token(ws_token)
                vault.set_secret(KEY_GOOGLE_OAUTH_CLIENT_ID, cid)
                vault.set_secret(KEY_GOOGLE_OAUTH_CLIENT_SECRET, csec)
                vault.set_google_oauth_refresh_token(refresh_token)
                result["saved"] = True
                messagebox.showinfo(
                    "Connected",
                    "Your Email & Calendar credentials are saved in Windows Credential Manager.\n"
                    "Gemini AI stays protected on the backend server.",
                )
                root.destroy()

            root.after(0, _on_ok)

        threading.Thread(target=_worker, daemon=True).start()

    submit_btn.configure(command=_save_and_login)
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

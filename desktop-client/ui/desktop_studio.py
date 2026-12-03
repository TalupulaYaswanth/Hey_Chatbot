"""Polished Laptop UI/UX for Hey Chatbot (Gravity AI / Siri-style Co-Pilot).

Features:
- Auth Gate: Login (Email/User ID + Password), Create Account (User ID, Email ID,
  Password), Reset Password, and "Continue with Google" (passwordless Google flow).
- Left Side Header Navigation: Custom Hey Chatbot logo, active user/profile badge,
  Co-Pilot, Meetings, Email & Calendar, Profile Update, and Logout.
- Siri/Gravity Floating Overlay: Sleek frameless always-on-top orb pill with
  Push-to-Talk, Screen Mentor toggle, and Emergency Kill Switch (Ctrl+Shift+M).
"""

from __future__ import annotations

import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox
from typing import Any, Callable

from PIL import ImageTk

DESKTOP_ROOT = Path(__file__).resolve().parents[1]
if str(DESKTOP_ROOT) not in sys.path:
    sys.path.insert(0, str(DESKTOP_ROOT))

from actions.safe_tools import SafeToolContext, toggle_screen_mentor  # noqa: E402
from security.auth_client import AuthClient, UserProfile  # noqa: E402
from security.onboarding import prompt_user_setup_gui  # noqa: E402
from security.vault import KEY_HTTP_API_URL, KEY_WEBSOCKET_URL, SecretVault  # noqa: E402
from ui.branding import render_logo_image  # noqa: E402
from voice.wake_word import WakeWordGate  # noqa: E402

BG_DARK = "#0B1120"
SIDEBAR_BG = "#0F172A"
CARD_BG = "#1E293B"
INPUT_BG = "#090F1D"
FG_PRIMARY = "#F8FAFC"
FG_MUTED = "#94A3B8"
ACCENT = "#10B981"
ACCENT_BLUE = "#38BDF8"
DANGER = "#EF4444"


class SiriGravityOverlay:
    """Frameless floating Gravity/Siri-style AI pill for laptops."""

    def __init__(
        self,
        parent: tk.Misc,
        gate: WakeWordGate,
        tool_ctx: SafeToolContext,
        on_kill_switch: Callable[[], None],
        on_open_studio: Callable[[], None],
    ) -> None:
        self.parent = parent
        self.gate = gate
        self.tool_ctx = tool_ctx
        self.on_kill_switch = on_kill_switch
        self.on_open_studio = on_open_studio
        self.window: tk.Toplevel | None = None
        self._orb_photo: ImageTk.PhotoImage | None = None
        self._status_var = tk.StringVar(value="Ready - Say Hey Chatbot")

    def show(self) -> None:
        if self.window is not None and self.window.winfo_exists():
            self.window.deiconify()
            self.window.lift()
            return

        win = tk.Toplevel(self.parent)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-alpha", 0.94)
        except tk.TclError:
            pass
        win.configure(bg=SIDEBAR_BG, highlightbackground="#334155", highlightthickness=1)

        screen_w = win.winfo_screenwidth()
        screen_h = win.winfo_screenheight()
        width, height = 430, 62
        win.geometry(f"{width}x{height}+{(screen_w - width) // 2}+{screen_h - 120}")

        self._orb_photo = ImageTk.PhotoImage(render_logo_image(40))
        row = tk.Frame(win, bg=SIDEBAR_BG, padx=10, pady=8)
        row.pack(fill="both", expand=True)

        orb = tk.Label(row, image=self._orb_photo, bg=SIDEBAR_BG, cursor="hand2")
        orb.pack(side="left", padx=(0, 8))
        orb.bind("<Button-1>", lambda _e: self.on_open_studio())

        status_lbl = tk.Label(
            row,
            textvariable=self._status_var,
            font=("Segoe UI", 9, "bold"),
            bg=SIDEBAR_BG,
            fg=FG_PRIMARY,
            anchor="w",
        )
        status_lbl.pack(side="left", fill="x", expand=True)

        tk.Button(
            row,
            text="Talk",
            command=self._on_ptt,
            bg=ACCENT,
            fg="#052E1E",
            relief="flat",
            font=("Segoe UI", 8, "bold"),
            padx=8,
            pady=4,
        ).pack(side="left", padx=3)

        tk.Button(
            row,
            text="Screen",
            command=self._on_toggle_screen,
            bg=CARD_BG,
            fg=ACCENT_BLUE,
            relief="flat",
            font=("Segoe UI", 8, "bold"),
            padx=8,
            pady=4,
        ).pack(side="left", padx=3)

        tk.Button(
            row,
            text="Mute",
            command=self._on_mute,
            bg=DANGER,
            fg=FG_PRIMARY,
            relief="flat",
            font=("Segoe UI", 8, "bold"),
            padx=8,
            pady=4,
        ).pack(side="left", padx=(3, 0))

        drag_state = {"x": 0, "y": 0}

        def _start_drag(event: tk.Event) -> None:
            drag_state["x"] = event.x
            drag_state["y"] = event.y

        def _do_drag(event: tk.Event) -> None:
            nx = win.winfo_x() + (event.x - drag_state["x"])
            ny = win.winfo_y() + (event.y - drag_state["y"])
            win.geometry(f"+{nx}+{ny}")

        status_lbl.bind("<ButtonPress-1>", _start_drag)
        status_lbl.bind("<B1-Motion>", _do_drag)

        self.window = win
        self._schedule_refresh()

    def _on_ptt(self) -> None:
        if self.gate.is_emergency_muted:
            self.gate.clear_emergency_mute()
        self.gate.trigger_push_to_talk()
        self._update_status_text()

    def _on_toggle_screen(self) -> None:
        if self.gate.is_emergency_muted:
            self.gate.clear_emergency_mute()
        next_val = not self.tool_ctx.screen_mentor_active
        toggle_screen_mentor(next_val, ctx=self.tool_ctx)
        if next_val:
            self.gate.open_gate()
        self._update_status_text()

    def _on_mute(self) -> None:
        self.on_kill_switch()
        self._update_status_text()

    def _update_status_text(self) -> None:
        if self.gate.is_emergency_muted:
            self._status_var.set("Privacy Muted (Ctrl+Shift+M)")
        elif self.tool_ctx.screen_mentor_active:
            self._status_var.set("Screen Mentor Active")
        elif self.gate.is_egress_allowed:
            self._status_var.set("Listening (Gemini Live)")
        else:
            self._status_var.set("Idle - Say Hey Chatbot")

    def _schedule_refresh(self) -> None:
        if self.window is None or not self.window.winfo_exists():
            return
        self._update_status_text()
        self.window.after(500, self._schedule_refresh)

    def hide(self) -> None:
        if self.window is not None and self.window.winfo_exists():
            self.window.destroy()
            self.window = None


class HeyChatbotDesktopStudio:
    """Main desktop UI/UX window with Auth Gate, Side Header, Profile, and Siri/Gravity bar."""

    def __init__(
        self,
        vault: SecretVault,
        auth_client: AuthClient,
        gate: WakeWordGate,
        tool_ctx: SafeToolContext,
        on_kill_switch: Callable[[], None],
    ) -> None:
        self.vault = vault
        self.auth_client = auth_client
        self.gate = gate
        self.tool_ctx = tool_ctx
        self.on_kill_switch = on_kill_switch

        self.root = tk.Tk()
        self.root.title("Hey Chatbot - AI Co-Pilot Studio")
        self.root.geometry("920x600")
        self.root.configure(bg=BG_DARK)
        self.root.minsize(820, 540)

        self._logo_small: ImageTk.PhotoImage | None = None
        self._logo_large: ImageTk.PhotoImage | None = None
        self._active_profile: UserProfile | None = self.auth_client.current_session_profile()
        self._active_page = "copilot"
        self.floating_bar = SiriGravityOverlay(
            parent=self.root,
            gate=self.gate,
            tool_ctx=self.tool_ctx,
            on_kill_switch=self.on_kill_switch,
            on_open_studio=self.bring_to_front,
        )

    def bring_to_front(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def _clear_root(self) -> None:
        for child in self.root.winfo_children():
            if isinstance(child, tk.Toplevel):
                continue
            child.destroy()

    def _render(self) -> None:
        self._clear_root()
        if self._active_profile is None:
            self.floating_bar.hide()
            self._build_auth_view()
        else:
            self._build_workspace_view()
            self.floating_bar.show()

    def _build_auth_view(self) -> None:
        wrapper = tk.Frame(self.root, bg=BG_DARK, padx=32, pady=24)
        wrapper.pack(fill="both", expand=True)

        card = tk.Frame(wrapper, bg=SIDEBAR_BG, padx=28, pady=24, width=480)
        card.place(relx=0.5, rely=0.5, anchor="center")

        self._logo_large = ImageTk.PhotoImage(render_logo_image(72))
        tk.Label(card, image=self._logo_large, bg=SIDEBAR_BG).pack(pady=(0, 8))
        tk.Label(
            card,
            text="Hey Chatbot",
            font=("Segoe UI", 18, "bold"),
            bg=SIDEBAR_BG,
            fg=FG_PRIMARY,
        ).pack()
        tk.Label(
            card,
            text="Your Hybrid AI Co-Pilot for Laptops & Mobile",
            font=("Segoe UI", 9),
            bg=SIDEBAR_BG,
            fg=FG_MUTED,
        ).pack(pady=(2, 14))

        mode_var = tk.StringVar(value="login")
        mode_bar = tk.Frame(card, bg=SIDEBAR_BG)
        mode_bar.pack(fill="x", pady=(0, 12))

        form_frame = tk.Frame(card, bg=SIDEBAR_BG)
        form_frame.pack(fill="x")

        def _entry(parent: tk.Misc, label: str, var: tk.StringVar, secret: bool = False) -> None:
            tk.Label(parent, text=label, bg=SIDEBAR_BG, fg=FG_MUTED, font=("Segoe UI", 8, "bold"), anchor="w").pack(
                fill="x", pady=(6, 2)
            )
            tk.Entry(
                parent,
                textvariable=var,
                bg=INPUT_BG,
                fg=FG_PRIMARY,
                insertbackground=FG_PRIMARY,
                relief="flat",
                font=("Segoe UI", 10),
                width=38,
                show="*" if secret else "",
            ).pack(fill="x", ipady=6)

        def _render_form() -> None:
            for w in form_frame.winfo_children():
                w.destroy()
            mode = mode_var.get()
            if mode == "login":
                ident_v = tk.StringVar()
                pw_v = tk.StringVar()
                _entry(form_frame, "Email ID or User ID", ident_v)
                _entry(form_frame, "Password", pw_v, secret=True)
                tk.Button(
                    form_frame,
                    text="Sign In",
                    bg=ACCENT,
                    fg="#052E1E",
                    relief="flat",
                    font=("Segoe UI", 10, "bold"),
                    pady=8,
                    command=lambda: _do_login(ident_v.get(), pw_v.get()),
                ).pack(fill="x", pady=(14, 6))
            elif mode == "signup":
                uid_v = tk.StringVar()
                email_v = tk.StringVar()
                pw_v = tk.StringVar()
                _entry(form_frame, "User ID (3-32 chars)", uid_v)
                _entry(form_frame, "Email ID", email_v)
                _entry(form_frame, "Password (min 8 chars)", pw_v, secret=True)
                tk.Button(
                    form_frame,
                    text="Create Account",
                    bg=ACCENT,
                    fg="#052E1E",
                    relief="flat",
                    font=("Segoe UI", 10, "bold"),
                    pady=8,
                    command=lambda: _do_signup(uid_v.get(), email_v.get(), pw_v.get()),
                ).pack(fill="x", pady=(14, 6))
            else:
                email_v = tk.StringVar()
                code_v = tk.StringVar()
                new_pw_v = tk.StringVar()
                _entry(form_frame, "Registered Email ID", email_v)
                tk.Button(
                    form_frame,
                    text="Send Reset Code",
                    bg=CARD_BG,
                    fg=ACCENT_BLUE,
                    relief="flat",
                    font=("Segoe UI", 9),
                    pady=5,
                    command=lambda: _do_reset_req(email_v.get()),
                ).pack(fill="x", pady=(6, 4))
                _entry(form_frame, "6-Digit Reset Code", code_v)
                _entry(form_frame, "New Password (min 8 chars)", new_pw_v, secret=True)
                tk.Button(
                    form_frame,
                    text="Update Password",
                    bg=ACCENT,
                    fg="#052E1E",
                    relief="flat",
                    font=("Segoe UI", 10, "bold"),
                    pady=8,
                    command=lambda: _do_reset_confirm(email_v.get(), code_v.get(), new_pw_v.get()),
                ).pack(fill="x", pady=(10, 6))

        def _switch(m: str) -> None:
            mode_var.set(m)
            _render_form()

        for text, m in [("Sign In", "login"), ("Create Account", "signup"), ("Reset Password", "reset")]:
            tk.Button(
                mode_bar,
                text=text,
                command=lambda target=m: _switch(target),
                bg=CARD_BG,
                fg=FG_PRIMARY,
                relief="flat",
                font=("Segoe UI", 9, "bold"),
                padx=10,
                pady=6,
            ).pack(side="left", expand=True, fill="x", padx=2)

        def _do_login(ident: str, pw: str) -> None:
            try:
                self._active_profile = self.auth_client.login(ident, pw)
                self._render()
            except Exception as exc:
                messagebox.showerror("Sign In Failed", str(exc))

        def _do_signup(uid: str, email: str, pw: str) -> None:
            try:
                self._active_profile = self.auth_client.signup(uid, email, pw)
                self._render()
            except Exception as exc:
                messagebox.showerror("Signup Failed", str(exc))

        def _do_reset_req(email: str) -> None:
            try:
                code = self.auth_client.request_password_reset(email)
                msg = (
                    f"Offline reset code (15m): {code}"
                    if code
                    else "Reset code requested. Check your backend logs/email."
                )
                messagebox.showinfo("Reset Password", msg)
            except Exception as exc:
                messagebox.showerror("Reset Failed", str(exc))

        def _do_reset_confirm(email: str, code: str, new_pw: str) -> None:
            try:
                self.auth_client.confirm_password_reset(email, code, new_pw)
                messagebox.showinfo("Password Updated", "You can now sign in with your new password.")
                _switch("login")
            except Exception as exc:
                messagebox.showerror("Reset Failed", str(exc))

        def _do_google_continue() -> None:
            prompt_win = tk.Toplevel(self.root)
            prompt_win.title("Continue with Google")
            prompt_win.geometry("420x190")
            prompt_win.configure(bg=SIDEBAR_BG)
            email_v = tk.StringVar()
            name_v = tk.StringVar()
            tk.Label(
                prompt_win,
                text="Continue with your Google Email (no password required):",
                bg=SIDEBAR_BG,
                fg=FG_PRIMARY,
                font=("Segoe UI", 9, "bold"),
            ).pack(anchor="w", padx=16, pady=(14, 4))
            tk.Entry(prompt_win, textvariable=email_v, bg=INPUT_BG, fg=FG_PRIMARY, relief="flat").pack(
                fill="x", padx=16, ipady=5
            )
            tk.Label(prompt_win, text="Display Name (optional):", bg=SIDEBAR_BG, fg=FG_MUTED).pack(
                anchor="w", padx=16, pady=(8, 2)
            )
            tk.Entry(prompt_win, textvariable=name_v, bg=INPUT_BG, fg=FG_PRIMARY, relief="flat").pack(
                fill="x", padx=16, ipady=5
            )

            def _confirm_google() -> None:
                try:
                    self._active_profile = self.auth_client.continue_with_google(
                        email=email_v.get(),
                        display_name=name_v.get(),
                    )
                    prompt_win.destroy()
                    self._render()
                except Exception as exc:
                    messagebox.showerror("Google Sign-In", str(exc))

            tk.Button(
                prompt_win,
                text="Continue",
                command=_confirm_google,
                bg=ACCENT_BLUE,
                fg="#082F49",
                relief="flat",
                font=("Segoe UI", 9, "bold"),
                pady=6,
            ).pack(fill="x", padx=16, pady=12)

        _render_form()

        tk.Label(card, text="or", bg=SIDEBAR_BG, fg=FG_MUTED, font=("Segoe UI", 8)).pack(pady=4)
        tk.Button(
            card,
            text="G  Continue with Google",
            command=_do_google_continue,
            bg="#FFFFFF",
            fg="#0F172A",
            relief="flat",
            font=("Segoe UI", 10, "bold"),
            pady=8,
        ).pack(fill="x", pady=(2, 4))

    def _build_workspace_view(self) -> None:
        assert self._active_profile is not None
        profile = self._active_profile

        shell = tk.Frame(self.root, bg=BG_DARK)
        shell.pack(fill="both", expand=True)

        # Left Side Header / Navigation Rail
        sidebar = tk.Frame(shell, bg=SIDEBAR_BG, width=250, padx=16, pady=18)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)

        header_row = tk.Frame(sidebar, bg=SIDEBAR_BG)
        header_row.pack(fill="x", pady=(0, 16))
        self._logo_small = ImageTk.PhotoImage(render_logo_image(42))
        tk.Label(header_row, image=self._logo_small, bg=SIDEBAR_BG).pack(side="left", padx=(0, 10))
        title_col = tk.Frame(header_row, bg=SIDEBAR_BG)
        title_col.pack(side="left", fill="x")
        tk.Label(title_col, text="Hey Chatbot", font=("Segoe UI", 12, "bold"), bg=SIDEBAR_BG, fg=FG_PRIMARY).pack(
            anchor="w"
        )
        tk.Label(title_col, text=f"@{profile.user_id}", font=("Segoe UI", 8), bg=SIDEBAR_BG, fg=ACCENT).pack(
            anchor="w"
        )

        user_card = tk.Frame(sidebar, bg=CARD_BG, padx=10, pady=10)
        user_card.pack(fill="x", pady=(0, 16))
        tk.Label(user_card, text=profile.display_name, font=("Segoe UI", 10, "bold"), bg=CARD_BG, fg=FG_PRIMARY).pack(
            anchor="w"
        )
        tk.Label(user_card, text=profile.email, font=("Segoe UI", 8), bg=CARD_BG, fg=FG_MUTED).pack(anchor="w")
        tk.Label(user_card, text=f"Profile: {profile.active_profile}", font=("Segoe UI", 8), bg=CARD_BG, fg=ACCENT_BLUE).pack(
            anchor="w", pady=(4, 0)
        )

        content = tk.Frame(shell, bg=BG_DARK, padx=24, pady=22)
        content.pack(side="left", fill="both", expand=True)

        def _select_page(page_key: str) -> None:
            self._active_page = page_key
            _render_content()

        nav_items = [
            ("Siri / Gravity Co-Pilot", "copilot"),
            ("Meetings & Alarms", "meetings"),
            ("Email & Calendar APIs", "oauth"),
            ("Profile & Password", "profile"),
        ]
        for label, key in nav_items:
            tk.Button(
                sidebar,
                text=label,
                command=lambda k=key: _select_page(k),
                bg=CARD_BG,
                fg=FG_PRIMARY,
                relief="flat",
                anchor="w",
                padx=12,
                pady=9,
                font=("Segoe UI", 9, "bold"),
            ).pack(fill="x", pady=3)

        tk.Frame(sidebar, bg=SIDEBAR_BG).pack(fill="both", expand=True)

        tk.Button(
            sidebar,
            text="Emergency Kill Switch (Ctrl+Shift+M)",
            command=self.on_kill_switch,
            bg=DANGER,
            fg=FG_PRIMARY,
            relief="flat",
            font=("Segoe UI", 8, "bold"),
            pady=8,
        ).pack(fill="x", pady=(0, 8))

        def _logout() -> None:
            self.on_kill_switch()
            self.auth_client.logout()
            self._active_profile = None
            self._render()

        tk.Button(
            sidebar,
            text="Logout",
            command=_logout,
            bg=CARD_BG,
            fg=FG_MUTED,
            relief="flat",
            font=("Segoe UI", 9, "bold"),
            pady=7,
        ).pack(fill="x")

        def _render_content() -> None:
            for w in content.winfo_children():
                w.destroy()

            page = self._active_page
            if page == "copilot":
                tk.Label(
                    content,
                    text="Gravity / Siri-Style Desktop Co-Pilot",
                    font=("Segoe UI", 16, "bold"),
                    bg=BG_DARK,
                    fg=FG_PRIMARY,
                ).pack(anchor="w")
                tk.Label(
                    content,
                    text="Your floating AI pill stays anchored on top of any app. Mic audio remains 100% offline until wake word > 0.5 or Push-to-Talk.",
                    font=("Segoe UI", 9),
                    bg=BG_DARK,
                    fg=FG_MUTED,
                ).pack(anchor="w", pady=(4, 16))

                btn_row = tk.Frame(content, bg=BG_DARK)
                btn_row.pack(anchor="w")
                tk.Button(
                    btn_row,
                    text="Show Floating Siri/Gravity Bar",
                    command=self.floating_bar.show,
                    bg=ACCENT,
                    fg="#052E1E",
                    relief="flat",
                    font=("Segoe UI", 9, "bold"),
                    padx=14,
                    pady=8,
                ).pack(side="left", padx=(0, 8))
                tk.Button(
                    btn_row,
                    text="Hide Floating Bar",
                    command=self.floating_bar.hide,
                    bg=CARD_BG,
                    fg=FG_PRIMARY,
                    relief="flat",
                    font=("Segoe UI", 9),
                    padx=14,
                    pady=8,
                ).pack(side="left")

            elif page == "meetings":
                tk.Label(
                    content,
                    text="Synced Meetings & Auto-Launch",
                    font=("Segoe UI", 16, "bold"),
                    bg=BG_DARK,
                    fg=FG_PRIMARY,
                ).pack(anchor="w", pady=(0, 12))
                meetings = list(self.tool_ctx.upcoming_meetings)
                if not meetings:
                    tk.Label(
                        content,
                        text="No synced meetings yet. Connect your Google Calendar & backend WebSocket.",
                        bg=BG_DARK,
                        fg=FG_MUTED,
                    ).pack(anchor="w")
                for m in meetings:
                    mc = tk.Frame(content, bg=CARD_BG, padx=14, pady=10)
                    mc.pack(fill="x", pady=4)
                    tk.Label(mc, text=str(m.get("title", "Meeting")), font=("Segoe UI", 10, "bold"), bg=CARD_BG, fg=FG_PRIMARY).pack(
                        anchor="w"
                    )
                    tk.Label(mc, text=str(m.get("startIso", "")), font=("Segoe UI", 8), bg=CARD_BG, fg=ACCENT_BLUE).pack(
                        anchor="w"
                    )

            elif page == "oauth":
                tk.Label(
                    content,
                    text="Email & Calendar Permissions",
                    font=("Segoe UI", 16, "bold"),
                    bg=BG_DARK,
                    fg=FG_PRIMARY,
                ).pack(anchor="w", pady=(0, 8))
                tk.Label(
                    content,
                    text="Each user connects their own Gmail & Calendar OAuth credentials inside Windows Credential Manager.",
                    bg=BG_DARK,
                    fg=FG_MUTED,
                ).pack(anchor="w", pady=(0, 14))
                tk.Button(
                    content,
                    text="Open Email & Calendar Login Wizard",
                    command=lambda: threading.Thread(
                        target=prompt_user_setup_gui, args=(self.vault,), daemon=True
                    ).start(),
                    bg=ACCENT,
                    fg="#052E1E",
                    relief="flat",
                    font=("Segoe UI", 9, "bold"),
                    padx=14,
                    pady=9,
                ).pack(anchor="w")

            elif page == "profile":
                tk.Label(
                    content,
                    text="Update Profile & Backend Endpoints",
                    font=("Segoe UI", 16, "bold"),
                    bg=BG_DARK,
                    fg=FG_PRIMARY,
                ).pack(anchor="w", pady=(0, 12))

                name_v = tk.StringVar(value=profile.display_name)
                prof_v = tk.StringVar(value=profile.active_profile)
                lead_v = tk.StringVar(value=str(profile.alarm_lead_minutes))
                auto_v = tk.BooleanVar(value=profile.auto_open_meeting_link)
                http_v = tk.StringVar(value=self.vault.get_secret(KEY_HTTP_API_URL) or "")
                ws_v = tk.StringVar(value=self.vault.get_secret(KEY_WEBSOCKET_URL) or "")

                form = tk.Frame(content, bg=CARD_BG, padx=18, pady=16)
                form.pack(fill="x")

                for lbl, var in [
                    ("Display Name:", name_v),
                    ("Active Profile (Internship & Placement / Academic & Classes / Competitive Programming):", prof_v),
                    ("Alarm Lead Time (minutes before meeting):", lead_v),
                    ("Backend HTTP API URL (https://...):", http_v),
                    ("Backend WebSocket URL (wss://...):", ws_v),
                ]:
                    tk.Label(form, text=lbl, bg=CARD_BG, fg=FG_MUTED, font=("Segoe UI", 8, "bold"), anchor="w").pack(
                        fill="x", pady=(6, 2)
                    )
                    tk.Entry(form, textvariable=var, bg=INPUT_BG, fg=FG_PRIMARY, relief="flat").pack(
                        fill="x", ipady=5
                    )

                tk.Checkbutton(
                    form,
                    text="Auto-open verified meeting link on alarm",
                    variable=auto_v,
                    bg=CARD_BG,
                    fg=FG_PRIMARY,
                    selectcolor=INPUT_BG,
                ).pack(anchor="w", pady=(10, 6))

                def _save_profile() -> None:
                    try:
                        if http_v.get().strip():
                            self.vault.set_secret(KEY_HTTP_API_URL, http_v.get().strip())
                        if ws_v.get().strip():
                            self.vault.set_secret(KEY_WEBSOCKET_URL, ws_v.get().strip())
                        updated = UserProfile(
                            user_id=profile.user_id,
                            email=profile.email,
                            display_name=name_v.get().strip() or profile.user_id,
                            active_profile=prof_v.get().strip() or "Internship & Placement",
                            alarm_lead_minutes=max(1, int(lead_v.get().strip() or "1")),
                            auto_open_meeting_link=bool(auto_v.get()),
                            auth_provider=profile.auth_provider,
                        )
                        self._active_profile = self.auth_client.update_profile(updated)
                        messagebox.showinfo("Profile Saved", "Profile settings updated successfully.")
                        self._render()
                    except Exception as exc:
                        messagebox.showerror("Update Failed", str(exc))

                tk.Button(
                    form,
                    text="Save Profile Updates",
                    command=_save_profile,
                    bg=ACCENT,
                    fg="#052E1E",
                    relief="flat",
                    font=("Segoe UI", 9, "bold"),
                    padx=14,
                    pady=8,
                ).pack(anchor="e", pady=(8, 0))

        _render_content()

    def run(self) -> None:
        self._render()
        self.root.mainloop()

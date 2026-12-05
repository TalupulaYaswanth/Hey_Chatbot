"""Polished Laptop UI/UX for Hey Chatbot (Gravity AI / Siri-style Co-Pilot).

Features:
- Strict Auth Gate: users cannot enter the workspace without signing in;
  sessions persist across restarts until explicit Logout.
- Left Side Header: Logo, circular user profile photo, @userId, Email, active
  profile badge, custom theme color accent, navigation rail, and Logout.
- Email & Calendar Permissions: Asks the user's email and grants Gmail/Calendar
  access via Google OAuth consent + Allow/Deny toggles (no manual API key prompt).
- Theme Customization: Curated color palette swatches + custom hex + avatar upload.
- Siri / Gravity Floating Bar: Always-on-top orb adopting user's theme color.
"""

from __future__ import annotations

import re
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Callable

from PIL import Image, ImageOps, ImageTk

DESKTOP_ROOT = Path(__file__).resolve().parents[1]
if str(DESKTOP_ROOT) not in sys.path:
    sys.path.insert(0, str(DESKTOP_ROOT))

from actions.safe_tools import SafeToolContext, toggle_screen_mentor  # noqa: E402
from security.auth_client import AuthClient, UserProfile  # noqa: E402
from security.onboarding import prompt_user_setup_gui  # noqa: E402
from security.vault import (  # noqa: E402
    KEY_HTTP_API_URL,
    KEY_USER_EMAIL,
    KEY_WEBSOCKET_URL,
    SecretVault,
)
from storage.discussions_store import DISCUSSION_CATEGORIES, DiscussionsStore  # noqa: E402
from ui.branding import render_circular_avatar, render_logo_image  # noqa: E402
from ui.charts import draw_bar_chart, draw_donut_chart  # noqa: E402
from voice.wake_word import WakeWordGate  # noqa: E402

BG_DARK = "#070B14"
SIDEBAR_BG = "#0F172A"
CARD_BG = "#162033"
BORDER_COLOR = "#263449"
INPUT_BG = "#090F1D"
FG_PRIMARY = "#F8FAFC"
FG_MUTED = "#94A3B8"
ACCENT_BLUE = "#38BDF8"
DANGER = "#EF4444"

THEME_SWATCHES: list[tuple[str, str]] = [
    ("Emerald", "#10B981"),
    ("Ocean", "#38BDF8"),
    ("Violet", "#A855F7"),
    ("Amber", "#F59E0B"),
    ("Rose", "#F43F5E"),
]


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
        self.accent_hex = "#10B981"
        self._orb_photo: ImageTk.PhotoImage | None = None
        self._status_var = tk.StringVar(value="Ready - Say Hey Chatbot")

    def set_accent(self, accent_hex: str) -> None:
        self.accent_hex = accent_hex
        if self.window is not None and self.window.winfo_exists():
            self.hide()
            self.show()

    def show(self) -> None:
        if self.window is not None and self.window.winfo_exists():
            self.window.deiconify()
            self.window.lift()
            return

        win = tk.Toplevel(self.parent)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-alpha", 0.95)
        except tk.TclError:
            pass
        win.configure(bg=SIDEBAR_BG, highlightbackground=self.accent_hex, highlightthickness=2)

        screen_w = win.winfo_screenwidth()
        screen_h = win.winfo_screenheight()
        width, height = 450, 64
        win.geometry(f"{width}x{height}+{(screen_w - width) // 2}+{screen_h - 122}")

        self._orb_photo = ImageTk.PhotoImage(render_logo_image(40, accent_hex=self.accent_hex))
        row = tk.Frame(win, bg=SIDEBAR_BG, padx=12, pady=8)
        row.pack(fill="both", expand=True)

        orb = tk.Label(row, image=self._orb_photo, bg=SIDEBAR_BG, cursor="hand2")
        orb.pack(side="left", padx=(0, 10))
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
            bg=self.accent_hex,
            fg="#05130D",
            relief="flat",
            font=("Segoe UI", 8, "bold"),
            padx=9,
            pady=5,
        ).pack(side="left", padx=3)

        tk.Button(
            row,
            text="Screen",
            command=self._on_toggle_screen,
            bg=CARD_BG,
            fg=ACCENT_BLUE,
            relief="flat",
            font=("Segoe UI", 8, "bold"),
            padx=9,
            pady=5,
        ).pack(side="left", padx=3)

        tk.Button(
            row,
            text="Mute",
            command=self._on_mute,
            bg=DANGER,
            fg=FG_PRIMARY,
            relief="flat",
            font=("Segoe UI", 8, "bold"),
            padx=9,
            pady=5,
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
    """Main desktop UI/UX window with Strict Auth Gate, Side Header, Theme, and Avatar."""

    def __init__(
        self,
        vault: SecretVault,
        auth_client: AuthClient,
        gate: WakeWordGate,
        tool_ctx: SafeToolContext,
        on_kill_switch: Callable[[], None],
        on_authenticated: Callable[[UserProfile], None] | None = None,
        on_logged_out: Callable[[], None] | None = None,
    ) -> None:
        self.vault = vault
        self.auth_client = auth_client
        self.gate = gate
        self.tool_ctx = tool_ctx
        self.on_kill_switch = on_kill_switch
        self.on_authenticated_cb = on_authenticated
        self.on_logged_out_cb = on_logged_out
        self.discussions_store = DiscussionsStore()

        self.root = tk.Tk()
        self.root.title("Hey Chatbot - AI Co-Pilot Studio")
        self.root.geometry("980x650")
        self.root.configure(bg=BG_DARK)
        self.root.minsize(880, 580)

        self._logo_small: ImageTk.PhotoImage | None = None
        self._logo_large: ImageTk.PhotoImage | None = None
        self._avatar_small: ImageTk.PhotoImage | None = None
        self._avatar_large: ImageTk.PhotoImage | None = None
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

    def _accent(self) -> str:
        if self._active_profile and re.match(r"^#[0-9A-Fa-f]{6}$", self._active_profile.accent_color_hex):
            return self._active_profile.accent_color_hex
        return "#10B981"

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
            self.floating_bar.set_accent(self._accent())
            self._build_workspace_view()
            self.floating_bar.show()

    def _complete_login(self, profile: UserProfile) -> None:
        self._active_profile = profile
        if self.on_authenticated_cb is not None:
            self.on_authenticated_cb(profile)
        self._render()

    def _build_auth_view(self) -> None:
        accent = "#10B981"
        wrapper = tk.Frame(self.root, bg=BG_DARK)
        wrapper.pack(fill="both", expand=True)

        card = tk.Frame(
            wrapper,
            bg=SIDEBAR_BG,
            padx=32,
            pady=26,
            highlightbackground=BORDER_COLOR,
            highlightthickness=1,
        )
        card.place(relx=0.5, rely=0.5, anchor="center")

        self._logo_large = ImageTk.PhotoImage(render_logo_image(76, accent_hex=accent))
        tk.Label(card, image=self._logo_large, bg=SIDEBAR_BG).pack(pady=(0, 8))
        tk.Label(
            card,
            text="Hey Chatbot",
            font=("Segoe UI", 20, "bold"),
            bg=SIDEBAR_BG,
            fg=FG_PRIMARY,
        ).pack()
        tk.Label(
            card,
            text="Sign in to unlock your AI Co-Pilot, Email Triage & Meetings",
            font=("Segoe UI", 9),
            bg=SIDEBAR_BG,
            fg=FG_MUTED,
        ).pack(pady=(2, 16))

        mode_var = tk.StringVar(value="login")
        mode_bar = tk.Frame(card, bg=CARD_BG, padx=3, pady=3)
        mode_bar.pack(fill="x", pady=(0, 14))

        form_frame = tk.Frame(card, bg=SIDEBAR_BG, width=380)
        form_frame.pack(fill="x")

        def _entry(parent: tk.Misc, label: str, var: tk.StringVar, secret: bool = False) -> None:
            tk.Label(
                parent,
                text=label,
                bg=SIDEBAR_BG,
                fg=FG_MUTED,
                font=("Segoe UI", 8, "bold"),
                anchor="w",
            ).pack(fill="x", pady=(7, 2))
            tk.Entry(
                parent,
                textvariable=var,
                bg=INPUT_BG,
                fg=FG_PRIMARY,
                insertbackground=FG_PRIMARY,
                relief="flat",
                highlightbackground=BORDER_COLOR,
                highlightthickness=1,
                font=("Segoe UI", 10),
                width=38,
                show="*" if secret else "",
            ).pack(fill="x", ipady=6)

        mode_buttons: dict[str, tk.Button] = {}

        def _render_form() -> None:
            for w in form_frame.winfo_children():
                w.destroy()
            mode = mode_var.get()
            for key, btn in mode_buttons.items():
                btn.configure(
                    bg=accent if key == mode else CARD_BG,
                    fg="#05130D" if key == mode else FG_PRIMARY,
                )

            if mode == "login":
                ident_v = tk.StringVar()
                pw_v = tk.StringVar()
                _entry(form_frame, "Email ID or User ID", ident_v)
                _entry(form_frame, "Password", pw_v, secret=True)
                tk.Button(
                    form_frame,
                    text="Sign In",
                    bg=accent,
                    fg="#05130D",
                    relief="flat",
                    font=("Segoe UI", 10, "bold"),
                    pady=9,
                    command=lambda: _do_login(ident_v.get(), pw_v.get()),
                ).pack(fill="x", pady=(16, 6))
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
                    bg=accent,
                    fg="#05130D",
                    relief="flat",
                    font=("Segoe UI", 10, "bold"),
                    pady=9,
                    command=lambda: _do_signup(uid_v.get(), email_v.get(), pw_v.get()),
                ).pack(fill="x", pady=(16, 6))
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
                    font=("Segoe UI", 9, "bold"),
                    pady=6,
                    command=lambda: _do_reset_req(email_v.get()),
                ).pack(fill="x", pady=(8, 4))
                _entry(form_frame, "6-Digit Reset Code", code_v)
                _entry(form_frame, "New Password (min 8 chars)", new_pw_v, secret=True)
                tk.Button(
                    form_frame,
                    text="Update Password",
                    bg=accent,
                    fg="#05130D",
                    relief="flat",
                    font=("Segoe UI", 10, "bold"),
                    pady=9,
                    command=lambda: _do_reset_confirm(email_v.get(), code_v.get(), new_pw_v.get()),
                ).pack(fill="x", pady=(12, 6))

        def _switch(m: str) -> None:
            mode_var.set(m)
            _render_form()

        for text, m in [("Sign In", "login"), ("Create Account", "signup"), ("Reset Password", "reset")]:
            b = tk.Button(
                mode_bar,
                text=text,
                command=lambda target=m: _switch(target),
                bg=CARD_BG,
                fg=FG_PRIMARY,
                relief="flat",
                font=("Segoe UI", 9, "bold"),
                padx=12,
                pady=6,
            )
            b.pack(side="left", expand=True, fill="x", padx=2)
            mode_buttons[m] = b

        def _do_login(ident: str, pw: str) -> None:
            try:
                self._complete_login(self.auth_client.login(ident, pw))
            except Exception as exc:
                messagebox.showerror("Sign In Failed", str(exc))

        def _do_signup(uid: str, email: str, pw: str) -> None:
            try:
                self._complete_login(self.auth_client.signup(uid, email, pw))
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

        google_status_v = tk.StringVar(value="")

        def _do_google_continue() -> None:
            google_btn.configure(state="disabled", text="Waiting for Google in browser...")
            google_status_v.set("Opening Google Sign-In in your browser...")

            def _worker() -> None:
                try:
                    prof = self.auth_client.login_with_google_browser(
                        on_status=lambda msg: self.root.after(0, lambda m=msg: google_status_v.set(m))
                    )
                    self.root.after(0, lambda p=prof: self._complete_login(p))
                except Exception as exc:
                    err_text = str(exc)
                    def _on_err() -> None:
                        google_status_v.set("")
                        google_btn.configure(state="normal", text="G   Continue with Google")
                        messagebox.showerror("Google Sign-In", err_text)
                    self.root.after(0, _on_err)

            threading.Thread(target=_worker, daemon=True).start()

        _render_form()

        tk.Label(card, text="— or —", bg=SIDEBAR_BG, fg=FG_MUTED, font=("Segoe UI", 8)).pack(pady=6)
        google_btn = tk.Button(
            card,
            text="G   Continue with Google",
            command=_do_google_continue,
            bg="#FFFFFF",
            fg="#0F172A",
            relief="flat",
            font=("Segoe UI", 10, "bold"),
            pady=9,
        )
        google_btn.pack(fill="x", pady=(2, 2))
        tk.Label(card, textvariable=google_status_v, bg=SIDEBAR_BG, fg=ACCENT_BLUE, font=("Segoe UI", 8)).pack(
            pady=(4, 0)
        )

    def _build_workspace_view(self) -> None:
        assert self._active_profile is not None
        profile = self._active_profile
        accent = self._accent()

        shell = tk.Frame(self.root, bg=BG_DARK)
        shell.pack(fill="both", expand=True)

        # Left Side Header / Navigation Rail
        sidebar = tk.Frame(
            shell,
            bg=SIDEBAR_BG,
            width=265,
            padx=16,
            pady=18,
            highlightbackground=BORDER_COLOR,
            highlightthickness=1,
        )
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)

        header_row = tk.Frame(sidebar, bg=SIDEBAR_BG)
        header_row.pack(fill="x", pady=(0, 14))
        self._logo_small = ImageTk.PhotoImage(render_logo_image(38, accent_hex=accent))
        tk.Label(header_row, image=self._logo_small, bg=SIDEBAR_BG).pack(side="left", padx=(0, 10))
        title_col = tk.Frame(header_row, bg=SIDEBAR_BG)
        title_col.pack(side="left", fill="x")
        tk.Label(title_col, text="Hey Chatbot", font=("Segoe UI", 12, "bold"), bg=SIDEBAR_BG, fg=FG_PRIMARY).pack(
            anchor="w"
        )
        tk.Label(title_col, text="Co-Pilot Studio", font=("Segoe UI", 8), bg=SIDEBAR_BG, fg=accent).pack(anchor="w")

        # User Profile Card in Side Header with Custom Photo
        user_card = tk.Frame(
            sidebar,
            bg=CARD_BG,
            padx=12,
            pady=10,
            highlightbackground=BORDER_COLOR,
            highlightthickness=1,
        )
        user_card.pack(fill="x", pady=(0, 16))
        self._avatar_small = ImageTk.PhotoImage(
            render_circular_avatar(profile.avatar_path, profile.display_name, size=44, accent_hex=accent)
        )
        u_row = tk.Frame(user_card, bg=CARD_BG)
        u_row.pack(fill="x")
        tk.Label(u_row, image=self._avatar_small, bg=CARD_BG).pack(side="left", padx=(0, 10))
        u_text = tk.Frame(u_row, bg=CARD_BG)
        u_text.pack(side="left", fill="x", expand=True)
        tk.Label(u_text, text=profile.display_name, font=("Segoe UI", 10, "bold"), bg=CARD_BG, fg=FG_PRIMARY).pack(
            anchor="w"
        )
        tk.Label(u_text, text=f"@{profile.user_id}", font=("Segoe UI", 8), bg=CARD_BG, fg=accent).pack(anchor="w")
        tk.Label(user_card, text=profile.email, font=("Segoe UI", 8), bg=CARD_BG, fg=FG_MUTED).pack(
            anchor="w", pady=(6, 0)
        )
        tk.Label(
            user_card,
            text="Access: Permissions Mode",
            font=("Segoe UI", 8, "bold"),
            bg=CARD_BG,
            fg=ACCENT_BLUE,
        ).pack(anchor="w", pady=(2, 0))

        content = tk.Frame(shell, bg=BG_DARK, padx=26, pady=22)
        content.pack(side="left", fill="both", expand=True)

        nav_buttons: dict[str, tk.Button] = {}

        def _select_page(page_key: str) -> None:
            self._active_page = page_key
            _render_content()

        nav_items = [
            ("Siri / Gravity Co-Pilot", "copilot"),
            ("Discussions & Charts", "discussions"),
            ("Meetings & Alarms", "meetings"),
            ("Email & Calendar Permissions", "oauth"),
            ("Profile, Photo & Colors", "profile"),
        ]
        for label, key in nav_items:
            btn = tk.Button(
                sidebar,
                text=label,
                command=lambda k=key: _select_page(k),
                bg=CARD_BG,
                fg=FG_PRIMARY,
                relief="flat",
                anchor="w",
                padx=12,
                pady=10,
                font=("Segoe UI", 9, "bold"),
            )
            btn.pack(fill="x", pady=3)
            nav_buttons[key] = btn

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
            if self.on_logged_out_cb is not None:
                self.on_logged_out_cb()
            self._render()

        tk.Button(
            sidebar,
            text="Logout",
            command=_logout,
            bg=CARD_BG,
            fg=FG_MUTED,
            relief="flat",
            font=("Segoe UI", 9, "bold"),
            pady=8,
        ).pack(fill="x")

        def _render_content() -> None:
            for key, btn in nav_buttons.items():
                is_active = key == self._active_page
                btn.configure(
                    bg=accent if is_active else CARD_BG,
                    fg="#05130D" if is_active else FG_PRIMARY,
                )

            for w in content.winfo_children():
                w.destroy()

            page = self._active_page
            if page == "copilot":
                tk.Label(
                    content,
                    text="Gravity / Siri-Style Desktop Co-Pilot",
                    font=("Segoe UI", 17, "bold"),
                    bg=BG_DARK,
                    fg=FG_PRIMARY,
                ).pack(anchor="w")
                tk.Label(
                    content,
                    text="Your floating AI pill stays anchored over any app. Mic audio remains offline until wake word > 0.5 or Push-to-Talk.",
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
                    bg=accent,
                    fg="#05130D",
                    relief="flat",
                    font=("Segoe UI", 9, "bold"),
                    padx=16,
                    pady=9,
                ).pack(side="left", padx=(0, 8))
                tk.Button(
                    btn_row,
                    text="Hide Floating Bar",
                    command=self.floating_bar.hide,
                    bg=CARD_BG,
                    fg=FG_PRIMARY,
                    relief="flat",
                    font=("Segoe UI", 9),
                    padx=16,
                    pady=9,
                ).pack(side="left")

            elif page == "discussions":
                analytics = self.discussions_store.get_analytics(profile.user_id)
                tk.Label(
                    content,
                    text="Local Discussions & Analytics Charts",
                    font=("Segoe UI", 17, "bold"),
                    bg=BG_DARK,
                    fg=FG_PRIMARY,
                ).pack(anchor="w")
                tk.Label(
                    content,
                    text=f"Saved locally at: {analytics['storageDir']}",
                    font=("Segoe UI", 8),
                    bg=BG_DARK,
                    fg=FG_MUTED,
                ).pack(anchor="w", pady=(2, 10))

                # KPI Row
                kpi_row = tk.Frame(content, bg=BG_DARK)
                kpi_row.pack(fill="x", pady=(0, 10))
                for k_label, k_val in [
                    ("Total Discussions", str(analytics["totalDiscussions"])),
                    ("Total Messages", str(analytics["totalMessages"])),
                    ("Synced Meetings", str(len(self.tool_ctx.upcoming_meetings))),
                ]:
                    kc = tk.Frame(
                        kpi_row,
                        bg=CARD_BG,
                        padx=14,
                        pady=8,
                        highlightbackground=BORDER_COLOR,
                        highlightthickness=1,
                    )
                    kc.pack(side="left", expand=True, fill="x", padx=3)
                    tk.Label(kc, text=k_val, font=("Segoe UI", 14, "bold"), bg=CARD_BG, fg=accent).pack(anchor="w")
                    tk.Label(kc, text=k_label, font=("Segoe UI", 8), bg=CARD_BG, fg=FG_MUTED).pack(anchor="w")

                # Customizable Chart View Selector
                chart_mode_v = tk.StringVar(value="both")
                ctrl_row = tk.Frame(content, bg=BG_DARK)
                ctrl_row.pack(fill="x", pady=(0, 8))
                tk.Label(ctrl_row, text="Chart Layout:", bg=BG_DARK, fg=FG_MUTED, font=("Segoe UI", 8, "bold")).pack(
                    side="left", padx=(0, 8)
                )
                charts_holder = tk.Frame(content, bg=BG_DARK)
                charts_holder.pack(fill="x", pady=(0, 10))

                def _draw_charts() -> None:
                    for cw in charts_holder.winfo_children():
                        cw.destroy()
                    mode = chart_mode_v.get()
                    if mode in ("both", "bar"):
                        c_bar = tk.Canvas(
                            charts_holder,
                            width=320,
                            height=185,
                            bg=CARD_BG,
                            highlightbackground=BORDER_COLOR,
                            highlightthickness=1,
                        )
                        c_bar.pack(side="left", expand=True, fill="x", padx=(0, 6))
                        draw_bar_chart(
                            c_bar,
                            analytics["last7Days"],
                            accent_hex=accent,
                            title="7-Day Discussion Activity",
                        )
                    if mode in ("both", "donut"):
                        c_donut = tk.Canvas(
                            charts_holder,
                            width=320,
                            height=185,
                            bg=CARD_BG,
                            highlightbackground=BORDER_COLOR,
                            highlightthickness=1,
                        )
                        c_donut.pack(side="left", expand=True, fill="x")
                        draw_donut_chart(
                            c_donut,
                            analytics["byCategory"],
                            accent_hex=accent,
                            title="Discussions by Category",
                        )

                for c_lbl, c_val in [("Both Charts", "both"), ("Bar Only", "bar"), ("Donut Only", "donut")]:
                    tk.Button(
                        ctrl_row,
                        text=c_lbl,
                        command=lambda v=c_val: (chart_mode_v.set(v), _draw_charts()),
                        bg=CARD_BG,
                        fg=FG_PRIMARY,
                        relief="flat",
                        font=("Segoe UI", 8, "bold"),
                        padx=10,
                        pady=4,
                    ).pack(side="left", padx=2)
                _draw_charts()

                # New Local Discussion Form
                new_card = tk.Frame(
                    content,
                    bg=CARD_BG,
                    padx=12,
                    pady=10,
                    highlightbackground=BORDER_COLOR,
                    highlightthickness=1,
                )
                new_card.pack(fill="x", pady=(0, 8))
                title_v = tk.StringVar()
                cat_v = tk.StringVar(value="CODING_MENTOR")
                note_v = tk.StringVar()

                r1 = tk.Frame(new_card, bg=CARD_BG)
                r1.pack(fill="x", pady=(0, 6))
                tk.Entry(r1, textvariable=title_v, bg=INPUT_BG, fg=FG_PRIMARY, relief="flat", width=30).pack(
                    side="left", expand=True, fill="x", ipady=4, padx=(0, 6)
                )
                tk.OptionMenu(r1, cat_v, *DISCUSSION_CATEGORIES).pack(side="left")

                r2 = tk.Frame(new_card, bg=CARD_BG)
                r2.pack(fill="x")
                tk.Entry(r2, textvariable=note_v, bg=INPUT_BG, fg=FG_PRIMARY, relief="flat").pack(
                    side="left", expand=True, fill="x", ipady=4, padx=(0, 6)
                )

                def _save_discussion() -> None:
                    if not title_v.get().strip():
                        messagebox.showwarning("Missing Title", "Enter a title for this discussion.")
                        return
                    self.discussions_store.create_discussion(
                        user_id=profile.user_id,
                        title=title_v.get().strip(),
                        category=cat_v.get(),
                        initial_message=note_v.get().strip(),
                    )
                    _render_content()

                tk.Button(
                    r2,
                    text="Save Local Discussion",
                    command=_save_discussion,
                    bg=accent,
                    fg="#05130D",
                    relief="flat",
                    font=("Segoe UI", 8, "bold"),
                    padx=10,
                    pady=5,
                ).pack(side="left")

                # Recent Saved Discussions List
                for rec in self.discussions_store.list_discussions(profile.user_id)[:4]:
                    dc = tk.Frame(
                        content,
                        bg=CARD_BG,
                        padx=12,
                        pady=6,
                        highlightbackground=BORDER_COLOR,
                        highlightthickness=1,
                    )
                    dc.pack(fill="x", pady=2)
                    tk.Label(
                        dc,
                        text=f"[{rec.category}] {rec.title} ({len(rec.messages)} msgs)",
                        font=("Segoe UI", 9, "bold"),
                        bg=CARD_BG,
                        fg=FG_PRIMARY,
                    ).pack(side="left")
                    tk.Button(
                        dc,
                        text="Delete",
                        command=lambda did=rec.discussion_id: (self.discussions_store.delete_discussion(did), _render_content()),
                        bg=DANGER,
                        fg=FG_PRIMARY,
                        relief="flat",
                        font=("Segoe UI", 7, "bold"),
                        padx=6,
                        pady=2,
                    ).pack(side="right")

            elif page == "meetings":
                tk.Label(
                    content,
                    text="Synced Meetings & Auto-Launch",
                    font=("Segoe UI", 17, "bold"),
                    bg=BG_DARK,
                    fg=FG_PRIMARY,
                ).pack(anchor="w", pady=(0, 12))
                meetings = list(self.tool_ctx.upcoming_meetings)
                if not meetings:
                    tk.Label(
                        content,
                        text="No synced meetings yet. Connect your Mail & Calendar option first.",
                        bg=BG_DARK,
                        fg=FG_MUTED,
                    ).pack(anchor="w")
                for m in meetings:
                    mc = tk.Frame(
                        content,
                        bg=CARD_BG,
                        padx=14,
                        pady=10,
                        highlightbackground=BORDER_COLOR,
                        highlightthickness=1,
                    )
                    mc.pack(fill="x", pady=4)
                    tk.Label(mc, text=str(m.get("title", "Meeting")), font=("Segoe UI", 10, "bold"), bg=CARD_BG, fg=FG_PRIMARY).pack(
                        anchor="w"
                    )
                    tk.Label(mc, text=str(m.get("startIso", "")), font=("Segoe UI", 8), bg=CARD_BG, fg=accent).pack(
                        anchor="w"
                    )

            elif page == "oauth":
                tk.Label(
                    content,
                    text="Email & Calendar Permissions",
                    font=("Segoe UI", 17, "bold"),
                    bg=BG_DARK,
                    fg=FG_PRIMARY,
                ).pack(anchor="w", pady=(0, 6))
                tk.Label(
                    content,
                    text="Enter your email ID and grant permissions to access Gmail & Google Calendar.",
                    bg=BG_DARK,
                    fg=FG_MUTED,
                ).pack(anchor="w", pady=(0, 14))

                opt_card = tk.Frame(
                    content,
                    bg=CARD_BG,
                    padx=18,
                    pady=16,
                    highlightbackground=BORDER_COLOR,
                    highlightthickness=1,
                )
                opt_card.pack(fill="x")

                email_perm_v = tk.StringVar(
                    value=profile.email or (self.vault.get_secret(KEY_USER_EMAIL) or "")
                )
                allow_gmail_v = tk.BooleanVar(value=True)
                allow_cal_v = tk.BooleanVar(value=True)

                tk.Label(
                    opt_card,
                    text="Email ID for Gmail & Calendar Permissions",
                    font=("Segoe UI", 10, "bold"),
                    bg=CARD_BG,
                    fg=FG_PRIMARY,
                ).pack(anchor="w", pady=(0, 6))
                tk.Entry(
                    opt_card,
                    textvariable=email_perm_v,
                    bg=INPUT_BG,
                    fg=FG_PRIMARY,
                    insertbackground=FG_PRIMARY,
                    relief="flat",
                    width=52,
                ).pack(anchor="w", ipady=6, pady=(0, 10))

                tk.Checkbutton(
                    opt_card,
                    text="Allow Gmail Email Access (urgent internship & interview triage)",
                    variable=allow_gmail_v,
                    bg=CARD_BG,
                    fg=FG_PRIMARY,
                    selectcolor=INPUT_BG,
                    activebackground=CARD_BG,
                    activeforeground=FG_PRIMARY,
                ).pack(anchor="w", pady=2)
                tk.Checkbutton(
                    opt_card,
                    text="Allow Google Calendar Access (meeting sync & sleep-wake alarms)",
                    variable=allow_cal_v,
                    bg=CARD_BG,
                    fg=FG_PRIMARY,
                    selectcolor=INPUT_BG,
                    activebackground=CARD_BG,
                    activeforeground=FG_PRIMARY,
                ).pack(anchor="w", pady=(2, 12))

                def _grant_email_permissions() -> None:
                    clean_email = email_perm_v.get().strip().lower()
                    if "@" not in clean_email:
                        messagebox.showwarning("Email Required", "Please enter your valid email ID to grant permissions.")
                        return
                    self.vault.set_secret(KEY_USER_EMAIL, clean_email)
                    updated = UserProfile(
                        user_id=profile.user_id,
                        email=clean_email,
                        display_name=profile.display_name,
                        active_profile=profile.active_profile,
                        alarm_lead_minutes=profile.alarm_lead_minutes,
                        auto_open_meeting_link=profile.auto_open_meeting_link,
                        auth_provider=profile.auth_provider,
                        accent_color_hex=profile.accent_color_hex,
                        avatar_path=profile.avatar_path,
                        mail_calendar_mode="permissions",
                    )
                    self._active_profile = self.auth_client.update_profile(updated)
                    messagebox.showinfo(
                        "Permissions Granted",
                        f"Email & Calendar permissions saved for {clean_email}.",
                    )
                    self._render()

                btn_row = tk.Frame(opt_card, bg=CARD_BG)
                btn_row.pack(fill="x", pady=(4, 0))
                tk.Button(
                    btn_row,
                    text="Grant Email & Calendar Permissions",
                    command=_grant_email_permissions,
                    bg=accent,
                    fg="#05130D",
                    relief="flat",
                    font=("Segoe UI", 9, "bold"),
                    padx=14,
                    pady=8,
                ).pack(side="left", padx=(0, 10))
                def _browser_google_consent() -> None:
                    def _worker() -> None:
                        try:
                            prof = self.auth_client.login_with_google_browser(include_permissions=True)
                            def _done() -> None:
                                self._active_profile = prof
                                messagebox.showinfo(
                                    "Google Authorized",
                                    f"Signed in and authorized Gmail & Calendar permissions for {prof.email}.",
                                )
                                self._render()
                            self.root.after(0, _done)
                        except Exception as exc:
                            err_text = str(exc)
                            self.root.after(0, lambda: messagebox.showerror("Google Authorization", err_text))

                    threading.Thread(target=_worker, daemon=True).start()

                tk.Button(
                    btn_row,
                    text="Authorize via Google Browser Consent",
                    command=_browser_google_consent,
                    bg=ACCENT_BLUE,
                    fg="#082F49",
                    relief="flat",
                    font=("Segoe UI", 9, "bold"),
                    padx=14,
                    pady=8,
                ).pack(side="left")

            elif page == "profile":
                tk.Label(
                    content,
                    text="Customize Profile, Photo & Theme Colors",
                    font=("Segoe UI", 17, "bold"),
                    bg=BG_DARK,
                    fg=FG_PRIMARY,
                ).pack(anchor="w", pady=(0, 12))

                form = tk.Frame(
                    content,
                    bg=CARD_BG,
                    padx=18,
                    pady=16,
                    highlightbackground=BORDER_COLOR,
                    highlightthickness=1,
                )
                form.pack(fill="x")

                avatar_path_v = tk.StringVar(value=profile.avatar_path)
                color_v = tk.StringVar(value=profile.accent_color_hex)
                name_v = tk.StringVar(value=profile.display_name)
                prof_v = tk.StringVar(value=profile.active_profile)
                lead_v = tk.StringVar(value=str(profile.alarm_lead_minutes))
                auto_v = tk.BooleanVar(value=profile.auto_open_meeting_link)
                http_v = tk.StringVar(
                    value=self.vault.get_secret(KEY_HTTP_API_URL) or "https://hey-chatbot-backend.onrender.com"
                )
                ws_v = tk.StringVar(
                    value=self.vault.get_secret(KEY_WEBSOCKET_URL) or "wss://hey-chatbot-backend.onrender.com/ws"
                )

                top_row = tk.Frame(form, bg=CARD_BG)
                top_row.pack(fill="x", pady=(0, 10))
                self._avatar_large = ImageTk.PhotoImage(
                    render_circular_avatar(avatar_path_v.get(), profile.display_name, size=64, accent_hex=color_v.get())
                )
                avatar_lbl = tk.Label(top_row, image=self._avatar_large, bg=CARD_BG)
                avatar_lbl.pack(side="left", padx=(0, 14))

                def _upload_avatar() -> None:
                    selected = filedialog.askopenfilename(
                        title="Choose Profile Image",
                        filetypes=[("Images", "*.png *.jpg *.jpeg *.webp")],
                    )
                    if not selected:
                        return
                    try:
                        avatars_dir = DESKTOP_ROOT / "data" / "avatars"
                        avatars_dir.mkdir(parents=True, exist_ok=True)
                        dest = avatars_dir / f"{profile.user_id}.png"
                        img = Image.open(selected).convert("RGBA")
                        ImageOps.fit(img, (256, 256), method=Image.Resampling.LANCZOS).save(dest, format="PNG")
                        avatar_path_v.set(str(dest))
                        self._avatar_large = ImageTk.PhotoImage(
                            render_circular_avatar(str(dest), name_v.get(), size=64, accent_hex=color_v.get())
                        )
                        avatar_lbl.configure(image=self._avatar_large)
                    except Exception as exc:
                        messagebox.showerror("Image Error", str(exc))

                tk.Button(
                    top_row,
                    text="Upload Profile Image",
                    command=_upload_avatar,
                    bg=INPUT_BG,
                    fg=FG_PRIMARY,
                    relief="flat",
                    font=("Segoe UI", 9, "bold"),
                    padx=12,
                    pady=7,
                ).pack(side="left", padx=(0, 14))

                swatch_row = tk.Frame(top_row, bg=CARD_BG)
                swatch_row.pack(side="left", fill="x")
                tk.Label(swatch_row, text="Theme Color:", bg=CARD_BG, fg=FG_MUTED, font=("Segoe UI", 8, "bold")).pack(
                    anchor="w"
                )
                sw_btns = tk.Frame(swatch_row, bg=CARD_BG)
                sw_btns.pack(anchor="w", pady=(4, 0))
                for cname, chex in THEME_SWATCHES:
                    tk.Button(
                        sw_btns,
                        text=cname,
                        command=lambda hx=chex: color_v.set(hx),
                        bg=chex,
                        fg="#05130D",
                        relief="flat",
                        font=("Segoe UI", 8, "bold"),
                        padx=8,
                        pady=3,
                    ).pack(side="left", padx=2)

                for lbl, var in [
                    ("Display Name:", name_v),
                    ("Active Profile:", prof_v),
                    ("Alarm Lead Time (minutes):", lead_v),
                    ("Custom Theme Hex (#RRGGBB):", color_v),
                    ("Backend HTTP API URL (https://...):", http_v),
                    ("Backend WebSocket URL (wss://...):", ws_v),
                ]:
                    tk.Label(form, text=lbl, bg=CARD_BG, fg=FG_MUTED, font=("Segoe UI", 8, "bold"), anchor="w").pack(
                        fill="x", pady=(4, 1)
                    )
                    tk.Entry(form, textvariable=var, bg=INPUT_BG, fg=FG_PRIMARY, relief="flat").pack(
                        fill="x", ipady=4
                    )

                tk.Checkbutton(
                    form,
                    text="Auto-open verified meeting link on alarm",
                    variable=auto_v,
                    bg=CARD_BG,
                    fg=FG_PRIMARY,
                    selectcolor=INPUT_BG,
                ).pack(anchor="w", pady=(8, 4))

                def _save_profile() -> None:
                    try:
                        chosen_hex = color_v.get().strip().upper()
                        if not re.match(r"^#[0-9A-F]{6}$", chosen_hex):
                            raise ValueError("Theme color must be a valid hex code like #10B981")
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
                            accent_color_hex=chosen_hex,
                            avatar_path=avatar_path_v.get().strip(),
                            mail_calendar_mode=profile.mail_calendar_mode,
                        )
                        self._active_profile = self.auth_client.update_profile(updated)
                        messagebox.showinfo("Profile Saved", "Profile, avatar, and theme colors updated.")
                        self._render()
                    except Exception as exc:
                        messagebox.showerror("Update Failed", str(exc))

                tk.Button(
                    form,
                    text="Save Profile, Photo & Colors",
                    command=_save_profile,
                    bg=accent,
                    fg="#05130D",
                    relief="flat",
                    font=("Segoe UI", 9, "bold"),
                    padx=14,
                    pady=8,
                ).pack(anchor="e", pady=(6, 0))

        _render_content()

    def run(self) -> None:
        self._render()
        self.root.mainloop()

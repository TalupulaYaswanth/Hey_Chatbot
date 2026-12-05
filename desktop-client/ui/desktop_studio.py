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

import json
import re
import sys
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any, Callable

from PIL import Image, ImageOps, ImageTk

DESKTOP_ROOT = Path(__file__).resolve().parents[1]
if str(DESKTOP_ROOT) not in sys.path:
    sys.path.insert(0, str(DESKTOP_ROOT))

from actions.safe_tools import SafeToolContext, toggle_screen_mentor, validate_trusted_https_url  # noqa: E402
from security.auth_client import OFFLINE_GUIDE_MESSAGE, AuthClient, UserProfile  # noqa: E402
from security.onboarding import KEY_LAUNCH_PERMISSIONS_PROMPTED  # noqa: E402
from security.vault import KEY_USER_EMAIL, SecretVault  # noqa: E402
from storage.discussions_store import DISCUSSION_CATEGORIES, DiscussionsStore  # noqa: E402
from storage.triggers_store import AppTriggersStore, discover_installed_windows_apps  # noqa: E402
from ui.branding import render_circular_avatar, render_logo_image  # noqa: E402
from ui.charts import draw_bar_chart, draw_donut_chart  # noqa: E402
from voice.wake_word import WakeWordGate  # noqa: E402
from voice.windows_speech import listen_once_speech, listen_wake_phrase_offline, speak_text_async  # noqa: E402
from watchers.screen_navigator import capture_screen_jpeg_b64  # noqa: E402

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
    """Frameless circular floating Hey Chatbot logo orb anchored at screen corner & draggable anywhere."""

    _TRANS_KEY = "#010203"

    def __init__(
        self,
        parent: tk.Misc,
        gate: WakeWordGate,
        tool_ctx: SafeToolContext,
        on_kill_switch: Callable[[], None],
        on_open_studio: Callable[[], None],
        on_talk_trigger: Callable[[], None] | None = None,
        on_guide_screen: Callable[[], None] | None = None,
    ) -> None:
        self.parent = parent
        self.gate = gate
        self.tool_ctx = tool_ctx
        self.on_kill_switch = on_kill_switch
        self.on_open_studio = on_open_studio
        self.on_talk_trigger = on_talk_trigger
        self.on_guide_screen = on_guide_screen
        self.window: tk.Toplevel | None = None
        self.menu_win: tk.Toplevel | None = None
        self.accent_hex = "#10B981"
        self._orb_photo: ImageTk.PhotoImage | None = None
        self._status_var = tk.StringVar(value="Say Hey Chatbot or tap to Guide")
        self._pos_path = DESKTOP_ROOT / "data" / "orb_pos.json"

    def set_accent(self, accent_hex: str) -> None:
        self.accent_hex = accent_hex
        if self.window is not None and self.window.winfo_exists():
            self.hide()
            self.show()

    def _load_saved_pos(self, screen_w: int, screen_h: int, size: int) -> tuple[int, int]:
        default_x = max(16, screen_w - size - 26)
        default_y = max(40, screen_h - size - 78)
        try:
            if self._pos_path.is_file():
                data = json.loads(self._pos_path.read_text(encoding="utf-8"))
                x = max(0, min(screen_w - size, int(data.get("x", default_x))))
                y = max(0, min(screen_h - size, int(data.get("y", default_y))))
                return x, y
        except Exception:
            pass
        return default_x, default_y

    def _save_pos(self, x: int, y: int) -> None:
        try:
            self._pos_path.parent.mkdir(parents=True, exist_ok=True)
            self._pos_path.write_text(json.dumps({"x": int(x), "y": int(y)}), encoding="utf-8")
        except Exception:
            pass

    def show(self) -> None:
        if self.window is not None and self.window.winfo_exists():
            self.window.deiconify()
            self.window.lift()
            return

        size = 72
        win = tk.Toplevel(self.parent)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-transparentcolor", self._TRANS_KEY)
            win.configure(bg=self._TRANS_KEY)
            canvas_bg = self._TRANS_KEY
        except tk.TclError:
            win.configure(bg=SIDEBAR_BG)
            canvas_bg = SIDEBAR_BG

        screen_w = win.winfo_screenwidth()
        screen_h = win.winfo_screenheight()
        px, py = self._load_saved_pos(screen_w, screen_h, size)
        win.geometry(f"{size}x{size}+{px}+{py}")

        self._orb_photo = ImageTk.PhotoImage(render_logo_image(64, accent_hex=self.accent_hex))
        canvas = tk.Canvas(win, width=size, height=size, bg=canvas_bg, highlightthickness=0, cursor="hand2")
        canvas.pack(fill="both", expand=True)
        canvas.create_oval(2, 2, size - 2, size - 2, fill=SIDEBAR_BG, outline=self.accent_hex, width=3)
        canvas.create_image(size // 2, size // 2, image=self._orb_photo)

        drag = {"x": 0, "y": 0, "moved": False}

        def _on_press(event: tk.Event) -> None:
            drag["x"] = event.x
            drag["y"] = event.y
            drag["moved"] = False

        def _on_drag(event: tk.Event) -> None:
            if abs(event.x - drag["x"]) > 4 or abs(event.y - drag["y"]) > 4:
                drag["moved"] = True
            if drag["moved"]:
                nx = max(0, min(screen_w - size, win.winfo_x() + (event.x - drag["x"])))
                ny = max(0, min(screen_h - size, win.winfo_y() + (event.y - drag["y"])))
                win.geometry(f"+{nx}+{ny}")
                if self.menu_win is not None and self.menu_win.winfo_exists():
                    self.menu_win.destroy()
                    self.menu_win = None

        def _on_release(_event: tk.Event) -> None:
            if drag["moved"]:
                self._save_pos(win.winfo_x(), win.winfo_y())
            else:
                self._toggle_orb_menu()

        canvas.bind("<ButtonPress-1>", _on_press)
        canvas.bind("<B1-Motion>", _on_drag)
        canvas.bind("<ButtonRelease-1>", _on_release)

        self.window = win
        self._schedule_refresh()

    def _toggle_orb_menu(self) -> None:
        if self.menu_win is not None and self.menu_win.winfo_exists():
            self.menu_win.destroy()
            self.menu_win = None
            return
        if self.window is None or not self.window.winfo_exists():
            return
        menu = tk.Toplevel(self.parent)
        menu.overrideredirect(True)
        menu.attributes("-topmost", True)
        menu.configure(bg=SIDEBAR_BG, highlightbackground=self.accent_hex, highlightthickness=2)

        mw, mh = 265, 215
        sx = self.window.winfo_screenwidth()
        ox, oy = self.window.winfo_x(), self.window.winfo_y()
        mx = max(12, min(sx - mw - 12, ox - mw + 72))
        my = oy - mh - 10 if oy - mh - 10 > 20 else oy + 80
        menu.geometry(f"{mw}x{mh}+{mx}+{my}")

        box = tk.Frame(menu, bg=SIDEBAR_BG, padx=12, pady=10)
        box.pack(fill="both", expand=True)
        tk.Label(box, text="Hey Chatbot Assistant", font=("Segoe UI", 10, "bold"), bg=SIDEBAR_BG, fg=self.accent_hex).pack(anchor="w")
        tk.Label(box, textvariable=self._status_var, font=("Segoe UI", 8), bg=SIDEBAR_BG, fg=FG_MUTED, wraplength=235, justify="left").pack(anchor="w", pady=(2, 8))

        def _guide() -> None:
            menu.destroy()
            self.menu_win = None
            if self.on_guide_screen is not None:
                self.on_guide_screen()

        def _talk() -> None:
            menu.destroy()
            self.menu_win = None
            self._on_ptt()

        tk.Button(box, text="Guide Me (Observe Screen & Speak)", command=_guide, bg=self.accent_hex, fg="#05130D", relief="flat", font=("Segoe UI", 8, "bold"), pady=6).pack(fill="x", pady=2)
        tk.Button(box, text="Say 'Hey Chatbot' (Voice)", command=_talk, bg=CARD_BG, fg=ACCENT_BLUE, relief="flat", font=("Segoe UI", 8, "bold"), pady=6).pack(fill="x", pady=2)
        tk.Button(box, text="Open Co-Pilot Studio", command=lambda: (menu.destroy(), self.on_open_studio()), bg=CARD_BG, fg=FG_PRIMARY, relief="flat", font=("Segoe UI", 8), pady=5).pack(fill="x", pady=2)
        tk.Button(box, text="Privacy Mute (Ctrl+Shift+M)", command=lambda: (menu.destroy(), self._on_mute()), bg=DANGER, fg=FG_PRIMARY, relief="flat", font=("Segoe UI", 8, "bold"), pady=5).pack(fill="x", pady=2)
        self.menu_win = menu

    def set_status_message(self, text: str) -> None:
        self._status_var.set(text[:110])

    def _on_ptt(self) -> None:
        if self.gate.is_emergency_muted:
            self.gate.clear_emergency_mute()
        self.gate.trigger_push_to_talk()
        self._update_status_text()
        if self.on_talk_trigger is not None:
            self.on_talk_trigger()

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
            self._status_var.set("Observing Screen")
        elif self.gate.is_egress_allowed:
            self._status_var.set("Listening - Hey Chatbot")
        else:
            self._status_var.set("Say Hey Chatbot or tap Guide Me")

    def _schedule_refresh(self) -> None:
        if self.window is None or not self.window.winfo_exists():
            return
        self._update_status_text()
        self.window.after(700, self._schedule_refresh)

    def hide(self) -> None:
        if self.menu_win is not None and self.menu_win.winfo_exists():
            self.menu_win.destroy()
            self.menu_win = None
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
        self.triggers_store = AppTriggersStore()

        self.root = tk.Tk()
        self.root.title("Hey Chatbot - AI Co-Pilot Studio")
        sw = max(800, self.root.winfo_screenwidth())
        sh = max(600, self.root.winfo_screenheight())
        win_w = min(1020, int(sw * 0.88))
        win_h = min(680, int(sh * 0.86))
        pos_x = max(0, (sw - win_w) // 2)
        pos_y = max(0, (sh - win_h) // 2)
        self.root.geometry(f"{win_w}x{win_h}+{pos_x}+{pos_y}")
        self.root.configure(bg=BG_DARK)
        self.root.minsize(720, 520)

        self._logo_small: ImageTk.PhotoImage | None = None
        self._logo_large: ImageTk.PhotoImage | None = None
        self._avatar_small: ImageTk.PhotoImage | None = None
        self._avatar_large: ImageTk.PhotoImage | None = None
        self._active_profile: UserProfile | None = self.auth_client.current_session_profile()
        self._active_page = "copilot"
        self._voice_busy = False
        self._chat_busy = False
        self._wake_stop_event = threading.Event()
        self._chat_entries: list[dict[str, Any]] = []
        self.floating_bar = SiriGravityOverlay(
            parent=self.root,
            gate=self.gate,
            tool_ctx=self.tool_ctx,
            on_kill_switch=self.on_kill_switch,
            on_open_studio=self.bring_to_front,
            on_talk_trigger=self.trigger_voice_greeting_and_listen,
            on_guide_screen=lambda: self.guide_from_active_screen(
                "Observe what is on my screen and guide me step-by-step on what I should do next.",
                speak_reply=True,
            ),
        )
        self._start_single_turn_wake_daemon()

    def _start_single_turn_wake_daemon(self) -> None:
        """Run offline Edge-KWS listener; opens strictly 1 command turn per wake phrase."""
        if sys.platform != "win32":
            return

        def _loop() -> None:
            while not self._wake_stop_event.is_set():
                wake_cfg = self.auth_client.get_wake_settings()
                if (
                    self._active_profile is None
                    or self.gate.is_emergency_muted
                    or self._voice_busy
                    or self._chat_busy
                    or not wake_cfg.get("autoWakeListen", True)
                ):
                    time.sleep(0.5)
                    continue
                heard = listen_wake_phrase_offline(wake_cfg["wakePhrase"], timeout_seconds=4)
                if heard and not self._wake_stop_event.is_set() and not self.gate.is_emergency_muted:
                    self.gate.open_gate()
                    self.root.after(0, lambda: self.trigger_voice_greeting_and_listen(from_wake=True))
                    time.sleep(1.0)

        threading.Thread(target=_loop, name="hey-chatbot-kws-standby", daemon=True).start()

    def guide_from_active_screen(self, question: str, speak_reply: bool = True) -> None:
        """Observe the active screen in RAM and speak step-by-step guidance (or offline warning)."""
        profile = self._active_profile
        if profile is None or self._chat_busy:
            return
        self._chat_busy = True
        self.floating_bar.set_status_message("Observing screen to guide you...")
        self._chat_entries.append({"is_user": True, "text": question, "actions": []})
        if self._active_page == "copilot":
            self._render()

        def _worker() -> None:
            try:
                b64_img, priv_err = capture_screen_jpeg_b64()
            except Exception as exc:
                b64_img, priv_err = None, str(exc)

            if b64_img is None:
                reply = priv_err or "Could not capture the current screen."
                actions: list[dict[str, Any]] = []
            else:
                res = self.auth_client.analyze_screen_guidance(b64_img, question)
                reply = str(res.get("summary") or OFFLINE_GUIDE_MESSAGE)
                actions = [
                    {"type": "open_url", "label": f"Open {u[:28]}", "target": u}
                    for u in (res.get("trustedLinks") or [])
                ]

            self.discussions_store.save_chat_and_trigger(
                user_id=profile.user_id,
                prompt=question,
                reply=reply,
                actions=actions,
            )
            if speak_reply:
                speak_text_async(reply)

            def _done() -> None:
                self._chat_busy = False
                self.floating_bar.set_status_message(reply)
                self._chat_entries.append({"is_user": False, "text": reply, "actions": actions})
                self._render()

            self.root.after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    def trigger_voice_greeting_and_listen(self, from_wake: bool = False) -> None:
        """Respond when user invokes 'Hey Chatbot' -> 1 single turn -> close back to KWS_STANDBY."""
        if self._active_profile is None or self._voice_busy:
            return
        self._voice_busy = True
        wake_cfg = self.auth_client.get_wake_settings()
        if not from_wake:
            self._active_page = "copilot"
            self.bring_to_front()
        self.gate.open_gate()
        self.floating_bar.set_status_message("Listening (1 turn)...")
        speak_text_async(wake_cfg["wakeReply"])

        def _worker() -> None:
            try:
                spoken = listen_once_speech(timeout_seconds=8)
                if spoken:
                    self.root.after(0, lambda s=spoken: self._send_copilot_message(s, speak_reply=True))
                else:
                    self.root.after(0, lambda: self.floating_bar.set_status_message("Say Hey Chatbot or tap Guide Me"))
            finally:
                # Hey-Google style: immediately close active gate after single turn finishes
                self.gate.finish_single_turn()
                self._voice_busy = False

        threading.Thread(target=_worker, daemon=True).start()

    def _execute_local_action(self, act: dict[str, Any]) -> None:
        profile = self._active_profile
        act_type = str(act.get("type") or "")
        target = str(act.get("target") or "")
        if act_type == "open_url" and validate_trusted_https_url(target):
            webbrowser.open(target)
        elif act_type == "schedule_test_alarm":
            speak_text_async("Hey Chatbot reminder alarm triggered!")
            messagebox.showinfo("Hey Chatbot Alarm", "Local wakeup/reminder alarm triggered!")
        elif act_type == "save_discussion" and profile is not None:
            note = target.strip() or "Saved from Hey Chatbot"
            self.discussions_store.create_discussion(
                user_id=profile.user_id,
                title=note[:64],
                category=self.discussions_store.classify_category(note),
                initial_message=note,
            )
            self._render()
        elif act_type == "start_orb":
            self.floating_bar.show()
        elif act_type == "stop_orb":
            self.floating_bar.hide()
        elif act_type == "open_tab":
            self._active_page = "discussions" if target == "charts" else ("meetings" if target == "meetings" else "copilot")
            self._render()
        elif act_type == "run_trigger" and profile is not None:
            matched = next((t for t in self.triggers_store.list_triggers(profile.user_id) if t.trigger_id == target), None)
            if matched is not None:
                self.triggers_store.execute_trigger(
                    matched,
                    speak_fn=speak_text_async,
                    alarm_fn=lambda msg: messagebox.showinfo("Hey Chatbot Trigger", msg),
                )

    def _send_copilot_message(self, raw_prompt: str, speak_reply: bool = False) -> None:
        profile = self._active_profile
        prompt = raw_prompt.strip()
        if profile is None or not prompt or self._chat_busy:
            return
        lower = prompt.lower()
        if any(k in lower for k in ("guide me", "i want to do this", "observe screen", "what should i do", "help me with this")):
            self.guide_from_active_screen(prompt, speak_reply=True)
            return
        self._chat_busy = True
        self._chat_entries.append({"is_user": True, "text": prompt, "actions": []})
        if self._active_page == "copilot":
            self._render()

        def _worker() -> None:
            local_match = self.triggers_store.find_matching_trigger(profile.user_id, prompt)
            local_ctx = self.discussions_store.build_local_context_summary(profile.user_id)
            res = self.auth_client.ask_ai_chat(prompt, local_context=local_ctx)
            reply = str(res.get("reply") or "Ready to assist.")
            actions = list(res.get("actions") or [])
            if local_match is not None:
                actions.insert(0, {"type": "run_trigger", "label": f"Trigger: {local_match.title}", "target": local_match.trigger_id})
            saved_rec = self.discussions_store.save_chat_and_trigger(
                user_id=profile.user_id,
                prompt=prompt,
                reply=reply,
                actions=actions,
            )
            if saved_rec is not None and not any(a.get("type") == "open_tab" for a in actions):
                actions.append({"type": "open_tab", "label": "Saved Locally: View Charts", "target": "charts"})
            if speak_reply:
                speak_text_async(reply)

            def _done() -> None:
                self._chat_busy = False
                self._chat_entries.append({"is_user": False, "text": reply, "actions": actions})
                if local_match is not None and (
                    prompt.lower().startswith("open ")
                    or "trigger" in prompt.lower()
                    or "launch" in prompt.lower()
                ):
                    self.triggers_store.execute_trigger(
                        local_match,
                        speak_fn=speak_text_async,
                        alarm_fn=lambda msg: messagebox.showinfo("Hey Chatbot Trigger", msg),
                    )
                for auto_act in actions:
                    if auto_act.get("type") in ("schedule_test_alarm", "start_orb"):
                        self._execute_local_action(auto_act)
                        break
                self._render()

            self.root.after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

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
        auth_canvas = tk.Canvas(self.root, bg=BG_DARK, highlightthickness=0)
        auth_scroll = tk.Scrollbar(self.root, orient="vertical", command=auth_canvas.yview)
        auth_canvas.configure(yscrollcommand=auth_scroll.set)
        auth_scroll.pack(side="right", fill="y")
        auth_canvas.pack(side="left", fill="both", expand=True)

        wrapper = tk.Frame(auth_canvas, bg=BG_DARK, padx=24, pady=24)
        win_id = auth_canvas.create_window((0, 0), window=wrapper, anchor="nw")

        def _sync_auth_scroll(_event: object = None) -> None:
            auth_canvas.configure(scrollregion=auth_canvas.bbox("all"))
            cw = max(360, auth_canvas.winfo_width())
            auth_canvas.itemconfigure(win_id, width=cw)

        wrapper.bind("<Configure>", _sync_auth_scroll)
        auth_canvas.bind("<Configure>", _sync_auth_scroll)

        card = tk.Frame(
            wrapper,
            bg=SIDEBAR_BG,
            padx=32,
            pady=24,
            highlightbackground=BORDER_COLOR,
            highlightthickness=1,
        )
        card.pack(anchor="center", pady=12)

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

        # Scrollable & resize-adjustable main content panel
        right_panel = tk.Frame(shell, bg=BG_DARK)
        right_panel.pack(side="left", fill="both", expand=True)
        content_canvas = tk.Canvas(right_panel, bg=BG_DARK, highlightthickness=0)
        content_scroll = tk.Scrollbar(right_panel, orient="vertical", command=content_canvas.yview)
        content_canvas.configure(yscrollcommand=content_scroll.set)
        content_scroll.pack(side="right", fill="y")
        content_canvas.pack(side="left", fill="both", expand=True)

        content = tk.Frame(content_canvas, bg=BG_DARK, padx=26, pady=22)
        content_win_id = content_canvas.create_window((0, 0), window=content, anchor="nw")

        def _sync_content_scroll(_event: object = None) -> None:
            content_canvas.configure(scrollregion=content_canvas.bbox("all"))
            cw = max(420, content_canvas.winfo_width())
            content_canvas.itemconfigure(content_win_id, width=cw)

        content.bind("<Configure>", _sync_content_scroll)
        content_canvas.bind("<Configure>", _sync_content_scroll)
        content_canvas.bind_all(
            "<MouseWheel>",
            lambda e: content_canvas.yview_scroll(int(-1 * (e.delta / 120)), "units"),
        )

        nav_buttons: dict[str, tk.Button] = {}

        def _select_page(page_key: str) -> None:
            self._active_page = page_key
            _render_content()

        nav_items = [
            ("Siri / Gravity Co-Pilot", "copilot"),
            ("Discussions & Charts", "discussions"),
            ("Meetings & Alarms", "meetings"),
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
            self._chat_entries = []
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
                if not self._chat_entries:
                    thread = self.discussions_store.get_or_create_chat_thread(profile.user_id)
                    if thread.messages:
                        for m in thread.messages[-20:]:
                            self._chat_entries.append(
                                {"is_user": m.get("role") == "user", "text": m.get("text", ""), "actions": []}
                            )
                    else:
                        self._chat_entries.append(
                            {
                                "is_user": False,
                                "text": f"Hi {profile.display_name}! Say or type 'Hey Chatbot' anytime. Conversations, staff notes, and triggers save locally on your laptop.",
                                "actions": [
                                    {"type": "schedule_test_alarm", "label": "Test Wakeup Alarm", "target": "5"},
                                    {"type": "open_url", "label": "Open Google Meet", "target": "https://meet.google.com"},
                                ],
                            }
                        )

                tk.Label(
                    content,
                    text="Hey Chatbot Co-Pilot (Local Memory & Triggers)",
                    font=("Segoe UI", 17, "bold"),
                    bg=BG_DARK,
                    fg=FG_PRIMARY,
                ).pack(anchor="w")
                tk.Label(
                    content,
                    text="Say 'Hey Chatbot' or type below. All chat history, staff notes, and monitored topics save locally in your device files.",
                    font=("Segoe UI", 9),
                    bg=BG_DARK,
                    fg=FG_MUTED,
                    wraplength=640,
                    justify="left",
                ).pack(anchor="w", pady=(4, 12))

                btn_row = tk.Frame(content, bg=BG_DARK)
                btn_row.pack(fill="x", pady=(0, 10))
                tk.Button(
                    btn_row,
                    text="Say 'Hey Chatbot' (Voice)",
                    command=self.trigger_voice_greeting_and_listen,
                    bg=accent,
                    fg="#05130D",
                    relief="flat",
                    font=("Segoe UI", 9, "bold"),
                    padx=12,
                    pady=7,
                ).pack(side="left", padx=(0, 6))
                tk.Button(
                    btn_row,
                    text="Show Floating Bar",
                    command=self.floating_bar.show,
                    bg=CARD_BG,
                    fg=FG_PRIMARY,
                    relief="flat",
                    font=("Segoe UI", 8, "bold"),
                    padx=10,
                    pady=7,
                ).pack(side="left", padx=(0, 6))
                tk.Button(
                    btn_row,
                    text="Hide Floating Bar",
                    command=self.floating_bar.hide,
                    bg=CARD_BG,
                    fg=FG_MUTED,
                    relief="flat",
                    font=("Segoe UI", 8),
                    padx=10,
                    pady=7,
                ).pack(side="left", padx=(0, 6))
                tk.Button(
                    btn_row,
                    text="+ Add Trigger (Link or App)",
                    command=lambda: self._open_add_trigger_popup(profile),
                    bg=CARD_BG,
                    fg=ACCENT_BLUE,
                    relief="flat",
                    font=("Segoe UI", 8, "bold"),
                    padx=10,
                    pady=7,
                ).pack(side="left")

                quick_row = tk.Frame(content, bg=BG_DARK)
                quick_row.pack(fill="x", pady=(0, 10))
                for q_lbl, q_prompt in [
                    ("Hey Chatbot", "Hey Chatbot"),
                    ("Save Staff Note", "Save staff note: check lab schedule locally"),
                    ("Ring Alarm", "Ring wakeup alarm"),
                    ("Open Meet", "Open Google Meet"),
                ]:
                    tk.Button(
                        quick_row,
                        text=q_lbl,
                        command=lambda p=q_prompt: self._send_copilot_message(p),
                        bg=CARD_BG,
                        fg=ACCENT_BLUE,
                        relief="flat",
                        font=("Segoe UI", 8, "bold"),
                        padx=10,
                        pady=5,
                    ).pack(side="left", padx=(0, 6))

                for entry in self._chat_entries[-12:]:
                    is_u = bool(entry.get("is_user"))
                    card_c = tk.Frame(
                        content,
                        bg=SIDEBAR_BG if not is_u else CARD_BG,
                        padx=12,
                        pady=10,
                        highlightbackground=accent if not is_u else BORDER_COLOR,
                        highlightthickness=1,
                    )
                    card_c.pack(fill="x", pady=4)
                    tk.Label(
                        card_c,
                        text="You" if is_u else "Hey Chatbot (Local Memory)",
                        font=("Segoe UI", 8, "bold"),
                        bg=card_c["bg"],
                        fg=FG_MUTED if is_u else accent,
                    ).pack(anchor="w")
                    tk.Label(
                        card_c,
                        text=str(entry.get("text", "")),
                        font=("Segoe UI", 9),
                        bg=card_c["bg"],
                        fg=FG_PRIMARY,
                        wraplength=600,
                        justify="left",
                        anchor="w",
                    ).pack(fill="x", pady=(3, 0))
                    acts = entry.get("actions") or []
                    if acts:
                        arow = tk.Frame(card_c, bg=card_c["bg"])
                        arow.pack(anchor="w", pady=(6, 0))
                        for act in acts:
                            tk.Button(
                                arow,
                                text=str(act.get("label") or act.get("type")),
                                command=lambda a=act: self._execute_local_action(a),
                                bg=accent,
                                fg="#05130D",
                                relief="flat",
                                font=("Segoe UI", 8, "bold"),
                                padx=8,
                                pady=4,
                            ).pack(side="left", padx=(0, 6))

                input_row = tk.Frame(content, bg=BG_DARK, pady=10)
                input_row.pack(fill="x")
                chat_v = tk.StringVar()
                chat_entry = tk.Entry(
                    input_row,
                    textvariable=chat_v,
                    bg=INPUT_BG,
                    fg=FG_PRIMARY,
                    insertbackground=FG_PRIMARY,
                    relief="flat",
                    font=("Segoe UI", 10),
                )
                chat_entry.pack(side="left", fill="x", expand=True, ipady=6, padx=(0, 8))

                def _submit_chat(_e: object = None) -> None:
                    msg = chat_v.get().strip()
                    if msg:
                        chat_v.set("")
                        self._send_copilot_message(msg)

                chat_entry.bind("<Return>", _submit_chat)
                tk.Button(
                    input_row,
                    text="Send" if not self._chat_busy else "...",
                    state="disabled" if self._chat_busy else "normal",
                    command=_submit_chat,
                    bg=accent,
                    fg="#05130D",
                    relief="flat",
                    font=("Segoe UI", 9, "bold"),
                    padx=16,
                    pady=7,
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
                m_head = tk.Frame(content, bg=BG_DARK)
                m_head.pack(fill="x", pady=(0, 12))
                tk.Label(
                    m_head,
                    text="Meetings, Link Triggers & Installed App Triggers",
                    font=("Segoe UI", 17, "bold"),
                    bg=BG_DARK,
                    fg=FG_PRIMARY,
                ).pack(side="left")
                tk.Button(
                    m_head,
                    text="+ Add Trigger (Link or App)",
                    command=lambda: self._open_add_trigger_popup(profile),
                    bg=accent,
                    fg="#05130D",
                    relief="flat",
                    font=("Segoe UI", 9, "bold"),
                    padx=12,
                    pady=7,
                ).pack(side="right")

                saved_trigs = self.triggers_store.list_triggers(profile.user_id)
                if saved_trigs:
                    tk.Label(
                        content,
                        text=f"My Saved Triggers ({len(saved_trigs)})",
                        font=("Segoe UI", 11, "bold"),
                        bg=BG_DARK,
                        fg=FG_PRIMARY,
                    ).pack(anchor="w", pady=(0, 6))
                    for trig in saved_trigs:
                        tc = tk.Frame(
                            content,
                            bg=CARD_BG,
                            padx=14,
                            pady=10,
                            highlightbackground=accent,
                            highlightthickness=1,
                        )
                        tc.pack(fill="x", pady=4)
                        t_left = tk.Frame(tc, bg=CARD_BG)
                        t_left.pack(side="left", fill="x", expand=True)
                        kind_lbl = "App Trigger" if trig.kind == "APP" else "Link Trigger"
                        tk.Label(
                            t_left,
                            text=f"{kind_lbl} • {trig.title}",
                            font=("Segoe UI", 10, "bold"),
                            bg=CARD_BG,
                            fg=FG_PRIMARY,
                        ).pack(anchor="w")
                        sub_txt = (
                            f"{trig.app_name} ({trig.action_mode})"
                            if trig.kind == "APP"
                            else trig.target_url
                        )
                        tk.Label(t_left, text=sub_txt, font=("Segoe UI", 8), bg=CARD_BG, fg=FG_MUTED).pack(anchor="w")
                        tk.Button(
                            tc,
                            text="Trigger",
                            command=lambda tr=trig: self.triggers_store.execute_trigger(
                                tr,
                                speak_fn=speak_text_async,
                                alarm_fn=lambda msg: messagebox.showinfo("Hey Chatbot Trigger", msg),
                            ),
                            bg=accent,
                            fg="#05130D",
                            relief="flat",
                            font=("Segoe UI", 8, "bold"),
                            padx=10,
                            pady=4,
                        ).pack(side="right", padx=(6, 0))
                        tk.Button(
                            tc,
                            text="Del",
                            command=lambda tid=trig.trigger_id: (
                                self.triggers_store.delete_trigger(profile.user_id, tid),
                                _render_content(),
                            ),
                            bg=DANGER,
                            fg=FG_PRIMARY,
                            relief="flat",
                            font=("Segoe UI", 8, "bold"),
                            padx=8,
                            pady=4,
                        ).pack(side="right")

                meetings = list(self.tool_ctx.upcoming_meetings)
                if not meetings and not saved_trigs:
                    tk.Label(
                        content,
                        text="No synced meetings or custom triggers yet. Click '+ Add Trigger (Link or App)' above.",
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

                wake_cfg = self.auth_client.get_wake_settings()
                wake_card = tk.Frame(
                    content,
                    bg=CARD_BG,
                    padx=18,
                    pady=14,
                    highlightbackground=BORDER_COLOR,
                    highlightthickness=1,
                )
                wake_card.pack(fill="x", pady=(12, 0))
                tk.Label(
                    wake_card,
                    text="Custom Hey Chatbot Wake & Single-Turn Mode",
                    font=("Segoe UI", 12, "bold"),
                    bg=CARD_BG,
                    fg=FG_PRIMARY,
                ).pack(anchor="w")
                tk.Label(
                    wake_card,
                    text="Works like Hey Google: offline KWS Standby ignores 24/7 room audio and opens 1 active turn only when your wake phrase is spoken.",
                    font=("Segoe UI", 8),
                    bg=CARD_BG,
                    fg=FG_MUTED,
                    wraplength=680,
                    justify="left",
                ).pack(anchor="w", pady=(2, 8))

                wake_phrase_v = tk.StringVar(value=wake_cfg["wakePhrase"])
                wake_reply_v = tk.StringVar(value=wake_cfg["wakeReply"])
                wake_auto_v = tk.BooleanVar(value=bool(wake_cfg.get("autoWakeListen", True)))

                tk.Checkbutton(
                    wake_card,
                    text="Auto-listen offline in KWS Standby (single-turn wake only)",
                    variable=wake_auto_v,
                    bg=CARD_BG,
                    fg=FG_PRIMARY,
                    selectcolor=INPUT_BG,
                ).pack(anchor="w", pady=(0, 6))

                for lbl, var in [
                    ("Wake Phrase (e.g. Hey Chatbot / Hey HR Bot):", wake_phrase_v),
                    ("Custom Spoken Reply Sentence:", wake_reply_v),
                ]:
                    tk.Label(wake_card, text=lbl, bg=CARD_BG, fg=FG_MUTED, font=("Segoe UI", 8, "bold"), anchor="w").pack(
                        fill="x", pady=(4, 1)
                    )
                    tk.Entry(wake_card, textvariable=var, bg=INPUT_BG, fg=FG_PRIMARY, relief="flat").pack(
                        fill="x", ipady=4
                    )

                def _save_wake() -> None:
                    saved = self.auth_client.save_wake_settings(
                        wake_phrase_v.get(),
                        wake_reply_v.get(),
                        bool(wake_auto_v.get()),
                    )
                    messagebox.showinfo("Saved", f"Saved wake phrase '{saved['wakePhrase']}' in Single-Turn KWS mode.")

                w_btns = tk.Frame(wake_card, bg=CARD_BG)
                w_btns.pack(fill="x", pady=(8, 0))
                tk.Button(
                    w_btns,
                    text="Test Spoken Reply",
                    command=lambda: speak_text_async(wake_reply_v.get()),
                    bg=INPUT_BG,
                    fg=FG_PRIMARY,
                    relief="flat",
                    font=("Segoe UI", 9, "bold"),
                    padx=12,
                    pady=6,
                ).pack(side="left")
                tk.Button(
                    w_btns,
                    text="Save Wake Settings",
                    command=_save_wake,
                    bg=accent,
                    fg="#05130D",
                    relief="flat",
                    font=("Segoe UI", 9, "bold"),
                    padx=12,
                    pady=6,
                ).pack(side="right")

                pw_card = tk.Frame(
                    content,
                    bg=CARD_BG,
                    padx=18,
                    pady=14,
                    highlightbackground=BORDER_COLOR,
                    highlightthickness=1,
                )
                pw_card.pack(fill="x", pady=(12, 0))
                tk.Label(
                    pw_card,
                    text="Account Password Security",
                    font=("Segoe UI", 12, "bold"),
                    bg=CARD_BG,
                    fg=FG_PRIMARY,
                ).pack(anchor="w", pady=(0, 6))
                cur_pw_v = tk.StringVar()
                new_pw_v = tk.StringVar()
                if profile.auth_provider != "google":
                    tk.Label(pw_card, text="Current Password:", bg=CARD_BG, fg=FG_MUTED, font=("Segoe UI", 8, "bold")).pack(anchor="w")
                    tk.Entry(pw_card, textvariable=cur_pw_v, bg=INPUT_BG, fg=FG_PRIMARY, relief="flat", show="*").pack(fill="x", ipady=4, pady=(2, 6))
                tk.Label(pw_card, text="New Account Password (min 8 chars):", bg=CARD_BG, fg=FG_MUTED, font=("Segoe UI", 8, "bold")).pack(anchor="w")
                tk.Entry(pw_card, textvariable=new_pw_v, bg=INPUT_BG, fg=FG_PRIMARY, relief="flat", show="*").pack(fill="x", ipady=4, pady=(2, 8))

                def _save_account_password() -> None:
                    try:
                        self.auth_client.change_password(cur_pw_v.get(), new_pw_v.get())
                        cur_pw_v.set("")
                        new_pw_v.set("")
                        messagebox.showinfo(
                            "Password Saved",
                            "Account password updated. You can sign in using your Email/User ID & Password.",
                        )
                    except Exception as exc:
                        messagebox.showerror("Password Update Failed", str(exc))

                tk.Button(
                    pw_card,
                    text="Set / Update Account Password",
                    command=_save_account_password,
                    bg=ACCENT_BLUE,
                    fg="#082F49",
                    relief="flat",
                    font=("Segoe UI", 9, "bold"),
                    padx=14,
                    pady=7,
                ).pack(anchor="e")

        _render_content()

        def _verify_session_bg() -> None:
            verified = self.auth_client.verify_session()
            if verified is None:
                self.root.after(0, _logout)

        threading.Thread(target=_verify_session_bg, daemon=True).start()
        if not self.vault.get_secret(KEY_LAUNCH_PERMISSIONS_PROMPTED):
            self.root.after(200, lambda: self._prompt_entry_permissions_modal(profile))

    def _prompt_entry_permissions_modal(self, profile: UserProfile) -> None:
        """Ask permissions cleanly when opening & entering the downloaded Windows app."""
        if self.vault.get_secret(KEY_LAUNCH_PERMISSIONS_PROMPTED):
            return
        accent = self._accent()
        modal = tk.Toplevel(self.root)
        modal.title("Allow Hey Chatbot Permissions")
        modal.geometry("460x220")
        modal.configure(bg=SIDEBAR_BG)
        modal.transient(self.root)
        modal.grab_set()
        modal.resizable(False, False)

        tk.Label(
            modal,
            text="Allow App Permissions",
            font=("Segoe UI", 14, "bold"),
            bg=SIDEBAR_BG,
            fg=FG_PRIMARY,
        ).pack(anchor="w", padx=20, pady=(18, 6))
        acct_label = profile.email or profile.user_id
        tk.Label(
            modal,
            text=f"Hey Chatbot requests permission for Microphone (voice wake-word), Desktop Meeting Alarms, and Gmail & Google Calendar for {acct_label}.",
            font=("Segoe UI", 9),
            bg=SIDEBAR_BG,
            fg=FG_MUTED,
            wraplength=420,
            justify="left",
        ).pack(anchor="w", padx=20, pady=(0, 14))

        btn_bar = tk.Frame(modal, bg=SIDEBAR_BG)
        btn_bar.pack(fill="x", padx=20, pady=10)

        def _skip() -> None:
            self.vault.set_secret(KEY_LAUNCH_PERMISSIONS_PROMPTED, "skipped")
            modal.destroy()

        def _allow() -> None:
            if profile.email:
                self.vault.set_secret(KEY_USER_EMAIL, profile.email)
            self.vault.set_secret(KEY_LAUNCH_PERMISSIONS_PROMPTED, "granted")
            modal.destroy()

        tk.Button(
            btn_bar,
            text="Not Now",
            command=_skip,
            bg=CARD_BG,
            fg=FG_MUTED,
            relief="flat",
            padx=12,
            pady=7,
            font=("Segoe UI", 9),
        ).pack(side="left")

        tk.Button(
            btn_bar,
            text="Allow Permissions",
            command=_allow,
            bg=accent,
            fg="#05130D",
            relief="flat",
            padx=16,
            pady=7,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="right")

    def _open_add_trigger_popup(self, profile: UserProfile) -> None:
        """Popup asking 2 trigger options: (1) Continue with Link, or (2) App Triggering System."""
        accent = self._accent()
        modal = tk.Toplevel(self.root)
        modal.title("Add New Trigger")
        modal.geometry("540x480")
        modal.configure(bg=SIDEBAR_BG)
        modal.transient(self.root)
        modal.grab_set()

        container = tk.Frame(modal, bg=SIDEBAR_BG, padx=20, pady=18)
        container.pack(fill="both", expand=True)

        state: dict[str, Any] = {
            "mode": "CHOOSE",
            "apps": discover_installed_windows_apps(),
            "selected_app": None,
        }

        def _render_modal() -> None:
            for w in container.winfo_children():
                w.destroy()

            mode = state["mode"]
            if mode == "CHOOSE":
                tk.Label(
                    container,
                    text="Choose Trigger Option",
                    font=("Segoe UI", 15, "bold"),
                    bg=SIDEBAR_BG,
                    fg=FG_PRIMARY,
                ).pack(anchor="w", pady=(0, 6))
                tk.Label(
                    container,
                    text="Select whether you want to continue with a link or pick an installed application to trigger:",
                    font=("Segoe UI", 9),
                    bg=SIDEBAR_BG,
                    fg=FG_MUTED,
                    wraplength=490,
                    justify="left",
                ).pack(anchor="w", pady=(0, 14))

                c1 = tk.Frame(container, bg=CARD_BG, padx=16, pady=14, highlightbackground=accent, highlightthickness=1, cursor="hand2")
                c1.pack(fill="x", pady=6)
                tk.Label(c1, text="1. Continue with any Link", font=("Segoe UI", 11, "bold"), bg=CARD_BG, fg=accent).pack(anchor="w")
                tk.Label(
                    c1,
                    text="Enter a Google Meet, Zoom, Teams, coding, or HTTPS link to launch or ring a reminder.",
                    font=("Segoe UI", 9),
                    bg=CARD_BG,
                    fg=FG_PRIMARY,
                    wraplength=460,
                    justify="left",
                ).pack(anchor="w", pady=(4, 8))
                tk.Button(
                    c1,
                    text="Continue with Link ->",
                    command=lambda: (state.update({"mode": "LINK"}), _render_modal()),
                    bg=accent,
                    fg="#05130D",
                    relief="flat",
                    font=("Segoe UI", 9, "bold"),
                    padx=12,
                    pady=6,
                ).pack(anchor="e")

                c2 = tk.Frame(container, bg=CARD_BG, padx=16, pady=14, highlightbackground=ACCENT_BLUE, highlightthickness=1, cursor="hand2")
                c2.pack(fill="x", pady=6)
                tk.Label(c2, text="2. App Triggering System", font=("Segoe UI", 11, "bold"), bg=CARD_BG, fg=ACCENT_BLUE).pack(anchor="w")
                tk.Label(
                    c2,
                    text="Select an installed Windows app from your computer and choose what action to perform.",
                    font=("Segoe UI", 9),
                    bg=CARD_BG,
                    fg=FG_PRIMARY,
                    wraplength=460,
                    justify="left",
                ).pack(anchor="w", pady=(4, 8))
                tk.Button(
                    c2,
                    text="Select Installed App ->",
                    command=lambda: (state.update({"mode": "APP"}), _render_modal()),
                    bg=ACCENT_BLUE,
                    fg="#082F49",
                    relief="flat",
                    font=("Segoe UI", 9, "bold"),
                    padx=12,
                    pady=6,
                ).pack(anchor="e")

                tk.Button(
                    container,
                    text="Cancel",
                    command=modal.destroy,
                    bg=CARD_BG,
                    fg=FG_MUTED,
                    relief="flat",
                    padx=14,
                    pady=6,
                ).pack(anchor="w", pady=(14, 0))

            elif mode == "LINK":
                tk.Label(
                    container,
                    text="Option 1: Continue with a Link",
                    font=("Segoe UI", 14, "bold"),
                    bg=SIDEBAR_BG,
                    fg=accent,
                ).pack(anchor="w", pady=(0, 10))

                title_v = tk.StringVar()
                url_v = tk.StringVar(value="https://meet.google.com")
                action_v = tk.StringVar(value="OPEN_NOW")

                preset_row = tk.Frame(container, bg=SIDEBAR_BG)
                preset_row.pack(fill="x", pady=(0, 8))
                for p_lbl, p_url in [
                    ("Meet", "https://meet.google.com"),
                    ("Zoom", "https://zoom.us"),
                    ("Gmail", "https://mail.google.com/mail/u/0/#inbox"),
                    ("Calendar", "https://calendar.google.com"),
                    ("LeetCode", "https://leetcode.com"),
                ]:
                    tk.Button(
                        preset_row,
                        text=p_lbl,
                        command=lambda l=p_lbl, u=p_url: (url_v.set(u), title_v.set(title_v.get() or l)),
                        bg=CARD_BG,
                        fg=FG_PRIMARY,
                        relief="flat",
                        font=("Segoe UI", 8, "bold"),
                        padx=8,
                        pady=4,
                    ).pack(side="left", padx=(0, 4))

                tk.Label(container, text="Trigger Name:", bg=SIDEBAR_BG, fg=FG_MUTED, font=("Segoe UI", 8, "bold")).pack(anchor="w")
                tk.Entry(container, textvariable=title_v, bg=INPUT_BG, fg=FG_PRIMARY, relief="flat").pack(fill="x", ipady=5, pady=(2, 8))
                tk.Label(container, text="HTTPS Link (https://...):", bg=SIDEBAR_BG, fg=FG_MUTED, font=("Segoe UI", 8, "bold")).pack(anchor="w")
                tk.Entry(container, textvariable=url_v, bg=INPUT_BG, fg=FG_PRIMARY, relief="flat").pack(fill="x", ipady=5, pady=(2, 8))

                tk.Label(container, text="Trigger Action:", bg=SIDEBAR_BG, fg=FG_MUTED, font=("Segoe UI", 8, "bold")).pack(anchor="w")
                act_row = tk.Frame(container, bg=SIDEBAR_BG)
                act_row.pack(fill="x", pady=(4, 12))
                for a_val, a_lbl in [
                    ("OPEN_NOW", "Open Link"),
                    ("OPEN_WITH_ALARM", "Open + Alarm"),
                    ("VOICE_ANNOUNCE", "Open + Speak"),
                ]:
                    tk.Radiobutton(
                        act_row,
                        text=a_lbl,
                        variable=action_v,
                        value=a_val,
                        bg=SIDEBAR_BG,
                        fg=FG_PRIMARY,
                        selectcolor=INPUT_BG,
                    ).pack(side="left", padx=(0, 10))

                def _save_link() -> None:
                    try:
                        self.triggers_store.add_link_trigger(
                            user_id=profile.user_id,
                            title=title_v.get(),
                            url=url_v.get(),
                            action_mode=action_v.get(),
                        )
                        modal.destroy()
                        self._render()
                    except Exception as exc:
                        messagebox.showerror("Invalid Link", str(exc))

                b_row = tk.Frame(container, bg=SIDEBAR_BG)
                b_row.pack(fill="x", pady=(10, 0))
                tk.Button(b_row, text="<- Back", command=lambda: (state.update({"mode": "CHOOSE"}), _render_modal()), bg=CARD_BG, fg=FG_PRIMARY, relief="flat", padx=12, pady=6).pack(side="left")
                tk.Button(b_row, text="Save Link Trigger", command=_save_link, bg=accent, fg="#05130D", relief="flat", font=("Segoe UI", 9, "bold"), padx=14, pady=6).pack(side="right")

            elif mode == "APP":
                tk.Label(
                    container,
                    text="Option 2: App Triggering System",
                    font=("Segoe UI", 14, "bold"),
                    bg=SIDEBAR_BG,
                    fg=ACCENT_BLUE,
                ).pack(anchor="w", pady=(0, 8))

                search_v = tk.StringVar()
                title_v = tk.StringVar()
                phrase_v = tk.StringVar()
                action_v = tk.StringVar(value="OPEN_NOW")

                top_s = tk.Frame(container, bg=SIDEBAR_BG)
                top_s.pack(fill="x", pady=(0, 6))
                tk.Entry(top_s, textvariable=search_v, bg=INPUT_BG, fg=FG_PRIMARY, relief="flat").pack(side="left", fill="x", expand=True, ipady=5, padx=(0, 6))

                listbox = tk.Listbox(container, height=7, bg=INPUT_BG, fg=FG_PRIMARY, selectbackground=accent, selectforeground="#05130D", relief="flat")
                listbox.pack(fill="x", pady=(0, 8))

                filtered_apps: list[dict[str, str]] = []

                def _refresh_list(*_args: object) -> None:
                    q = search_v.get().strip().lower()
                    filtered_apps.clear()
                    listbox.delete(0, tk.END)
                    for item in state["apps"]:
                        if q and q not in item["appName"].lower():
                            continue
                        filtered_apps.append(item)
                        listbox.insert(tk.END, item["appName"])

                def _on_select(_event: object = None) -> None:
                    sel = listbox.curselection()
                    if sel and 0 <= sel[0] < len(filtered_apps):
                        chosen = filtered_apps[sel[0]]
                        state["selected_app"] = chosen
                        if not title_v.get().strip():
                            title_v.set(chosen["appName"])

                def _browse_exe() -> None:
                    picked = filedialog.askopenfilename(
                        title="Select Windows Application (.exe / .lnk)",
                        filetypes=[("Applications", "*.exe *.lnk"), ("All files", "*.*")],
                    )
                    if picked:
                        chosen = {"appName": Path(picked).stem, "appTarget": picked}
                        state["apps"].insert(0, chosen)
                        state["selected_app"] = chosen
                        title_v.set(chosen["appName"])
                        _refresh_list()
                        listbox.selection_set(0)

                tk.Button(top_s, text="Browse .exe", command=_browse_exe, bg=CARD_BG, fg=FG_PRIMARY, relief="flat", padx=10, pady=5).pack(side="left")
                search_v.trace_add("write", _refresh_list)
                listbox.bind("<<ListboxSelect>>", _on_select)
                _refresh_list()

                tk.Label(container, text="Trigger Name:", bg=SIDEBAR_BG, fg=FG_MUTED, font=("Segoe UI", 8, "bold")).pack(anchor="w")
                tk.Entry(container, textvariable=title_v, bg=INPUT_BG, fg=FG_PRIMARY, relief="flat").pack(fill="x", ipady=4, pady=(2, 6))
                tk.Label(container, text="Voice Keyword (optional, e.g. 'open vscode'):", bg=SIDEBAR_BG, fg=FG_MUTED, font=("Segoe UI", 8, "bold")).pack(anchor="w")
                tk.Entry(container, textvariable=phrase_v, bg=INPUT_BG, fg=FG_PRIMARY, relief="flat").pack(fill="x", ipady=4, pady=(2, 6))

                act_row = tk.Frame(container, bg=SIDEBAR_BG)
                act_row.pack(fill="x", pady=(2, 8))
                for a_val, a_lbl in [
                    ("OPEN_NOW", "Launch App"),
                    ("OPEN_WITH_ALARM", "Launch + Alarm"),
                    ("VOICE_ANNOUNCE", "Launch + Speak"),
                ]:
                    tk.Radiobutton(
                        act_row,
                        text=a_lbl,
                        variable=action_v,
                        value=a_val,
                        bg=SIDEBAR_BG,
                        fg=FG_PRIMARY,
                        selectcolor=INPUT_BG,
                    ).pack(side="left", padx=(0, 10))

                def _save_app() -> None:
                    app = state.get("selected_app")
                    if not app:
                        messagebox.showwarning("Select App", "Pick an app from the list or browse an .exe first.")
                        return
                    try:
                        self.triggers_store.add_app_trigger(
                            user_id=profile.user_id,
                            title=title_v.get() or app["appName"],
                            app_name=app["appName"],
                            app_target=app["appTarget"],
                            action_mode=action_v.get(),
                            trigger_phrase=phrase_v.get(),
                        )
                        modal.destroy()
                        self._render()
                    except Exception as exc:
                        messagebox.showerror("Save Trigger", str(exc))

                b_row = tk.Frame(container, bg=SIDEBAR_BG)
                b_row.pack(fill="x", pady=(6, 0))
                tk.Button(b_row, text="<- Back", command=lambda: (state.update({"mode": "CHOOSE"}), _render_modal()), bg=CARD_BG, fg=FG_PRIMARY, relief="flat", padx=12, pady=6).pack(side="left")
                tk.Button(b_row, text="Save App Trigger", command=_save_app, bg=ACCENT_BLUE, fg="#082F49", relief="flat", font=("Segoe UI", 9, "bold"), padx=14, pady=6).pack(side="right")

        _render_modal()

    def run(self) -> None:
        self._render()
        self.root.mainloop()

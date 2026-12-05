"""Authentication & profile client for Hey Chatbot laptop app.

Talks to AWS HTTP API /auth/* endpoints when configured, with a salted
PBKDF2-SHA256 local SQLite fallback so users can also create accounts, log in,
reset passwords, update profiles, and log out cleanly offline.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
import webbrowser
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Callable, Iterator
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlparse
from urllib.request import Request, urlopen

from security.vault import (
    KEY_HTTP_API_URL,
    KEY_SESSION_TOKEN,
    KEY_USER_EMAIL,
    KEY_USER_ID,
    KEY_WEBSOCKET_URL,
    SecretVault,
)

DEFAULT_RENDER_HTTP_URL = "https://hey-chatbot-backend.onrender.com"
DEFAULT_RENDER_WS_URL = "wss://hey-chatbot-backend.onrender.com/ws"
OFFLINE_GUIDE_MESSAGE = "Connect your network. I'm offline, so I am not able to tell you right now."
DEFAULT_WAKE_PHRASE = "Hey Chatbot"
DEFAULT_WAKE_REPLY = "Hey! I am Hey Chatbot, right here and listening. Tell me what you need."

DESKTOP_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_AUTH_DB = DESKTOP_ROOT / "data" / "local_accounts.db"
DEFAULT_WAKE_SETTINGS_FILE = DESKTOP_ROOT / "data" / "wake_settings.json"

_RE_USER_ID = re.compile(r"^[a-zA-Z0-9_.-]{3,32}$")
_RE_EMAIL = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
_PBKDF2_ITERS = 300_000


@dataclass
class UserProfile:
    user_id: str
    email: str
    display_name: str
    active_profile: str = "Internship & Placement"
    alarm_lead_minutes: int = 1
    auto_open_meeting_link: bool = True
    auth_provider: str = "password"
    accent_color_hex: str = "#10B981"
    avatar_path: str = ""
    mail_calendar_mode: str = "permissions"


class AuthClient:
    """Manages user signup, login, Google continuation, password reset, profile, and logout."""

    def __init__(
        self,
        vault: SecretVault,
        db_path: Path = DEFAULT_AUTH_DB,
        default_http_url: str | None = None,
    ) -> None:
        self.vault = vault
        self.db_path = db_path
        if default_http_url is not None:
            self._default_http_url: str | None = default_http_url
        elif not getattr(self.vault, "allow_non_windows_backend", False):
            self._default_http_url = DEFAULT_RENDER_HTTP_URL
        else:
            self._default_http_url = None
        self._init_local_db()

    @contextlib.contextmanager
    def _connect_db(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_local_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect_db() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY,
                    email TEXT UNIQUE NOT NULL,
                    display_name TEXT NOT NULL,
                    password_hash TEXT,
                    auth_provider TEXT NOT NULL,
                    active_profile TEXT NOT NULL,
                    alarm_lead_minutes INTEGER NOT NULL DEFAULT 1,
                    auto_open_meeting_link INTEGER NOT NULL DEFAULT 1,
                    accent_color_hex TEXT NOT NULL DEFAULT '#10B981',
                    avatar_path TEXT NOT NULL DEFAULT '',
                    mail_calendar_mode TEXT NOT NULL DEFAULT 'permissions',
                    reset_code_hash TEXT,
                    reset_expires_at INTEGER DEFAULT 0
                )
                """
            )
            # Safe schema migration for existing local DBs
            cols = {
                row[1]
                for row in conn.execute("PRAGMA table_info(users)").fetchall()
            }
            if "accent_color_hex" not in cols:
                conn.execute("ALTER TABLE users ADD COLUMN accent_color_hex TEXT NOT NULL DEFAULT '#10B981'")
            if "avatar_path" not in cols:
                conn.execute("ALTER TABLE users ADD COLUMN avatar_path TEXT NOT NULL DEFAULT ''")
            if "mail_calendar_mode" not in cols:
                conn.execute("ALTER TABLE users ADD COLUMN mail_calendar_mode TEXT NOT NULL DEFAULT 'permissions'")
            conn.commit()

    def _http_base_url(self) -> str | None:
        val = (self.vault.get_secret(KEY_HTTP_API_URL) or self._default_http_url or "").strip().rstrip("/")
        return val if val.startswith("https://") else None

    def _http_json(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        bearer_token: str | None = None,
    ) -> dict[str, Any]:
        base = self._http_base_url()
        if not base:
            raise RuntimeError("HTTP API URL not configured")
        headers = {"Content-Type": "application/json"}
        if bearer_token:
            headers["Authorization"] = f"Bearer {bearer_token}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = Request(f"{base}{path}", data=data, headers=headers, method=method)
        try:
            with urlopen(req, timeout=12) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(err_body)
                err_msg = parsed.get("error") or parsed.get("detail") or err_body
            except json.JSONDecodeError:
                err_msg = err_body
            raise ValueError(str(err_msg)) from exc
        except URLError as exc:
            raise RuntimeError(f"Network error: {exc.reason}") from exc

    @staticmethod
    def _hash_pw(password: str) -> str:
        salt = os.urandom(16)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERS)
        return f"pbkdf2_sha256${_PBKDF2_ITERS}${salt.hex()}${digest.hex()}"

    @staticmethod
    def _verify_pw(password: str, stored: str) -> bool:
        try:
            scheme, iters_s, salt_hex, hash_hex = stored.split("$", 3)
            if scheme != "pbkdf2_sha256":
                return False
            actual = hashlib.pbkdf2_hmac(
                "sha256",
                password.encode("utf-8"),
                bytes.fromhex(salt_hex),
                int(iters_s),
            )
            return hmac.compare_digest(actual, bytes.fromhex(hash_hex))
        except ValueError:
            return False

    @staticmethod
    def _profile_from_api_dict(p: dict[str, Any]) -> UserProfile:
        return UserProfile(
            user_id=p["userId"],
            email=p["email"],
            display_name=p["displayName"],
            active_profile=p["activeProfile"],
            alarm_lead_minutes=int(p["alarmLeadMinutes"]),
            auto_open_meeting_link=bool(p["autoOpenMeetingLink"]),
            auth_provider=p.get("authProvider", "password"),
            accent_color_hex=p.get("accentColorHex", "#10B981"),
            mail_calendar_mode=p.get("mailCalendarMode", "permissions"),
        )

    def _store_session(self, profile: UserProfile, session_token: str) -> None:
        self.vault.set_secret(KEY_USER_ID, profile.user_id)
        self.vault.set_secret(KEY_USER_EMAIL, profile.email)
        self.vault.set_secret(KEY_SESSION_TOKEN, session_token)
        if not self.vault.get_secret(KEY_WEBSOCKET_URL):
            self.vault.set_secret(KEY_WEBSOCKET_URL, DEFAULT_RENDER_WS_URL)
        # Also keep websocket auth token in sync so WebSocket $connect succeeds seamlessly
        if session_token:
            self.vault.set_websocket_auth_token(session_token)

    def current_session_profile(self) -> UserProfile | None:
        uid = self.vault.get_secret(KEY_USER_ID)
        token = self.vault.get_secret(KEY_SESSION_TOKEN)
        if not uid or not token:
            return None
        if self._http_base_url() and token.startswith("local."):
            return None
        with self._connect_db() as conn:
            row = conn.execute(
                """
                SELECT user_id, email, display_name, active_profile,
                       alarm_lead_minutes, auto_open_meeting_link, auth_provider,
                       accent_color_hex, avatar_path, mail_calendar_mode
                FROM users WHERE user_id = ?
                """,
                (uid,),
            ).fetchone()
        if row:
            return UserProfile(
                user_id=row[0],
                email=row[1],
                display_name=row[2],
                active_profile=row[3],
                alarm_lead_minutes=int(row[4]),
                auto_open_meeting_link=bool(row[5]),
                auth_provider=row[6],
                accent_color_hex=row[7] or "#10B981",
                avatar_path=row[8] or "",
                mail_calendar_mode=row[9] or "permissions",
            )
        email = self.vault.get_secret(KEY_USER_EMAIL) or ""
        return UserProfile(user_id=uid, email=email, display_name=uid)

    def signup(self, user_id: str, email: str, password: str, display_name: str = "") -> UserProfile:
        clean_uid = user_id.strip()
        clean_email = email.strip().lower()
        clean_name = (display_name or clean_uid).strip()[:60]
        if not _RE_USER_ID.match(clean_uid):
            raise ValueError("User ID must be 3-32 characters (letters, digits, _ . -).")
        if not _RE_EMAIL.match(clean_email):
            raise ValueError("Please enter a valid email address.")
        if len(password) < 8:
            raise ValueError("Password must be at least 8 characters.")

        if self._http_base_url():
            res = self._http_json(
                "POST",
                "/auth/signup",
                {
                    "userId": clean_uid,
                    "email": clean_email,
                    "password": password,
                    "displayName": clean_name,
                },
            )
            profile = self._profile_from_api_dict(res["profile"])
            self._upsert_local_profile(profile, self._hash_pw(password))
            self._store_session(profile, res["sessionToken"])
            return profile

        with self._connect_db() as conn:
            exists = conn.execute(
                "SELECT 1 FROM users WHERE user_id = ? OR email = ?",
                (clean_uid, clean_email),
            ).fetchone()
            if exists:
                raise ValueError("User ID or email is already registered.")
            profile = UserProfile(
                user_id=clean_uid,
                email=clean_email,
                display_name=clean_name,
                auth_provider="password",
            )
            self._upsert_local_profile(profile, self._hash_pw(password), conn=conn)
            conn.commit()
        self._store_session(profile, f"local.{secrets.token_urlsafe(24)}")
        return profile

    def login(self, identifier: str, password: str) -> UserProfile:
        ident = identifier.strip()
        if not ident or not password:
            raise ValueError("Email/User ID and password are required.")

        if self._http_base_url():
            res = self._http_json("POST", "/auth/login", {"identifier": ident, "password": password})
            profile = self._profile_from_api_dict(res["profile"])
            self._upsert_local_profile(profile, self._hash_pw(password))
            self._store_session(profile, res["sessionToken"])
            return profile

        with self._connect_db() as conn:
            row = conn.execute(
                """
                SELECT user_id, email, display_name, password_hash, active_profile,
                       alarm_lead_minutes, auto_open_meeting_link, auth_provider,
                       accent_color_hex, avatar_path, mail_calendar_mode
                FROM users WHERE user_id = ? OR email = ?
                """,
                (ident, ident.lower()),
            ).fetchone()
        if not row or not row[3] or not self._verify_pw(password, row[3]):
            raise ValueError("Invalid User ID/email or password.")

        profile = UserProfile(
            user_id=row[0],
            email=row[1],
            display_name=row[2],
            active_profile=row[4],
            alarm_lead_minutes=int(row[5]),
            auto_open_meeting_link=bool(row[6]),
            auth_provider=row[7],
            accent_color_hex=row[8] or "#10B981",
            avatar_path=row[9] or "",
            mail_calendar_mode=row[10] or "permissions",
        )
        self._store_session(profile, f"local.{secrets.token_urlsafe(24)}")
        return profile

    def exchange_google_code(self, code: str) -> UserProfile:
        """Redeem a single-use /auth/google/callback exchange code for a signed Render session."""
        clean_code = code.strip()
        if not clean_code:
            raise ValueError("Missing Google sign-in exchange code.")
        res = self._http_json("POST", "/auth/google/exchange", {"code": clean_code})
        profile = self._profile_from_api_dict(res["profile"])
        self._upsert_local_profile(profile, None)
        self._store_session(profile, res["sessionToken"])
        return profile

    def login_with_google_browser(
        self,
        timeout_seconds: int = 180,
        include_permissions: bool = False,
        on_status: Callable[[str], None] | None = None,
    ) -> UserProfile:
        """Open Google Sign-In in the system browser via Render OAuth broker and return UserProfile."""
        base = self._http_base_url()
        if not base:
            raise RuntimeError("Render backend URL is not configured.")

        cfg = self._http_json("GET", "/auth/google/config")
        if not cfg.get("webFlowReady"):
            raise ValueError(
                str(
                    cfg.get("missingReason")
                    or "Google OAuth is not configured on Render (missing client_secret in GOOGLE_OAUTH_CLIENT)."
                )
            )

        captured: dict[str, str | None] = {"code": None, "error": None}

        class _CallbackHandler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                if parsed.path != "/callback":
                    self.send_response(404)
                    self.end_headers()
                    return
                qs = parse_qs(parsed.query)
                captured["code"] = (qs.get("code") or [None])[0]
                captured["error"] = (qs.get("error") or [None])[0]
                ok = bool(captured["code"]) and not captured["error"]
                body = (
                    "<!doctype html><html><body style='font-family:Segoe UI,sans-serif;background:#0f172a;color:#f8fafc;padding:32px;text-align:center'>"
                    f"<h2>{'Google Sign-In Complete' if ok else 'Google Sign-In Failed'}</h2>"
                    "<p>You can close this browser tab and return to the Hey Chatbot Windows app.</p>"
                    "</body></html>"
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: object) -> None:
                return

        class _ReusableLoopbackServer(HTTPServer):
            allow_reuse_address = True

        server = _ReusableLoopbackServer(("127.0.0.1", 0), _CallbackHandler)
        server.timeout = 1.0
        port = int(server.server_address[1])
        callback_uri = f"http://127.0.0.1:{port}/callback"
        start_url = (
            f"{base}/auth/google/start?platform=desktop&redirect_uri={quote(callback_uri, safe='')}"
        )
        if include_permissions:
            start_url += "&include_permissions=true"

        if on_status:
            on_status("Opening Google Sign-In in your browser...")
        webbrowser.open(start_url)

        deadline = time.monotonic() + max(30, timeout_seconds)
        try:
            while time.monotonic() < deadline:
                server.handle_request()
                if captured["code"] or captured["error"]:
                    break
        finally:
            server.server_close()

        if captured["error"]:
            raise ValueError(str(captured["error"]))
        if not captured["code"]:
            raise TimeoutError("Timed out waiting for Google Sign-In in your browser.")
        if on_status:
            on_status("Verifying Google session with Render...")
        return self.exchange_google_code(str(captured["code"]))

    def continue_with_google(
        self,
        email: str,
        display_name: str = "",
        id_token_str: str = "",
    ) -> UserProfile:
        """Sign in or register seamlessly via Google OAuth ID token."""
        if self._http_base_url() and not id_token_str:
            raise ValueError("Google Sign-In must be completed via browser OAuth or verified ID token.")
        clean_email = email.strip().lower()
        if not _RE_EMAIL.match(clean_email):
            raise ValueError("Valid Google email is required.")

        if self._http_base_url() and id_token_str:
            res = self._http_json("POST", "/auth/google", {"idToken": id_token_str})
            profile = self._profile_from_api_dict(res["profile"])
            self._upsert_local_profile(profile, None)
            self._store_session(profile, res["sessionToken"])
            return profile

        with self._connect_db() as conn:
            row = conn.execute(
                """
                SELECT user_id, email, display_name, active_profile,
                       alarm_lead_minutes, auto_open_meeting_link,
                       accent_color_hex, avatar_path, mail_calendar_mode
                FROM users WHERE email = ?
                """,
                (clean_email,),
            ).fetchone()
            if row:
                profile = UserProfile(
                    user_id=row[0],
                    email=row[1],
                    display_name=row[2],
                    active_profile=row[3],
                    alarm_lead_minutes=int(row[4]),
                    auto_open_meeting_link=bool(row[5]),
                    auth_provider="google",
                    accent_color_hex=row[6] or "#10B981",
                    avatar_path=row[7] or "",
                    mail_calendar_mode=row[8] or "permissions",
                )
            else:
                base_id = re.sub(r"[^a-zA-Z0-9_.-]", "_", clean_email.split("@", 1)[0])[:24] or "user"
                profile = UserProfile(
                    user_id=f"{base_id}_{secrets.token_hex(2)}",
                    email=clean_email,
                    display_name=(display_name or clean_email.split("@", 1)[0])[:60],
                    auth_provider="google",
                )
                self._upsert_local_profile(profile, None, conn=conn)
                conn.commit()

        self._store_session(profile, f"local.{secrets.token_urlsafe(24)}")
        return profile

    def request_password_reset(self, email: str) -> str | None:
        """Issue a 15-minute reset code (returns code only in offline local mode)."""
        clean_email = email.strip().lower()
        if not _RE_EMAIL.match(clean_email):
            raise ValueError("Valid email address is required.")

        if self._http_base_url():
            self._http_json("POST", "/auth/reset-password/request", {"email": clean_email})
            return None

        code = f"{secrets.randbelow(900000) + 100000}"
        code_hash = hashlib.sha256(code.encode("utf-8")).hexdigest()
        expires = int(time.time()) + 900
        with self._connect_db() as conn:
            cur = conn.execute(
                "UPDATE users SET reset_code_hash = ?, reset_expires_at = ? WHERE email = ?",
                (code_hash, expires, clean_email),
            )
            conn.commit()
            if cur.rowcount == 0:
                raise ValueError("No local account found with that email.")
        return code

    def confirm_password_reset(self, email: str, code: str, new_password: str) -> None:
        clean_email = email.strip().lower()
        if len(new_password) < 8:
            raise ValueError("New password must be at least 8 characters.")

        if self._http_base_url():
            self._http_json(
                "POST",
                "/auth/reset-password/confirm",
                {"email": clean_email, "code": code.strip(), "newPassword": new_password},
            )
            return

        provided_hash = hashlib.sha256(code.strip().encode("utf-8")).hexdigest()
        now = int(time.time())
        with self._connect_db() as conn:
            row = conn.execute(
                "SELECT reset_code_hash, reset_expires_at FROM users WHERE email = ?",
                (clean_email,),
            ).fetchone()
            if not row or not row[0] or int(row[1]) < now or not hmac.compare_digest(provided_hash, row[0]):
                raise ValueError("Invalid or expired reset code.")
            conn.execute(
                """
                UPDATE users
                SET password_hash = ?, reset_code_hash = NULL, reset_expires_at = 0
                WHERE email = ?
                """,
                (self._hash_pw(new_password), clean_email),
            )
            conn.commit()

    def update_profile(self, profile: UserProfile) -> UserProfile:
        if self._http_base_url():
            token = self.vault.get_secret(KEY_SESSION_TOKEN)
            if token:
                res = self._http_json(
                    "PUT",
                    "/auth/profile",
                    {
                        "displayName": profile.display_name,
                        "activeProfile": profile.active_profile,
                        "alarmLeadMinutes": profile.alarm_lead_minutes,
                        "autoOpenMeetingLink": profile.auto_open_meeting_link,
                        "accentColorHex": profile.accent_color_hex,
                        "mailCalendarMode": profile.mail_calendar_mode,
                    },
                    bearer_token=token,
                )
                p = res["profile"]
                profile = UserProfile(
                    user_id=p["userId"],
                    email=p["email"],
                    display_name=p["displayName"],
                    active_profile=p["activeProfile"],
                    alarm_lead_minutes=int(p["alarmLeadMinutes"]),
                    auto_open_meeting_link=bool(p["autoOpenMeetingLink"]),
                    auth_provider=p.get("authProvider", profile.auth_provider),
                    accent_color_hex=p.get("accentColorHex", profile.accent_color_hex),
                    avatar_path=profile.avatar_path,
                    mail_calendar_mode=p.get("mailCalendarMode", profile.mail_calendar_mode),
                )

        with self._connect_db() as conn:
            self._upsert_local_profile(profile, None, conn=conn, preserve_password=True)
            conn.commit()
        return profile

    def verify_session(self) -> UserProfile | None:
        """Verify stored session token against Render /auth/profile and revoke if invalid."""
        profile = self.current_session_profile()
        if profile is None:
            return None
        base = self._http_base_url()
        if not base:
            return profile
        token = self.vault.get_secret(KEY_SESSION_TOKEN) or ""
        if not token or token.startswith("local."):
            self.logout()
            return None
        try:
            res = self._http_json("GET", "/auth/profile", bearer_token=token)
            updated = self._profile_from_api_dict(res["profile"])
            updated.avatar_path = profile.avatar_path
            self._upsert_local_profile(updated, None, preserve_password=True)
            return updated
        except ValueError as exc:
            msg = str(exc).lower()
            if "unauthorized" in msg or "forbidden" in msg or "invalid" in msg or "expired" in msg:
                self.logout()
                return None
            return profile
        except Exception:
            return profile

    def change_password(self, current_password: str, new_password: str) -> None:
        """Set or update the signed-in user's account password on Render."""
        if len(new_password) < 8:
            raise ValueError("New password must be at least 8 characters.")
        token = self.vault.get_secret(KEY_SESSION_TOKEN) or ""
        if self._http_base_url():
            if not token or token.startswith("local."):
                raise ValueError("Please sign in first.")
            self._http_json(
                "POST",
                "/auth/change-password",
                {"currentPassword": current_password, "newPassword": new_password},
                bearer_token=token,
            )

    def logout(self) -> None:
        self.vault.clear_session()

    def get_wake_settings(self) -> dict[str, Any]:
        """Return saved custom wake phrase, spoken reply, and single-turn hands-free toggle."""
        defaults: dict[str, Any] = {
            "wakePhrase": DEFAULT_WAKE_PHRASE,
            "wakeReply": DEFAULT_WAKE_REPLY,
            "autoWakeListen": True,
        }
        try:
            if DEFAULT_WAKE_SETTINGS_FILE.is_file():
                parsed = json.loads(DEFAULT_WAKE_SETTINGS_FILE.read_text(encoding="utf-8"))
                if isinstance(parsed, dict):
                    return {
                        "wakePhrase": str(parsed.get("wakePhrase") or DEFAULT_WAKE_PHRASE).strip() or DEFAULT_WAKE_PHRASE,
                        "wakeReply": str(parsed.get("wakeReply") or DEFAULT_WAKE_REPLY).strip() or DEFAULT_WAKE_REPLY,
                        "autoWakeListen": bool(parsed.get("autoWakeListen", True)),
                    }
        except Exception:
            pass
        return defaults

    def save_wake_settings(self, wake_phrase: str, wake_reply: str, auto_wake_listen: bool = True) -> dict[str, Any]:
        payload = {
            "wakePhrase": (wake_phrase or "").strip() or DEFAULT_WAKE_PHRASE,
            "wakeReply": (wake_reply or "").strip() or DEFAULT_WAKE_REPLY,
            "autoWakeListen": bool(auto_wake_listen),
        }
        DEFAULT_WAKE_SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        DEFAULT_WAKE_SETTINGS_FILE.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return payload

    def ask_ai_chat(self, prompt: str, local_context: str = "") -> dict[str, Any]:
        """Stateless AI inference (never persists chat history on Render)."""
        clean_prompt = prompt.strip()
        wake_cfg = self.get_wake_settings()
        norm_q = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", clean_prompt.lower())).strip()
        norm_custom = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", wake_cfg["wakePhrase"].lower())).strip()
        if (
            re.fullmatch(r"(?i)^\s*(?:hi|hello|hey)?[\s,]*hey\s+chat\s*bot[!.,?\s]*$", clean_prompt)
            or norm_q in {norm_custom, norm_custom.replace(" ", ""), "heychatbot"}
        ):
            return {
                "reply": wake_cfg["wakeReply"],
                "actions": [
                    {"type": "save_discussion", "label": "Save Note Locally", "target": ""},
                    {"type": "schedule_test_alarm", "label": "Ring Wakeup Alarm (5s)", "target": "5"},
                ],
                "source": "wake-greeting",
            }
        base = self._http_base_url()
        if not base:
            return {
                "reply": "Saved your message locally on your device and triggered local checks.",
                "actions": [{"type": "save_discussion", "label": "Save Note Locally", "target": clean_prompt[:120]}],
                "source": "offline-local",
            }
        token = self.vault.get_secret(KEY_SESSION_TOKEN) or ""
        if not token or token.startswith("local."):
            return {
                "reply": "Please sign in with your account password or Google Sign-In to query cloud AI.",
                "actions": [{"type": "save_discussion", "label": "Save Note Locally", "target": clean_prompt[:120]}],
                "source": "auth-required",
            }
        try:
            return self._http_json(
                "POST",
                "/ai/chat",
                {"prompt": clean_prompt, "localContext": local_context[:2000]},
                bearer_token=token,
            )
        except RuntimeError:
            return {
                "offline": True,
                "reply": OFFLINE_GUIDE_MESSAGE,
                "actions": [],
                "source": "offline",
            }
        except Exception:
            return {
                "reply": "Hey Chatbot prepared local triggers on your laptop (saved locally).",
                "actions": [{"type": "save_discussion", "label": "Save Note Locally", "target": clean_prompt[:120]}],
                "source": "fallback-local",
            }

    def analyze_screen_guidance(self, image_b64: str, question: str) -> dict[str, Any]:
        """Send an in-memory screen capture to Render AI to get spoken step-by-step guidance."""
        base = self._http_base_url()
        token = self.vault.get_secret(KEY_SESSION_TOKEN) or ""
        if not base or not token or token.startswith("local."):
            return {
                "offline": True,
                "summary": "Please sign in with your account password or Google Sign-In to enable screen guidance.",
                "trustedLinks": [],
            }
        try:
            return self._http_json(
                "POST",
                "/ai/analyze-screen",
                {"imageBase64": image_b64, "question": question},
                bearer_token=token,
            )
        except RuntimeError:
            return {
                "offline": True,
                "summary": OFFLINE_GUIDE_MESSAGE,
                "trustedLinks": [],
            }
        except Exception as exc:
            return {
                "offline": False,
                "summary": f"Unable to observe screen right now: {exc}",
                "trustedLinks": [],
            }

    def _upsert_local_profile(
        self,
        profile: UserProfile,
        password_hash: str | None,
        conn: sqlite3.Connection | None = None,
        preserve_password: bool = False,
    ) -> None:
        own_conn = conn is None
        db = conn or sqlite3.connect(self.db_path)
        try:
            if preserve_password:
                existing = db.execute(
                    "SELECT password_hash FROM users WHERE user_id = ?",
                    (profile.user_id,),
                ).fetchone()
                if existing:
                    password_hash = existing[0]
            db.execute(
                """
                INSERT INTO users (
                    user_id, email, display_name, password_hash, auth_provider,
                    active_profile, alarm_lead_minutes, auto_open_meeting_link,
                    accent_color_hex, avatar_path, mail_calendar_mode
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    display_name = excluded.display_name,
                    active_profile = excluded.active_profile,
                    alarm_lead_minutes = excluded.alarm_lead_minutes,
                    auto_open_meeting_link = excluded.auto_open_meeting_link,
                    accent_color_hex = excluded.accent_color_hex,
                    avatar_path = excluded.avatar_path,
                    mail_calendar_mode = excluded.mail_calendar_mode
                """,
                (
                    profile.user_id,
                    profile.email,
                    profile.display_name,
                    password_hash,
                    profile.auth_provider,
                    profile.active_profile,
                    profile.alarm_lead_minutes,
                    1 if profile.auto_open_meeting_link else 0,
                    profile.accent_color_hex,
                    profile.avatar_path,
                    profile.mail_calendar_mode,
                ),
            )
            if own_conn:
                db.commit()
        finally:
            if own_conn:
                db.close()

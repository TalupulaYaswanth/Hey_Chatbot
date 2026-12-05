"""Shared security, token, redaction, and URL allowlist utilities for Render."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import time
from typing import Any
from urllib.parse import urlparse

_PBKDF2_ITERATIONS = 300_000
_SESSION_TTL_SECONDS = 30 * 86_400
_MAX_CLOCK_SKEW_SECONDS = 60

_ALLOWED_MEETING_HOSTS = (
    "meet.google.com",
    "zoom.us",
    "teams.microsoft.com",
    "mail.google.com",
    "calendar.google.com",
    "codeforces.com",
    "leetcode.com",
)

_RE_OTP = re.compile(
    r"(?i)\b(?:otp|one[- ]?time[- ]?pass(?:code|word)?|verification\s+code|security\s+code|auth(?:entication)?\s+code|pin)\b"
    r"[\s:is#-]*\b\d{4,8}\b"
)
_RE_STANDALONE_OTP = re.compile(r"(?i)\b(\d{4,8})\b(?=\s+(?:is\s+your|as\s+your|otp|verification|code)\b)")
_RE_SECRET_ASSIGN = re.compile(
    r"(?i)\b(?:password|passwd|pwd|passcode|secret(?:\s+key)?|api[-_ ]?key|access[-_ ]?token)\b"
    r"[\s:=]+[\"']?[^\s\"']{4,}[\"']?"
)
_RE_BANK_CONTEXT = re.compile(
    r"(?i)\b(?:a/c|acct|account(?:\s+no\.?|\s+number)?|routing|iban|card(?:\s+no\.?|\s+number)?)\b"
    r"[\s:#=-]*(?:\d[ -]?){6,19}\d\b"
)
_RE_LONG_DIGITS = re.compile(r"\b(?:\d[ -]?){9,19}\d\b")


def get_signing_key() -> bytes:
    """Resolve the HMAC signing key from WEBSOCKET_AUTH_TOKEN env var."""
    raw = os.environ.get("WEBSOCKET_AUTH_TOKEN", "").strip()
    if not raw:
        raise ValueError("WEBSOCKET_AUTH_TOKEN environment variable is required")
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            raw = str(parsed.get("signing_key") or parsed.get("token") or raw)
    except json.JSONDecodeError:
        pass
    return raw.encode("utf-8")


def get_gemini_api_key() -> str:
    """Resolve GEMINI_API_KEY from environment without exposing it to clients."""
    raw = os.environ.get("GEMINI_API_KEY", "").strip()
    if not raw:
        raise ValueError("GEMINI_API_KEY is not configured on Render")
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            raw = str(parsed.get("api_key") or parsed.get("GEMINI_API_KEY") or raw)
    except json.JSONDecodeError:
        pass
    return raw.strip()


def _unwrap_oauth_json(raw: str, prefer_web: bool = False) -> dict[str, Any] | None:
    cleaned = raw.strip()
    if not cleaned:
        return None
    if (cleaned.startswith('"') and cleaned.endswith('"')) or (
        cleaned.startswith("'") and cleaned.endswith("'")
    ):
        inner = cleaned[1:-1].strip()
        if inner.startswith("{") or "\\\"" in inner:
            cleaned = inner.replace('\\"', '"') if '\\"' in inner and not inner.startswith('{"') else inner
    if not cleaned.startswith("{"):
        parts = [p.strip() for p in cleaned.split(",") if p.strip()]
        if not parts:
            return None
        return {"client_id": parts[0], "client_ids": parts, "_oauth_format": "client-id-list"}
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        return None
    if isinstance(parsed, str):
        try:
            parsed = json.loads(parsed)
        except json.JSONDecodeError:
            return None
    if not isinstance(parsed, dict):
        return None
    order = ("web", "installed", "android") if prefer_web else ("installed", "web", "android")
    for key in order:
        if isinstance(parsed.get(key), dict):
            return {
                **parsed[key],
                **{k: v for k, v in parsed.items() if k != key},
                "_oauth_format": f"{key}-nested",
            }
    return {**parsed, "_oauth_format": "flat-json"}


def get_google_oauth_config() -> dict[str, Any] | None:
    """Parse primary Google OAuth JSON from GOOGLE_OAUTH_CLIENT (or Desktop fallback)."""
    for env_name in ("GOOGLE_OAUTH_CLIENT", "GOOGLE_OAUTH_CLIENT_DESKTOP", "GOOGLE_OAUTH_CLIENT_MOBILE"):
        cfg = _unwrap_oauth_json(os.environ.get(env_name, ""), prefer_web=True)
        if cfg:
            return cfg
    return None


def get_google_oauth_web_client() -> dict[str, Any] | None:
    """Return client_id + client_secret for server-brokered Google OAuth code flow, if configured."""
    fallback_secret = (
        os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET", "").strip()
        or os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
    )
    fallback_id = (
        os.environ.get("GOOGLE_OAUTH_CLIENT_ID", "").strip()
        or os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    )
    for env_name in ("GOOGLE_OAUTH_CLIENT", "GOOGLE_OAUTH_CLIENT_DESKTOP", "GOOGLE_OAUTH_CLIENT_MOBILE"):
        cfg = _unwrap_oauth_json(os.environ.get(env_name, ""), prefer_web=True)
        if not cfg:
            continue
        cid = str(cfg.get("client_id") or fallback_id or "").strip()
        csecret = str(cfg.get("client_secret") or fallback_secret or "").strip()
        redirect_uris = [str(u).strip() for u in (cfg.get("redirect_uris") or []) if str(u).strip()]
        if cid and csecret:
            return {
                "client_id": cid,
                "client_secret": csecret,
                "env": env_name,
                "format": str(cfg.get("_oauth_format") or "json"),
                "redirect_uris": redirect_uris,
            }
    if fallback_id and fallback_secret:
        return {
            "client_id": fallback_id,
            "client_secret": fallback_secret,
            "env": "GOOGLE_CLIENT_ID/GOOGLE_CLIENT_SECRET",
            "format": "separate-env",
            "redirect_uris": [],
        }
    return None


def describe_google_oauth_status(redirect_uri: str) -> dict[str, Any]:
    """Return secret-free Google OAuth diagnostics for startup logs and /auth/google/config."""
    allowed_ids = get_allowed_google_client_ids()
    primary_cfg = _unwrap_oauth_json(os.environ.get("GOOGLE_OAUTH_CLIENT", ""), prefer_web=True)
    web_client = get_google_oauth_web_client()
    cid = web_client["client_id"] if web_client else (allowed_ids[0] if allowed_ids else "")
    masked_cid = f"{cid[:12]}...{cid[-20:]}" if len(cid) > 36 else ("set" if cid else "missing")
    declared_uris = list((web_client or {}).get("redirect_uris") or (primary_cfg or {}).get("redirect_uris") or [])
    return {
        "configured": len(allowed_ids) > 0,
        "webFlowReady": bool(web_client),
        "envSource": (web_client or {}).get("env") or ("GOOGLE_OAUTH_CLIENT" if primary_cfg else "missing"),
        "jsonFormat": (web_client or {}).get("format") or (primary_cfg or {}).get("_oauth_format") or "missing",
        "maskedClientId": masked_cid,
        "hasClientSecret": bool(web_client and web_client.get("client_secret")),
        "allowedClientCount": len(allowed_ids),
        "redirectUri": redirect_uri,
        "redirectUriInJson": redirect_uri in declared_uris if declared_uris else None,
    }


def issue_oauth_state(payload: dict[str, Any], ttl_seconds: int = 600) -> str:
    """Issue a short-lived HMAC-SHA256 signed OAuth CSRF/redirect state token."""
    now = int(time.time())
    body = {**payload, "iat": now, "exp": now + ttl_seconds}
    b64 = _b64url_encode(json.dumps(body, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    sig = hmac.new(get_signing_key(), b64.encode("ascii"), hashlib.sha256).digest()
    return f"{b64}.{_b64url_encode(sig)}"


def verify_oauth_state(state: str) -> dict[str, Any] | None:
    """Verify signed OAuth state token and enforce expiry."""
    segments = state.strip().split(".")
    if len(segments) != 2:
        return None
    b64, sig_b64 = segments
    try:
        expected = hmac.new(get_signing_key(), b64.encode("ascii"), hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _b64url_decode(sig_b64)):
            return None
        claims = json.loads(_b64url_decode(b64).decode("utf-8"))
    except Exception:
        return None
    if not isinstance(claims, dict):
        return None
    exp = claims.get("exp")
    if not isinstance(exp, (int, float)) or time.time() > float(exp) + _MAX_CLOCK_SKEW_SECONDS:
        return None
    return claims


def is_allowed_oauth_client_redirect(candidate: str) -> bool:
    """Allowlist post-OAuth client redirects (mobile custom scheme, desktop loopback, hosted web)."""
    url = candidate.strip()
    if not url:
        return False
    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    if scheme == "heychatbot" and host == "auth-callback":
        return True
    if scheme == "http" and host in ("127.0.0.1", "localhost"):
        return parsed.port is not None and 1024 <= int(parsed.port) <= 65535 and parsed.path == "/callback"
    if scheme == "https" and host in (
        "hey-chatbot-backend.onrender.com",
        "talupulayaswanth.github.io",
    ):
        return True
    return False


def get_allowed_google_client_ids() -> list[str]:
    """Return deduplicated client IDs across Web, Mobile, and Windows OAuth env vars."""
    ids: list[str] = []

    def _add(val: Any) -> None:
        s = str(val or "").strip()
        if s and s not in ids:
            ids.append(s)

    for env_name in ("GOOGLE_OAUTH_CLIENT", "GOOGLE_OAUTH_CLIENT_DESKTOP", "GOOGLE_OAUTH_CLIENT_MOBILE"):
        cfg = _unwrap_oauth_json(os.environ.get(env_name, ""))
        if not cfg:
            continue
        _add(cfg.get("client_id"))
        extra = cfg.get("client_ids")
        if isinstance(extra, list):
            for item in extra:
                _add(item)

    for part in os.environ.get("GOOGLE_ALLOWED_CLIENT_IDS", "").split(","):
        _add(part)

    return ids


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


def issue_signed_token(
    user_id: str,
    email: str = "",
    display_name: str = "",
    auth_provider: str = "",
    ttl_seconds: int = _SESSION_TTL_SECONDS,
) -> str:
    now = int(time.time())
    claims: dict[str, Any] = {"sub": user_id, "iat": now, "exp": now + ttl_seconds}
    if email:
        claims["email"] = email
    if display_name:
        claims["name"] = display_name[:60]
    if auth_provider:
        claims["provider"] = auth_provider[:24]
    payload_b64 = _b64url_encode(
        json.dumps(claims, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    sig = hmac.new(get_signing_key(), payload_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{payload_b64}.{_b64url_encode(sig)}"


def verify_bearer_token(token: str) -> dict[str, Any] | None:
    """Verify <base64url(payload)>.<base64url(hmac_sha256)> token claims."""
    segments = token.strip().split(".")
    if len(segments) != 2:
        return None
    payload_b64, sig_b64 = segments
    try:
        expected = hmac.new(get_signing_key(), payload_b64.encode("ascii"), hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _b64url_decode(sig_b64)):
            return None
        claims = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except Exception:
        return None

    if not isinstance(claims, dict):
        return None
    sub = claims.get("sub")
    exp = claims.get("exp")
    if not isinstance(sub, str) or not sub.strip():
        return None
    if not isinstance(exp, (int, float)) or time.time() > float(exp) + _MAX_CLOCK_SKEW_SECONDS:
        return None
    return claims


def extract_bearer_header(auth_header: str | None) -> str | None:
    if not auth_header:
        return None
    parts = auth_header.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    return parts[1].strip() or None


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, iters_str, salt_hex, hash_hex = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iters = int(iters_str)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
    except ValueError:
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iters)
    return hmac.compare_digest(actual, expected)


def redact_sensitive_text(text: str) -> str:
    cleaned = _RE_OTP.sub("[REDACTED_OTP]", text)
    cleaned = _RE_STANDALONE_OTP.sub("[REDACTED_OTP]", cleaned)
    cleaned = _RE_SECRET_ASSIGN.sub("[REDACTED_SECRET]", cleaned)
    cleaned = _RE_BANK_CONTEXT.sub("[REDACTED_ACCOUNT]", cleaned)
    cleaned = _RE_LONG_DIGITS.sub("[REDACTED_ACCOUNT]", cleaned)
    return cleaned.strip()


def filter_trusted_meeting_url(candidate: str | None) -> str | None:
    if not candidate:
        return None
    url = candidate.strip().rstrip(".,;)")
    parsed = urlparse(url)
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        return None
    host = parsed.hostname.lower()
    for allowed in _ALLOWED_MEETING_HOSTS:
        if host == allowed or host.endswith(f".{allowed}"):
            return url
    return None


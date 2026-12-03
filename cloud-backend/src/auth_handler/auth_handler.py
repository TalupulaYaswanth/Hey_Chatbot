"""User authentication and profile management Lambda for Hey Chatbot.

Supports:
- POST /auth/signup (userId, email, password) with salted PBKDF2-SHA256
- POST /auth/login (email or userId + password)
- POST /auth/google (Continue with Google OIDC ID token verification)
- POST /auth/reset-password/request & /auth/reset-password/confirm
- GET/PUT /auth/profile (view & update profile settings)

Stores permanent user/profile items in HeyChatbotState (without TTL) and
short-lived 15-minute password reset codes (with TTL). Issues HMAC-SHA256
signed bearer tokens compatible with ws_handler.py.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import time
from typing import Any

import boto3
import cachecontrol
import requests
from botocore.config import Config
from botocore.exceptions import ClientError
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

_BOTO_CONFIG = Config(
    retries={"total_max_attempts": 3, "mode": "standard"},
    connect_timeout=5,
    read_timeout=10,
)

_STATE_TABLE_NAME = os.environ["STATE_TABLE_NAME"]
_WS_AUTH_SECRET_ARN = os.environ["WEBSOCKET_AUTH_TOKEN_SECRET_ARN"]
_GOOGLE_OAUTH_SECRET_ARN = os.environ["GOOGLE_OAUTH_CLIENT_SECRET_ARN"]

_dynamodb = boto3.resource("dynamodb", config=_BOTO_CONFIG)
_table = _dynamodb.Table(_STATE_TABLE_NAME)
_secrets_client = boto3.client("secretsmanager", config=_BOTO_CONFIG)

_cached_session = cachecontrol.CacheControl(requests.Session())
_google_transport = google_requests.Request(session=_cached_session)

_SECRET_CACHE: dict[str, tuple[str, float]] = {}
_SECRET_CACHE_TTL_SECONDS = 300
_PBKDF2_ITERATIONS = 300_000
_SESSION_TTL_SECONDS = 86_400
_RESET_TTL_SECONDS = 900

_RE_USER_ID = re.compile(r"^[a-zA-Z0-9_.-]{3,32}$")
_RE_EMAIL = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def _json_response(status_code: int, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(payload),
    }


def _get_secret_string(secret_arn: str) -> str:
    now = time.time()
    cached = _SECRET_CACHE.get(secret_arn)
    if cached and now < cached[1]:
        return cached[0]
    resp = _secrets_client.get_secret_value(SecretId=secret_arn)
    val = resp.get("SecretString") or ""
    if not val:
        raise ValueError(f"Empty SecretString for {secret_arn}")
    _SECRET_CACHE[secret_arn] = (val, now + _SECRET_CACHE_TTL_SECONDS)
    return val


def _get_signing_key() -> bytes:
    raw = _get_secret_string(_WS_AUTH_SECRET_ARN)
    key_str = raw
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            key_str = str(parsed.get("signing_key") or parsed.get("token") or raw)
    except json.JSONDecodeError:
        pass
    return key_str.encode("utf-8")


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


def _issue_session_token(user_id: str, email: str) -> str:
    now = int(time.time())
    claims = {
        "sub": user_id,
        "email": email,
        "iat": now,
        "exp": now + _SESSION_TTL_SECONDS,
    }
    payload_b64 = _b64url_encode(
        json.dumps(claims, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    sig = hmac.new(_get_signing_key(), payload_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{payload_b64}.{_b64url_encode(sig)}"


def _verify_session_token(event: dict[str, Any]) -> dict[str, Any] | None:
    headers = event.get("headers") or {}
    auth_header = next((v for k, v in headers.items() if k.lower() == "authorization"), None)
    if not auth_header or not isinstance(auth_header, str):
        return None
    parts = auth_header.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    segments = parts[1].strip().split(".")
    if len(segments) != 2:
        return None
    payload_b64, sig_b64 = segments
    try:
        expected = hmac.new(_get_signing_key(), payload_b64.encode("ascii"), hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _b64url_decode(sig_b64)):
            return None
        claims = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except Exception:
        return None
    if not isinstance(claims, dict) or claims.get("exp", 0) < time.time() - 60:
        return None
    return claims


def hash_password(password: str) -> str:
    """Hash password with per-user 16-byte salt and 300k PBKDF2-SHA256 rounds."""
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify password against stored PBKDF2-SHA256 hash in constant time."""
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


def _parse_body(event: dict[str, Any]) -> dict[str, Any]:
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Body must be a JSON object")
    return data


def _sanitize_profile(user_item: dict[str, Any]) -> dict[str, Any]:
    return {
        "userId": user_item.get("userId"),
        "email": user_item.get("email"),
        "displayName": user_item.get("displayName", user_item.get("userId")),
        "activeProfile": user_item.get("activeProfile", "Internship & Placement"),
        "alarmLeadMinutes": int(user_item.get("alarmLeadMinutes", 1)),
        "autoOpenMeetingLink": bool(user_item.get("autoOpenMeetingLink", True)),
        "accentColorHex": user_item.get("accentColorHex", "#10B981"),
        "mailCalendarMode": user_item.get("mailCalendarMode", "permissions"),
        "authProvider": user_item.get("authProvider", "password"),
    }


def _handle_signup(body: dict[str, Any]) -> dict[str, Any]:
    user_id = str(body.get("userId") or "").strip()
    email = str(body.get("email") or "").strip().lower()
    password = str(body.get("password") or "")
    display_name = str(body.get("displayName") or user_id).strip()[:60]

    if not _RE_USER_ID.match(user_id):
        return _json_response(400, {"error": "userId must be 3-32 chars (letters, digits, _ . -)"})
    if not _RE_EMAIL.match(email):
        return _json_response(400, {"error": "Invalid email address"})
    if len(password) < 8:
        return _json_response(400, {"error": "Password must be at least 8 characters"})

    if _table.get_item(Key={"pk": f"USER#{user_id}", "sk": "PROFILE"}).get("Item"):
        return _json_response(409, {"error": "User ID is already taken"})
    if _table.get_item(Key={"pk": f"EMAIL#{email}", "sk": "LOOKUP"}).get("Item"):
        return _json_response(409, {"error": "An account with this email already exists"})

    now = int(time.time())
    profile_item = {
        "pk": f"USER#{user_id}",
        "sk": "PROFILE",
        "userId": user_id,
        "email": email,
        "displayName": display_name,
        "passwordHash": hash_password(password),
        "authProvider": "password",
        "activeProfile": "Internship & Placement",
        "alarmLeadMinutes": 1,
        "autoOpenMeetingLink": True,
        "createdAt": now,
        "updatedAt": now,
    }
    _table.put_item(Item=profile_item)
    _table.put_item(
        Item={
            "pk": f"EMAIL#{email}",
            "sk": "LOOKUP",
            "userId": user_id,
            "email": email,
            "createdAt": now,
        }
    )

    token = _issue_session_token(user_id=user_id, email=email)
    return _json_response(
        201,
        {
            "sessionToken": token,
            "profile": _sanitize_profile(profile_item),
        },
    )


def _lookup_user(identifier: str) -> dict[str, Any] | None:
    ident = identifier.strip()
    if "@" in ident:
        lookup = _table.get_item(Key={"pk": f"EMAIL#{ident.lower()}", "sk": "LOOKUP"}).get("Item")
        if not lookup or not lookup.get("userId"):
            return None
        ident = str(lookup["userId"])
    return _table.get_item(Key={"pk": f"USER#{ident}", "sk": "PROFILE"}).get("Item")


def _handle_login(body: dict[str, Any]) -> dict[str, Any]:
    identifier = str(body.get("identifier") or body.get("email") or body.get("userId") or "").strip()
    password = str(body.get("password") or "")
    if not identifier or not password:
        return _json_response(400, {"error": "Email/User ID and password are required"})

    user_item = _lookup_user(identifier)
    if not user_item or not user_item.get("passwordHash"):
        return _json_response(401, {"error": "Invalid credentials"})

    if not verify_password(password, str(user_item["passwordHash"])):
        return _json_response(401, {"error": "Invalid credentials"})

    token = _issue_session_token(user_id=str(user_item["userId"]), email=str(user_item["email"]))
    return _json_response(
        200,
        {
            "sessionToken": token,
            "profile": _sanitize_profile(user_item),
        },
    )


def _handle_google_login(body: dict[str, Any]) -> dict[str, Any]:
    google_id_token = str(body.get("idToken") or "").strip()
    if not google_id_token:
        return _json_response(400, {"error": "Missing Google idToken"})

    oauth_raw = _get_secret_string(_GOOGLE_OAUTH_SECRET_ARN)
    oauth_cfg = json.loads(oauth_raw)
    section = oauth_cfg.get("installed") or oauth_cfg.get("web") or oauth_cfg
    client_id = section.get("client_id")
    if not client_id:
        return _json_response(500, {"error": "Google OAuth client_id is not configured"})

    try:
        claims = id_token.verify_oauth2_token(google_id_token, _google_transport, audience=client_id)
    except ValueError:
        return _json_response(401, {"error": "Invalid Google ID token"})

    if not claims.get("email_verified", False):
        return _json_response(401, {"error": "Google email is not verified"})

    email = str(claims.get("email") or "").strip().lower()
    display_name = str(claims.get("name") or email.split("@", 1)[0])[:60]
    if not email:
        return _json_response(400, {"error": "Google token missing email claim"})

    now = int(time.time())
    existing = _lookup_user(email)
    if existing:
        user_item = existing
    else:
        base_id = re.sub(r"[^a-zA-Z0-9_.-]", "_", email.split("@", 1)[0])[:24] or "user"
        user_id = f"{base_id}_{secrets.token_hex(2)}"
        user_item = {
            "pk": f"USER#{user_id}",
            "sk": "PROFILE",
            "userId": user_id,
            "email": email,
            "displayName": display_name,
            "authProvider": "google",
            "activeProfile": "Internship & Placement",
            "alarmLeadMinutes": 1,
            "autoOpenMeetingLink": True,
            "createdAt": now,
            "updatedAt": now,
        }
        _table.put_item(Item=user_item)
        _table.put_item(
            Item={
                "pk": f"EMAIL#{email}",
                "sk": "LOOKUP",
                "userId": user_id,
                "email": email,
                "createdAt": now,
            }
        )

    token = _issue_session_token(user_id=str(user_item["userId"]), email=email)
    return _json_response(
        200,
        {
            "sessionToken": token,
            "profile": _sanitize_profile(user_item),
        },
    )


def _handle_reset_request(body: dict[str, Any]) -> dict[str, Any]:
    email = str(body.get("email") or "").strip().lower()
    if not _RE_EMAIL.match(email):
        return _json_response(400, {"error": "Valid email required"})

    user_item = _lookup_user(email)
    if user_item:
        code = f"{secrets.randbelow(900000) + 100000}"
        now = int(time.time())
        code_hash = hashlib.sha256(code.encode("utf-8")).hexdigest()
        _table.put_item(
            Item={
                "pk": f"RESET#{email}",
                "sk": "CODE",
                "codeHash": code_hash,
                "userId": user_item["userId"],
                "ttl": now + _RESET_TTL_SECONDS,
            }
        )
        logger.info("Password reset code generated for userId=%s (15m TTL)", user_item["userId"])

    return _json_response(
        200,
        {
            "accepted": True,
            "message": "If an account exists for that email, a 15-minute reset code has been issued.",
        },
    )


def _handle_reset_confirm(body: dict[str, Any]) -> dict[str, Any]:
    email = str(body.get("email") or "").strip().lower()
    code = str(body.get("code") or "").strip()
    new_password = str(body.get("newPassword") or "")

    if not _RE_EMAIL.match(email) or not code or len(new_password) < 8:
        return _json_response(400, {"error": "Email, reset code, and 8+ char newPassword required"})

    reset_item = _table.get_item(Key={"pk": f"RESET#{email}", "sk": "CODE"}).get("Item")
    now = int(time.time())
    if not reset_item or int(reset_item.get("ttl", 0)) < now:
        return _json_response(400, {"error": "Invalid or expired reset code"})

    provided_hash = hashlib.sha256(code.encode("utf-8")).hexdigest()
    if not hmac.compare_digest(provided_hash, str(reset_item.get("codeHash", ""))):
        return _json_response(400, {"error": "Invalid reset code"})

    user_id = str(reset_item["userId"])
    user_item = _table.get_item(Key={"pk": f"USER#{user_id}", "sk": "PROFILE"}).get("Item")
    if not user_item:
        return _json_response(404, {"error": "User not found"})

    user_item["passwordHash"] = hash_password(new_password)
    user_item["updatedAt"] = now
    _table.put_item(Item=user_item)
    _table.delete_item(Key={"pk": f"RESET#{email}", "sk": "CODE"})
    return _json_response(200, {"reset": True, "message": "Password updated successfully"})


def _handle_profile(event: dict[str, Any], method: str) -> dict[str, Any]:
    claims = _verify_session_token(event)
    if not claims or not claims.get("sub"):
        return _json_response(401, {"error": "Unauthorized"})

    user_id = str(claims["sub"])
    user_item = _table.get_item(Key={"pk": f"USER#{user_id}", "sk": "PROFILE"}).get("Item")
    if not user_item:
        return _json_response(404, {"error": "Profile not found"})

    if method == "GET":
        return _json_response(200, {"profile": _sanitize_profile(user_item)})

    body = _parse_body(event)
    if "displayName" in body:
        name = str(body["displayName"]).strip()[:60]
        if name:
            user_item["displayName"] = name
    if "activeProfile" in body:
        profile_choice = str(body["activeProfile"]).strip()[:40]
        if profile_choice:
            user_item["activeProfile"] = profile_choice
    if "alarmLeadMinutes" in body:
        lead = int(body["alarmLeadMinutes"])
        user_item["alarmLeadMinutes"] = max(1, min(30, lead))
    if "autoOpenMeetingLink" in body:
        user_item["autoOpenMeetingLink"] = bool(body["autoOpenMeetingLink"])
    if "accentColorHex" in body:
        color_hex = str(body["accentColorHex"]).strip()
        if re.match(r"^#[0-9A-Fa-f]{6}$", color_hex):
            user_item["accentColorHex"] = color_hex.upper()
    if "mailCalendarMode" in body:
        mode = str(body["mailCalendarMode"]).strip()
        if mode in ("permissions", "api_key"):
            user_item["mailCalendarMode"] = mode

    user_item["updatedAt"] = int(time.time())
    _table.put_item(Item=user_item)
    return _json_response(200, {"profile": _sanitize_profile(user_item)})


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """Route HTTP API /auth/* requests."""
    req_ctx = event.get("requestContext") or {}
    http_ctx = req_ctx.get("http") or {}
    method = str(http_ctx.get("method") or "").upper()
    path = str(http_ctx.get("path") or event.get("rawPath") or "")

    try:
        if path.endswith("/auth/profile") and method in ("GET", "PUT"):
            return _handle_profile(event, method)
        if method != "POST":
            return _json_response(405, {"error": "Method not allowed"})

        body = _parse_body(event)
        if path.endswith("/auth/signup"):
            return _handle_signup(body)
        if path.endswith("/auth/login"):
            return _handle_login(body)
        if path.endswith("/auth/google"):
            return _handle_google_login(body)
        if path.endswith("/auth/reset-password/request"):
            return _handle_reset_request(body)
        if path.endswith("/auth/reset-password/confirm"):
            return _handle_reset_confirm(body)
        return _json_response(404, {"error": "Route not found"})
    except (ValueError, json.JSONDecodeError) as exc:
        return _json_response(400, {"error": str(exc)})
    except ClientError:
        logger.exception("AWS error in auth_handler")
        return _json_response(500, {"error": "Internal server error"})

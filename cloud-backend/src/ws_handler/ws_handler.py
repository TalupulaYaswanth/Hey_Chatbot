"""WebSocket API handler for Hey Chatbot ($connect, $disconnect, ping).

Verifies HMAC-SHA256 signed bearer tokens on $connect before persisting
connectionId in DynamoDB with a 24-hour TTL.
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import hmac
import json
import logging
import os
import time
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from google import genai
from google.genai import types

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

_BOTO_CONFIG = Config(
    retries={"total_max_attempts": 3, "mode": "standard"},
    connect_timeout=5,
    read_timeout=10,
)

_STATE_TABLE_NAME = os.environ["STATE_TABLE_NAME"]
_WS_AUTH_SECRET_ARN = os.environ["WEBSOCKET_AUTH_TOKEN_SECRET_ARN"]
_GEMINI_SECRET_ARN = os.environ.get("GEMINI_API_KEY_SECRET_ARN", "")
_WS_MGMT_ENDPOINT = os.environ.get("WEBSOCKET_MANAGEMENT_ENDPOINT") or None
_TTL_SECONDS = int(os.environ.get("TTL_SECONDS", "86400"))

_dynamodb = boto3.resource("dynamodb", config=_BOTO_CONFIG)
_table = _dynamodb.Table(_STATE_TABLE_NAME)
_secrets_client = boto3.client("secretsmanager", config=_BOTO_CONFIG)
_apigw_mgmt = boto3.client(
    "apigatewaymanagementapi",
    endpoint_url=_WS_MGMT_ENDPOINT,
    config=_BOTO_CONFIG,
)

_SECRET_CACHE: dict[str, tuple[Any, float]] = {}
_SECRET_CACHE_TTL_SECONDS = 300
_MAX_CLOCK_SKEW_SECONDS = 60
_LIVE_MODEL_NAME = "models/gemini-3.8-live"


def _b64url_decode(segment: str) -> bytes:
    """Decode an unpadded base64url string."""
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def _get_signing_key() -> bytes:
    """Fetch and cache the WEBSOCKET_AUTH_TOKEN signing key from Secrets Manager."""
    now = time.time()
    cached = _SECRET_CACHE.get(_WS_AUTH_SECRET_ARN)
    if cached is not None and now < cached[1]:
        return cached[0]

    response = _secrets_client.get_secret_value(SecretId=_WS_AUTH_SECRET_ARN)
    raw = response.get("SecretString")
    if not raw:
        raise ValueError("WEBSOCKET_AUTH_TOKEN secret string is empty")

    key_str = raw
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            key_str = str(parsed.get("signing_key") or parsed.get("token") or raw)
    except json.JSONDecodeError:
        pass

    key_bytes = key_str.encode("utf-8")
    _SECRET_CACHE[_WS_AUTH_SECRET_ARN] = (key_bytes, now + _SECRET_CACHE_TTL_SECONDS)
    return key_bytes


def _get_gemini_api_key() -> str:
    """Fetch and cache the master GEMINI_API_KEY from Secrets Manager (never leaves AWS)."""
    if not _GEMINI_SECRET_ARN:
        raise ValueError("GEMINI_API_KEY_SECRET_ARN is not configured")
    now = time.time()
    cached = _SECRET_CACHE.get(_GEMINI_SECRET_ARN)
    if cached is not None and now < cached[1]:
        return cached[0]

    response = _secrets_client.get_secret_value(SecretId=_GEMINI_SECRET_ARN)
    raw = response.get("SecretString")
    if not raw:
        raise ValueError("GEMINI_API_KEY secret string is empty")

    api_key = raw
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            api_key = str(parsed.get("api_key") or parsed.get("GEMINI_API_KEY") or raw)
    except json.JSONDecodeError:
        pass

    _SECRET_CACHE[_GEMINI_SECRET_ARN] = (api_key.strip(), now + _SECRET_CACHE_TTL_SECONDS)
    return api_key.strip()


def _extract_bearer_token(event: dict[str, Any]) -> str | None:
    """Extract Bearer token from case-insensitive Authorization header."""
    headers = event.get("headers") or {}
    auth_header = next(
        (v for k, v in headers.items() if k.lower() == "authorization"),
        None,
    )
    if not auth_header or not isinstance(auth_header, str):
        return None
    parts = auth_header.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    return parts[1].strip() or None


def _verify_signed_bearer_token(token: str) -> dict[str, Any] | None:
    """Verify <base64url(payload)>.<base64url(hmac_sha256)> bearer token.

    Returns decoded claims dict if valid and unexpired, else None.
    """
    segments = token.split(".")
    if len(segments) != 2:
        return None

    payload_b64, sig_b64 = segments
    try:
        signing_key = _get_signing_key()
        expected_sig = hmac.new(
            signing_key,
            payload_b64.encode("ascii"),
            hashlib.sha256,
        ).digest()
        provided_sig = _b64url_decode(sig_b64)
        if not hmac.compare_digest(expected_sig, provided_sig):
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
    if not isinstance(exp, (int, float)):
        return None

    now = time.time()
    if exp < now - _MAX_CLOCK_SKEW_SECONDS:
        return None

    iat = claims.get("iat")
    if isinstance(iat, (int, float)) and iat > now + _MAX_CLOCK_SKEW_SECONDS:
        return None

    return claims


def _handle_connect(event: dict[str, Any], connection_id: str) -> dict[str, Any]:
    token = _extract_bearer_token(event)
    if not token:
        logger.warning("Rejected $connect: missing bearer token")
        return {"statusCode": 401, "body": "Unauthorized"}

    claims = _verify_signed_bearer_token(token)
    if not claims:
        logger.warning("Rejected $connect: invalid or expired bearer token")
        return {"statusCode": 401, "body": "Unauthorized"}

    now = int(time.time())
    _table.put_item(
        Item={
            "pk": "CONN#ACTIVE",
            "sk": f"CONN#{connection_id}",
            "connectionId": connection_id,
            "principal": claims["sub"],
            "connectedAt": now,
            "ttl": now + _TTL_SECONDS,
        }
    )
    logger.info("Accepted $connect for principal=%s connectionId=%s", claims["sub"], connection_id)
    return {"statusCode": 200, "body": "Connected"}


def _handle_disconnect(connection_id: str) -> dict[str, Any]:
    _table.delete_item(
        Key={
            "pk": "CONN#ACTIVE",
            "sk": f"CONN#{connection_id}",
        }
    )
    logger.info("Processed $disconnect for connectionId=%s", connection_id)
    return {"statusCode": 200, "body": "Disconnected"}


def _handle_ping(connection_id: str) -> dict[str, Any]:
    existing = _table.get_item(
        Key={
            "pk": "CONN#ACTIVE",
            "sk": f"CONN#{connection_id}",
        }
    )
    item = existing.get("Item")
    if not item:
        return {"statusCode": 401, "body": "Unknown connection"}

    now = int(time.time())
    _table.put_item(
        Item={
            **item,
            "lastPingAt": now,
            "ttl": now + _TTL_SECONDS,
        }
    )

    payload = json.dumps({"action": "pong", "ts": now}).encode("utf-8")
    try:
        _apigw_mgmt.post_to_connection(ConnectionId=connection_id, Data=payload)
    except _apigw_mgmt.exceptions.GoneException:
        _table.delete_item(Key={"pk": "CONN#ACTIVE", "sk": f"CONN#{connection_id}"})
        return {"statusCode": 410, "body": "Connection gone"}

    return {"statusCode": 200, "body": "OK"}


def _handle_get_gemini_token(connection_id: str) -> dict[str, Any]:
    """Mint a single-use, short-lived Gemini Live ephemeral token server-side.

    Master GEMINI_API_KEY stays strictly inside AWS Secrets Manager / Lambda.
    """
    existing = _table.get_item(
        Key={
            "pk": "CONN#ACTIVE",
            "sk": f"CONN#{connection_id}",
        }
    )
    if not existing.get("Item"):
        return {"statusCode": 401, "body": "Unknown connection"}

    master_key = _get_gemini_api_key()
    if master_key.startswith("AQ."):
        logger.error("Ephemeral tokens require a Gemini Developer API key (AIza...), not an AQ. express key.")
        return {"statusCode": 500, "body": "Master key does not support ephemeral tokens"}

    now_utc = datetime.datetime.now(tz=datetime.timezone.utc)
    expire_time = now_utc + datetime.timedelta(minutes=30)
    new_session_expire_time = now_utc + datetime.timedelta(minutes=1)

    client = genai.Client(
        api_key=master_key,
        http_options=types.HttpOptions(api_version="v1alpha"),
    )
    token_resp = client.auth_tokens.create(
        config=types.CreateAuthTokenConfig(
            uses=1,
            expire_time=expire_time,
            new_session_expire_time=new_session_expire_time,
            live_connect_constraints=types.LiveConnectConstraints(
                model=_LIVE_MODEL_NAME,
                config=types.LiveConnectConfig(
                    response_modalities=["AUDIO"],
                ),
            ),
        )
    )

    payload = json.dumps(
        {
            "action": "gemini_token",
            "token": token_resp.name,
            "expiresAt": expire_time.isoformat(),
        }
    ).encode("utf-8")
    try:
        _apigw_mgmt.post_to_connection(ConnectionId=connection_id, Data=payload)
    except _apigw_mgmt.exceptions.GoneException:
        _table.delete_item(Key={"pk": "CONN#ACTIVE", "sk": f"CONN#{connection_id}"})
        return {"statusCode": 410, "body": "Connection gone"}

    return {"statusCode": 200, "body": "Token issued"}


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """Route API Gateway WebSocket events ($connect, $disconnect, ping, get_gemini_token)."""
    request_context = event.get("requestContext") or {}
    route_key = request_context.get("routeKey")
    connection_id = request_context.get("connectionId")

    if not connection_id or not route_key:
        return {"statusCode": 400, "body": "Invalid WebSocket event"}

    try:
        if route_key == "$connect":
            return _handle_connect(event, connection_id)
        if route_key == "$disconnect":
            return _handle_disconnect(connection_id)
        if route_key == "ping":
            return _handle_ping(connection_id)
        if route_key == "get_gemini_token":
            return _handle_get_gemini_token(connection_id)
        return {"statusCode": 400, "body": f"Unsupported route: {route_key}"}
    except (ClientError, ValueError):
        logger.exception("Error handling route=%s", route_key)
        return {"statusCode": 500, "body": "Internal server error"}

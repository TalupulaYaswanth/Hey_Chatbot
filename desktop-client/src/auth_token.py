"""Bearer token signer for the Hey Chatbot Windows desktop client.

Generates <base64url(payload)>.<base64url(hmac_sha256)> tokens compatible with
cloud-backend/src/ws_handler/ws_handler.py using WEBSOCKET_AUTH_TOKEN.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def create_signed_bearer_token(
    signing_key: str,
    subject: str,
    ttl_seconds: int = 300,
) -> str:
    """Create a short-lived signed bearer token for the WebSocket $connect header."""
    now = int(time.time())
    payload = {
        "sub": subject,
        "iat": now,
        "exp": now + ttl_seconds,
    }
    payload_b64 = _b64url_encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    signature = hmac.new(
        signing_key.encode("utf-8"),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return f"{payload_b64}.{_b64url_encode(signature)}"

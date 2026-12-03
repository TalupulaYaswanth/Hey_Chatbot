"""Secure local secret storage backed by Windows Credential Manager (keyring).

Replaces plaintext .env files by storing the AWS WebSocket auth token,
Google OAuth refresh token, and Gemini API key inside the OS vault.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass

import keyring

SERVICE_NAME = "HeyChatbot"

KEY_WEBSOCKET_AUTH_TOKEN = "WEBSOCKET_AUTH_TOKEN"
KEY_GOOGLE_OAUTH_REFRESH_TOKEN = "GOOGLE_OAUTH_REFRESH_TOKEN"
KEY_GOOGLE_OAUTH_CLIENT_ID = "GOOGLE_OAUTH_CLIENT_ID"
KEY_GOOGLE_OAUTH_CLIENT_SECRET = "GOOGLE_OAUTH_CLIENT_SECRET"
KEY_GEMINI_API_KEY = "GEMINI_API_KEY"
KEY_WEBSOCKET_URL = "WEBSOCKET_URL"
KEY_HTTP_API_URL = "HTTP_API_URL"
KEY_SESSION_TOKEN = "SESSION_TOKEN"
KEY_USER_ID = "USER_ID"
KEY_USER_EMAIL = "USER_EMAIL"
KEY_USER_MAIL_CALENDAR_API_KEY = "USER_MAIL_CALENDAR_API_KEY"


def is_windows_credential_manager_active() -> bool:
    """Return True when keyring is using Windows Credential Manager."""
    backend_name = type(keyring.get_keyring()).__name__
    return "WinVault" in backend_name or sys.platform == "win32"


@dataclass
class SecretVault:
    """Thin wrapper over keyring for Hey Chatbot secrets."""

    service_name: str = SERVICE_NAME
    allow_non_windows_backend: bool = False

    def _assert_secure_backend(self) -> None:
        if self.allow_non_windows_backend:
            return
        if sys.platform == "win32":
            backend_name = type(keyring.get_keyring()).__name__
            if "Plaintext" in backend_name or "Fail" in backend_name or "Null" in backend_name:
                raise RuntimeError(
                    f"Insecure or unavailable keyring backend detected: {backend_name}. "
                    "Windows Credential Manager (WinVaultKeyring) is required."
                )

    def set_secret(self, key: str, value: str) -> None:
        self._assert_secure_backend()
        if not value or not value.strip():
            raise ValueError(f"Secret value for {key} cannot be empty")
        keyring.set_password(self.service_name, key, value.strip())

    def get_secret(self, key: str) -> str | None:
        self._assert_secure_backend()
        return keyring.get_password(self.service_name, key)

    def delete_secret(self, key: str) -> None:
        self._assert_secure_backend()
        try:
            keyring.delete_password(self.service_name, key)
        except keyring.errors.PasswordDeleteError:
            pass

    def set_websocket_auth_token(self, token: str) -> None:
        self.set_secret(KEY_WEBSOCKET_AUTH_TOKEN, token)

    def get_websocket_auth_token(self) -> str | None:
        return self.get_secret(KEY_WEBSOCKET_AUTH_TOKEN)

    def set_google_oauth_refresh_token(self, refresh_token: str) -> None:
        self.set_secret(KEY_GOOGLE_OAUTH_REFRESH_TOKEN, refresh_token)

    def get_google_oauth_refresh_token(self) -> str | None:
        return self.get_secret(KEY_GOOGLE_OAUTH_REFRESH_TOKEN)

    def set_gemini_api_key(self, api_key: str) -> None:
        self.set_secret(KEY_GEMINI_API_KEY, api_key)

    def get_gemini_api_key(self) -> str | None:
        return self.get_secret(KEY_GEMINI_API_KEY)

    def clear_session(self) -> None:
        """Log out current user while preserving device-level backend URLs."""
        for key in (
            KEY_SESSION_TOKEN,
            KEY_USER_ID,
            KEY_USER_EMAIL,
            KEY_WEBSOCKET_AUTH_TOKEN,
        ):
            self.delete_secret(key)


def main() -> int:
    parser = argparse.ArgumentParser(description="Store Hey Chatbot secrets in Windows Credential Manager.")
    parser.add_argument("--ws-token", help="AWS WEBSOCKET_AUTH_TOKEN signing key")
    parser.add_argument("--ws-url", help="AWS API Gateway WebSocket wss:// URL")
    parser.add_argument("--google-refresh-token", help="Google OAuth refresh token")
    parser.add_argument("--gemini-api-key", help="Gemini API key")
    args = parser.parse_args()

    vault = SecretVault()
    updated = 0
    if args.ws_token:
        vault.set_websocket_auth_token(args.ws_token)
        updated += 1
    if args.ws_url:
        vault.set_secret(KEY_WEBSOCKET_URL, args.ws_url)
        updated += 1
    if args.google_refresh_token:
        vault.set_google_oauth_refresh_token(args.google_refresh_token)
        updated += 1
    if args.gemini_api_key:
        vault.set_gemini_api_key(args.gemini_api_key)
        updated += 1

    print(f"Updated {updated} credential(s) in {type(keyring.get_keyring()).__name__}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

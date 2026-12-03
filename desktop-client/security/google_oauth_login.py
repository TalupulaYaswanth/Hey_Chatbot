"""One-time Google OAuth 2.0 Desktop login helper for Hey Chatbot.

Runs the browser OAuth flow with minimal scopes (gmail.readonly, gmail.compose,
calendar.readonly) and stores client_id, client_secret, and refresh_token
directly inside Windows Credential Manager via security/vault.py.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

DESKTOP_ROOT = Path(__file__).resolve().parents[1]
if str(DESKTOP_ROOT) not in sys.path:
    sys.path.insert(0, str(DESKTOP_ROOT))

from security.vault import (  # noqa: E402
    KEY_GOOGLE_OAUTH_CLIENT_ID,
    KEY_GOOGLE_OAUTH_CLIENT_SECRET,
    SecretVault,
)

MINIMAL_SCOPES: list[str] = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/calendar.readonly",
]


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Sign in with Google OAuth and save credentials to Windows Credential Manager."
    )
    parser.add_argument(
        "client_secret_file",
        help="Path to downloaded Google Cloud Desktop OAuth client_secret_*.json",
    )
    parser.add_argument(
        "--export-aws-secret",
        help="Optional output path to write JSON payload for AWS Secrets Manager upload (delete after upload).",
    )
    args = parser.parse_args()

    flow = InstalledAppFlow.from_client_secrets_file(
        args.client_secret_file,
        scopes=MINIMAL_SCOPES,
    )
    creds = flow.run_local_server(
        port=0,
        access_type="offline",
        prompt="consent",
    )
    if not creds.refresh_token:
        raise RuntimeError(
            "Google did not return a refresh_token. Revoke prior app access in your Google Account and retry."
        )

    vault = SecretVault()
    vault.set_secret(KEY_GOOGLE_OAUTH_CLIENT_ID, creds.client_id)
    vault.set_secret(KEY_GOOGLE_OAUTH_CLIENT_SECRET, creds.client_secret)
    vault.set_google_oauth_refresh_token(creds.refresh_token)
    print("Saved Google OAuth client_id, client_secret, and refresh_token to Windows Credential Manager.")

    if args.export_aws_secret:
        out_path = Path(args.export_aws_secret)
        payload = {
            "client_id": creds.client_id,
            "client_secret": creds.client_secret,
            "refresh_token": creds.refresh_token,
            "token_uri": creds.token_uri,
        }
        out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print(f"Wrote temporary AWS Secrets Manager payload to {out_path}. Upload and delete it immediately.")

    return 0


if __name__ == "__main__":
    sys.exit(main())

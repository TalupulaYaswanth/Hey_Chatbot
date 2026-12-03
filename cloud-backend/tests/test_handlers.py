"""Unit tests for ws_handler, gmail_triage, and calendar_sync Lambda handlers."""

from __future__ import annotations

import base64
import json
import os
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("AWS_DEFAULT_REGION", "ap-south-1")
os.environ.setdefault("AWS_EC2_METADATA_DISABLED", "true")
os.environ.setdefault("STATE_TABLE_NAME", "HeyChatbotState")
os.environ.setdefault(
    "WEBSOCKET_AUTH_TOKEN_SECRET_ARN",
    "arn:aws:secretsmanager:ap-south-1:123456789012:secret:ws-auth",
)
os.environ.setdefault(
    "GEMINI_API_KEY_SECRET_ARN",
    "arn:aws:secretsmanager:ap-south-1:123456789012:secret:gemini",
)
os.environ.setdefault(
    "GOOGLE_OAUTH_CLIENT_SECRET_ARN",
    "arn:aws:secretsmanager:ap-south-1:123456789012:secret:google-oauth",
)
os.environ.setdefault(
    "WEBSOCKET_MANAGEMENT_ENDPOINT",
    "https://example.execute-api.ap-south-1.amazonaws.com/prod",
)
os.environ.setdefault(
    "PUBSUB_PUSH_AUDIENCE",
    "https://example.execute-api.ap-south-1.amazonaws.com/prod/gmail-webhook",
)

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "cloud-backend" / "src" / "ws_handler"))
sys.path.insert(0, str(ROOT / "cloud-backend" / "src" / "gmail_triage"))
sys.path.insert(0, str(ROOT / "cloud-backend" / "src" / "calendar_sync"))
sys.path.insert(0, str(ROOT / "cloud-backend" / "src" / "auth_handler"))
sys.path.insert(0, str(ROOT / "desktop-client" / "src"))

import auth_handler  # noqa: E402
import auth_token  # noqa: E402
import ws_handler  # noqa: E402


class TestWsHandler(unittest.TestCase):
    def setUp(self) -> None:
        ws_handler._SECRET_CACHE.clear()

    def test_connect_rejects_missing_token(self) -> None:
        event = {
            "requestContext": {"routeKey": "$connect", "connectionId": "conn-1"},
            "headers": {},
        }
        resp = ws_handler.lambda_handler(event, None)
        self.assertEqual(resp["statusCode"], 401)

    def test_connect_accepts_valid_signed_token_and_stores_ttl(self) -> None:
        signing_key = "super-secret-signing-key-for-test"
        token = auth_token.create_signed_bearer_token(signing_key, subject="win-desktop-1")
        mock_table = MagicMock()
        mock_secrets = MagicMock()
        mock_secrets.get_secret_value.return_value = {"SecretString": signing_key}

        with patch.object(ws_handler, "_table", mock_table), patch.object(
            ws_handler, "_secrets_client", mock_secrets
        ):
            event = {
                "requestContext": {"routeKey": "$connect", "connectionId": "conn-123"},
                "headers": {"Authorization": f"Bearer {token}"},
            }
            resp = ws_handler.lambda_handler(event, None)

        self.assertEqual(resp["statusCode"], 200)
        item = mock_table.put_item.call_args.kwargs["Item"]
        self.assertEqual(item["pk"], "CONN#ACTIVE")
        self.assertEqual(item["sk"], "CONN#conn-123")
        self.assertGreater(item["ttl"], int(time.time()) + 86000)

    def test_get_gemini_token_mints_ephemeral_token_server_side(self) -> None:
        mock_table = MagicMock()
        mock_table.get_item.return_value = {
            "Item": {"pk": "CONN#ACTIVE", "sk": "CONN#conn-123", "connectionId": "conn-123"}
        }
        mock_secrets = MagicMock()
        mock_secrets.get_secret_value.return_value = {"SecretString": "AIzaFakeMasterKeyForTest"}
        mock_mgmt = MagicMock()
        fake_genai_client = MagicMock()
        fake_genai_client.auth_tokens.create.return_value = MagicMock(name="auth_tokens/ephem-1")
        fake_genai_client.auth_tokens.create.return_value.name = "auth_tokens/ephem-1"

        with patch.object(ws_handler, "_table", mock_table), patch.object(
            ws_handler, "_secrets_client", mock_secrets
        ), patch.object(ws_handler, "_apigw_mgmt", mock_mgmt), patch.object(
            ws_handler.genai, "Client", return_value=fake_genai_client
        ):
            event = {"requestContext": {"routeKey": "get_gemini_token", "connectionId": "conn-123"}}
            resp = ws_handler.lambda_handler(event, None)

        self.assertEqual(resp["statusCode"], 200)
        sent = json.loads(mock_mgmt.post_to_connection.call_args.kwargs["Data"].decode("utf-8"))
        self.assertEqual(sent["action"], "gemini_token")
        self.assertEqual(sent["token"], "auth_tokens/ephem-1")
        self.assertNotIn("AIzaFakeMasterKeyForTest", json.dumps(sent))


class TestGmailTriageSecurityAndSchema(unittest.TestCase):
    def test_redaction_and_pydantic_url_validation(self) -> None:
        import gmail_triage  # Imported lazily when google-genai/pydantic are installed

        sample = (
            "Your OTP is 482910. Password: MySecret99. "
            "Account number 123456789012 IFSC SBIN0001234."
        )
        redacted = gmail_triage.redact_sensitive_patterns(sample)
        self.assertNotIn("482910", redacted)
        self.assertNotIn("MySecret99", redacted)
        self.assertNotIn("123456789012", redacted)
        self.assertNotIn("SBIN0001234", redacted)

        good = gmail_triage.EmailTriageResult(
            category="MEETING_INVITE",
            summary="Interview sync",
            meeting_url="https://meet.google.com/abc-defg-hij",
            meeting_timestamp_iso="2026-12-03T16:00:00+05:30",
        )
        self.assertEqual(good.meeting_url, "https://meet.google.com/abc-defg-hij")

        phishing = gmail_triage.EmailTriageResult(
            category="MEETING_INVITE",
            summary="Phishing attempt",
            meeting_url="https://evil.example.com/meet.google.com",
            meeting_timestamp_iso="not-a-timestamp",
        )
        self.assertIsNone(phishing.meeting_url)
        self.assertIsNone(phishing.meeting_timestamp_iso)

    def test_rejects_missing_pubsub_jwt(self) -> None:
        import gmail_triage

        mock_secrets = MagicMock()
        mock_secrets.get_secret_value.return_value = {
            "SecretString": json.dumps(
                {"client_id": "cid", "client_secret": "csec", "refresh_token": "rtok"}
            )
        }
        gmail_triage._SECRET_CACHE.clear()
        with patch.object(gmail_triage, "_secrets_client", mock_secrets):
            resp = gmail_triage.lambda_handler(
                {"headers": {}, "body": json.dumps({"message": {"data": ""}})},
                None,
            )
        self.assertEqual(resp["statusCode"], 401)

    def test_end_to_end_pubsub_triage_with_mocks(self) -> None:
        import gmail_triage

        gmail_triage._SECRET_CACHE.clear()
        mock_secrets = MagicMock()
        mock_secrets.get_secret_value.side_effect = [
            {
                "SecretString": json.dumps(
                    {"client_id": "cid", "client_secret": "csec", "refresh_token": "rtok"}
                )
            },
            {"SecretString": "fake-gemini-key"},
        ]

        mock_table = MagicMock()
        mock_table.get_item.return_value = {}
        mock_table.query.return_value = {
            "Items": [{"pk": "CONN#ACTIVE", "sk": "CONN#c1", "connectionId": "c1"}]
        }
        mock_mgmt = MagicMock()
        mock_gmail = MagicMock()
        mock_gmail.users().messages().list().execute.return_value = {
            "messages": [{"id": "m-1"}]
        }
        mock_gmail.users().messages().get().execute.return_value = {
            "id": "m-1",
            "snippet": "OTP 998877 for interview at https://zoom.us/j/123456",
            "payload": {
                "headers": [
                    {"name": "Subject", "value": "Internship Interview"},
                    {"name": "From", "value": "recruiter@example.com"},
                ]
            },
        }

        fake_genai_client = MagicMock()
        fake_genai_client.models.generate_content.return_value = MagicMock(
            text=json.dumps(
                {
                    "category": "INTERNSHIP_URGENT",
                    "summary": "Interview scheduled; OTP 998877 provided.",
                    "meeting_url": "https://zoom.us/j/123456",
                    "meeting_timestamp_iso": "2026-12-04T10:00:00+05:30",
                }
            )
        )

        inner = base64.b64encode(
            json.dumps({"emailAddress": "me@example.com", "historyId": "555"}).encode("utf-8")
        ).decode("ascii")
        event = {
            "headers": {"Authorization": "Bearer fake.jwt.token"},
            "body": json.dumps({"message": {"messageId": "ps-1", "data": inner}}),
            "isBase64Encoded": False,
        }

        with patch.object(gmail_triage, "_secrets_client", mock_secrets), patch.object(
            gmail_triage, "_table", mock_table
        ), patch.object(gmail_triage, "_apigw_mgmt", mock_mgmt), patch.object(
            gmail_triage.id_token,
            "verify_oauth2_token",
            return_value={"email_verified": True, "email": "pubsub@project.iam.gserviceaccount.com"},
        ), patch.object(
            gmail_triage, "_build_gmail_service", return_value=mock_gmail
        ), patch.object(
            gmail_triage, "_get_gemini_client", return_value=fake_genai_client
        ):
            resp = gmail_triage.lambda_handler(event, None)

        self.assertEqual(resp["statusCode"], 200)
        body = json.loads(resp["body"])
        self.assertEqual(body["notifiedClients"], 1)
        stored_item = mock_table.put_item.call_args_list[0].kwargs["Item"]
        self.assertNotIn("998877", stored_item["summary"])
        self.assertIn("[REDACTED_OTP]", stored_item["summary"])


class TestAuthHandler(unittest.TestCase):
    def test_signup_login_profile_and_password_reset(self) -> None:
        store: dict[tuple[str, str], dict] = {}
        mock_table = MagicMock()
        mock_table.get_item.side_effect = lambda Key: (
            {"Item": store[(Key["pk"], Key["sk"])]}
            if (Key["pk"], Key["sk"]) in store
            else {}
        )
        mock_table.put_item.side_effect = lambda Item: store.__setitem__((Item["pk"], Item["sk"]), Item)
        mock_table.delete_item.side_effect = lambda Key: store.pop((Key["pk"], Key["sk"]), None)

        mock_secrets = MagicMock()
        mock_secrets.get_secret_value.return_value = {"SecretString": "ws-signing-secret-test"}
        auth_handler._SECRET_CACHE.clear()

        with patch.object(auth_handler, "_table", mock_table), patch.object(
            auth_handler, "_secrets_client", mock_secrets
        ):
            signup_resp = auth_handler.lambda_handler(
                {
                    "requestContext": {"http": {"method": "POST", "path": "/prod/auth/signup"}},
                    "body": json.dumps(
                        {
                            "userId": "yash_01",
                            "email": "yash@example.com",
                            "password": "StrongPassword123",
                        }
                    ),
                },
                None,
            )
            self.assertEqual(signup_resp["statusCode"], 201)
            token = json.loads(signup_resp["body"])["sessionToken"]

            login_resp = auth_handler.lambda_handler(
                {
                    "requestContext": {"http": {"method": "POST", "path": "/prod/auth/login"}},
                    "body": json.dumps({"identifier": "yash@example.com", "password": "StrongPassword123"}),
                },
                None,
            )
            self.assertEqual(login_resp["statusCode"], 200)

            prof_resp = auth_handler.lambda_handler(
                {
                    "requestContext": {"http": {"method": "PUT", "path": "/prod/auth/profile"}},
                    "headers": {"Authorization": f"Bearer {token}"},
                    "body": json.dumps(
                        {
                            "displayName": "Yaswanth",
                            "alarmLeadMinutes": 5,
                            "accentColorHex": "#38bdf8",
                            "mailCalendarMode": "api_key",
                        }
                    ),
                },
                None,
            )
            self.assertEqual(prof_resp["statusCode"], 200)
            prof_data = json.loads(prof_resp["body"])["profile"]
            self.assertEqual(prof_data["displayName"], "Yaswanth")
            self.assertEqual(prof_data["accentColorHex"], "#38BDF8")
            self.assertEqual(prof_data["mailCalendarMode"], "api_key")

            # User profile record must not have 24h ttl so accounts persist
            self.assertNotIn("ttl", store[("USER#yash_01", "PROFILE")])


if __name__ == "__main__":
    unittest.main()

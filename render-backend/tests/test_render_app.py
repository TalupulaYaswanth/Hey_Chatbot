"""Unit tests for the Render FastAPI + WebSocket backend."""

from __future__ import annotations

import base64
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

RENDER_ROOT = Path(__file__).resolve().parents[1]
if str(RENDER_ROOT) not in sys.path:
    sys.path.insert(0, str(RENDER_ROOT))

from app import create_app  # noqa: E402
from security import issue_signed_token  # noqa: E402


class TestRenderBackend(unittest.TestCase):
    def setUp(self) -> None:
        self._env_patch = patch.dict(
            os.environ,
            {
                "WEBSOCKET_AUTH_TOKEN": "render-test-signing-key-32-chars!!",
                "GEMINI_API_KEY": "AIzaSyTestFakeKeyForUnitTestsOnly",
            },
            clear=False,
        )
        self._env_patch.start()
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "render_test.db"
        self.app = create_app(db_path=self.db_path)
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.client.close()
        self._tmpdir.cleanup()
        self._env_patch.stop()

    def test_health_endpoint_reports_render_status(self) -> None:
        res = self.client.get("/health")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["platform"], "Render")
        self.assertEqual(data["status"], "ok")
        self.assertTrue(data["authConfigured"])
        self.assertTrue(data["geminiConfigured"])
        self.assertTrue(data["database"]["connected"])
        self.assertEqual(data["database"]["engine"], "sqlite-wal")

        web = self.client.get("/", headers={"Accept": "text/html"})
        self.assertEqual(web.status_code, 200)
        self.assertIn("Hey Chatbot", web.text)

    def test_signup_login_profile_and_password_reset(self) -> None:
        signup = self.client.post(
            "/auth/signup",
            json={
                "userId": "yash_render",
                "email": "yash@example.com",
                "password": "Password123!",
                "displayName": "Yaswanth",
            },
        )
        self.assertEqual(signup.status_code, 201)
        token = signup.json()["sessionToken"]
        self.assertIn(".", token)

        upd = self.client.put(
            "/auth/profile",
            headers={"Authorization": f"Bearer {token}"},
            json={"accentColorHex": "#38BDF8", "alarmLeadMinutes": 5},
        )
        self.assertEqual(upd.status_code, 200)
        self.assertEqual(upd.json()["profile"]["accentColorHex"], "#38BDF8")
        self.assertEqual(upd.json()["profile"]["alarmLeadMinutes"], 5)

        login = self.client.post(
            "/auth/login",
            json={"identifier": "yash_render", "password": "Password123!"},
        )
        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.json()["profile"]["accentColorHex"], "#38BDF8")

        req_reset = self.client.post(
            "/auth/reset-password/request",
            json={"email": "yash@example.com"},
        )
        self.assertEqual(req_reset.status_code, 200)
        self.assertTrue(req_reset.json()["accepted"])

    def _signup_token(self, user_id: str) -> str:
        res = self.client.post(
            "/auth/signup",
            json={
                "userId": user_id,
                "email": f"{user_id}@example.com",
                "password": "StrongPassword123!",
                "displayName": user_id,
            },
        )
        self.assertEqual(res.status_code, 201)
        return str(res.json()["sessionToken"])

    def test_websocket_ping_and_rejected_without_auth(self) -> None:
        token = self._signup_token("render-client")
        with self.client.websocket_connect(
            "/ws",
            headers={"Authorization": f"Bearer {token}"},
        ) as ws:
            ws.send_json({"action": "ping"})
            reply = ws.receive_json()
            self.assertEqual(reply["action"], "pong")

        ghost_token = issue_signed_token("nonexistent-ghost")
        with self.assertRaises(Exception):
            with self.client.websocket_connect(
                "/ws",
                headers={"Authorization": f"Bearer {ghost_token}"},
            ):
                pass

    def test_gmail_webhook_requires_auth_and_redacts_otp(self) -> None:
        unauth = self.client.post(
            "/gmail-webhook",
            json={"subject": "OTP", "snippet": "OTP is 123456"},
        )
        self.assertEqual(unauth.status_code, 401)

        token = self._signup_token("webhook-client")
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}, clear=False):
            ok = self.client.post(
                "/gmail-webhook",
                headers={"Authorization": f"Bearer {token}"},
                json={
                    "messageId": "m-42",
                    "subject": "Internship Interview Invite",
                    "snippet": "OTP is 987654 join https://meet.google.com/abc-defg-hij",
                },
            )
        self.assertEqual(ok.status_code, 200)
        triage = ok.json()["triage"]
        self.assertEqual(triage["category"], "INTERNSHIP_URGENT")
        self.assertNotIn("987654", triage["summary"])
        self.assertEqual(triage["meetingUrl"], "https://meet.google.com/abc-defg-hij")

    def test_vertex_aq_key_uses_render_proxy_and_never_leaks_key(self) -> None:
        token = self._signup_token("vertex-client")
        with patch.dict(os.environ, {"GEMINI_API_KEY": "AQ.TestFake"}, clear=False):
            with self.client.websocket_connect(
                "/ws",
                headers={"Authorization": f"Bearer {token}"},
            ) as ws:
                ws.send_json({"action": "get_gemini_token"})
                reply = ws.receive_json()
                self.assertEqual(reply["action"], "gemini_token")
                self.assertEqual(reply["token"], "proxy:render")
                self.assertEqual(reply["mode"], "vertex_proxy")
                self.assertNotIn("AQ.TestFake", reply["token"])

            fake_resp = MagicMock()
            fake_resp.text = "Meeting link: https://meet.google.com/xyz-abcd-efg OTP 112233"
            fake_client = MagicMock()
            fake_client.models.generate_content.return_value = fake_resp
            with patch("app.genai.Client", return_value=fake_client) as mock_ctor:
                img_b64 = base64.b64encode(b"fake-jpeg").decode("ascii")
                res = self.client.post(
                    "/ai/analyze-screen",
                    headers={"Authorization": f"Bearer {token}"},
                    json={"imageBase64": img_b64, "question": "Summarize"},
                )
                self.assertEqual(res.status_code, 200)
                data = res.json()
                self.assertEqual(data["trustedLinks"], ["https://meet.google.com/xyz-abcd-efg"])
                self.assertNotIn("112233", data["summary"])
                self.assertTrue(mock_ctor.call_args.kwargs["vertexai"])

    def test_google_oauth_accepts_web_mobile_and_desktop_client_ids(self) -> None:
        env = {
            "GOOGLE_OAUTH_CLIENT": json.dumps({"web": {"client_id": "web-client-1.apps.googleusercontent.com"}}),
            "GOOGLE_OAUTH_CLIENT_MOBILE": (
                "android-client-2.apps.googleusercontent.com,"
                "android-client-2b.apps.googleusercontent.com"
            ),
            "GOOGLE_OAUTH_CLIENT_DESKTOP": json.dumps({"installed": {"client_id": "win-client-3.apps.googleusercontent.com"}}),
            "GOOGLE_ALLOWED_CLIENT_IDS": "extra-client-4.apps.googleusercontent.com",
        }
        with patch.dict(os.environ, env, clear=False):
            with patch(
                "app.id_token.verify_oauth2_token",
                return_value={
                    "aud": "android-client-2.apps.googleusercontent.com",
                    "email": "mobileuser@gmail.com",
                    "email_verified": True,
                    "name": "Mobile User",
                },
            ):
                ok_mobile = self.client.post("/auth/google", json={"idToken": "fake-id-token"})
                self.assertEqual(ok_mobile.status_code, 200)
                self.assertEqual(ok_mobile.json()["profile"]["email"], "mobileuser@gmail.com")

            with patch(
                "app.id_token.verify_oauth2_token",
                return_value={
                    "aud": "win-client-3.apps.googleusercontent.com",
                    "email": "winuser@gmail.com",
                    "email_verified": True,
                    "name": "Windows User",
                },
            ):
                ok_win = self.client.post("/auth/google", json={"idToken": "fake-id-token"})
                self.assertEqual(ok_win.status_code, 200)
                self.assertEqual(ok_win.json()["profile"]["email"], "winuser@gmail.com")

            with patch(
                "app.id_token.verify_oauth2_token",
                return_value={
                    "aud": "rogue-other-app.apps.googleusercontent.com",
                    "email": "attacker@gmail.com",
                    "email_verified": True,
                },
            ):
                bad = self.client.post("/auth/google", json={"idToken": "fake-id-token"})
                self.assertEqual(bad.status_code, 401)

    def test_ai_chat_returns_structured_mobile_action_triggers(self) -> None:
        token = self._signup_token("mobile-user")
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}, clear=False):
            res = self.client.post(
                "/ai/chat",
                headers={"Authorization": f"Bearer {token}"},
                json={"prompt": "Set an alarm and open Google Meet"},
            )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        types_returned = {a["type"] for a in body["actions"]}
        self.assertIn("schedule_test_alarm", types_returned)
        self.assertIn("open_url", types_returned)

    def test_unauthenticated_device_session_and_ghost_tokens_blocked(self) -> None:
        dev = self.client.post("/auth/device-session", json={"deviceLabel": "outsider"})
        self.assertEqual(dev.status_code, 403)

        ghost = issue_signed_token("unregistered-user")
        res = self.client.post(
            "/ai/chat",
            headers={"Authorization": f"Bearer {ghost}"},
            json={"prompt": "Start floating orb"},
        )
        self.assertEqual(res.status_code, 404)

    def test_discussions_crud_and_meetings_triage_require_authenticated_user(self) -> None:
        token = self._signup_token("webportal-user")
        headers = {"Authorization": f"Bearer {token}"}

        created = self.client.post(
            "/discussions",
            headers=headers,
            json={"title": "Graphs Practice", "category": "CODING_MENTOR", "notes": "BFS + Dijkstra"},
        )
        self.assertEqual(created.status_code, 201)
        disc_id = created.json()["discussion"]["discussionId"]
        self.assertEqual(created.json()["analytics"]["totalDiscussions"], 1)

        listed = self.client.get("/discussions", headers=headers)
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.json()["discussions"]), 1)

        meetings = self.client.get("/meetings", headers=headers)
        triage = self.client.get("/triage", headers=headers)
        self.assertEqual(meetings.status_code, 200)
        self.assertEqual(triage.status_code, 200)

        deleted = self.client.delete(f"/discussions/{disc_id}", headers=headers)
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(deleted.json()["analytics"]["totalDiscussions"], 0)

    def test_google_oauth_browser_flow_desktop_mobile_and_exchange(self) -> None:
        from urllib.parse import parse_qs, urlparse

        web_cfg = json.dumps(
            {
                "web": {
                    "client_id": "web-flow-client.apps.googleusercontent.com",
                    "client_secret": "test-client-secret-placeholder",
                }
            }
        )
        with patch.dict(os.environ, {"GOOGLE_OAUTH_CLIENT": web_cfg}, clear=False):
            cfg = self.client.get("/auth/google/config")
            self.assertEqual(cfg.status_code, 200)
            self.assertTrue(cfg.json()["webFlowReady"])
            self.assertTrue(cfg.json()["redirectUri"].endswith("/auth/google/callback"))

            bad_redir = self.client.get(
                "/auth/google/start",
                params={"platform": "desktop", "redirect_uri": "https://evil.example.com/steal"},
                follow_redirects=False,
            )
            self.assertEqual(bad_redir.status_code, 400)

            start_desktop = self.client.get(
                "/auth/google/start",
                params={"platform": "desktop", "redirect_uri": "http://127.0.0.1:41234/callback"},
                follow_redirects=False,
            )
            self.assertEqual(start_desktop.status_code, 302)
            loc = start_desktop.headers["location"]
            self.assertTrue(loc.startswith("https://accounts.google.com/o/oauth2/v2/auth?"))
            state_val = parse_qs(urlparse(loc).query)["state"][0]

            fake_token_resp = MagicMock(ok=True, status_code=200)
            fake_token_resp.json.return_value = {"id_token": "fake-google-id-token"}
            with patch("app.requests.post", return_value=fake_token_resp), patch(
                "app.id_token.verify_oauth2_token",
                return_value={
                    "aud": "web-flow-client.apps.googleusercontent.com",
                    "email": "oauth.user@gmail.com",
                    "email_verified": True,
                    "name": "OAuth User",
                },
            ):
                cb = self.client.get(
                    "/auth/google/callback",
                    params={"code": "google-auth-code-123", "state": state_val},
                    follow_redirects=False,
                )
            self.assertEqual(cb.status_code, 302)
            cb_loc = cb.headers["location"]
            self.assertTrue(cb_loc.startswith("http://127.0.0.1:41234/callback?"))
            ex_code = parse_qs(urlparse(cb_loc).query)["code"][0]

            ex = self.client.post("/auth/google/exchange", json={"code": ex_code})
            self.assertEqual(ex.status_code, 200)
            self.assertEqual(ex.json()["profile"]["email"], "oauth.user@gmail.com")
            self.assertIn(".", ex.json()["sessionToken"])

            replay = self.client.post("/auth/google/exchange", json={"code": ex_code})
            self.assertEqual(replay.status_code, 401)

            start_mobile = self.client.get(
                "/auth/google/start",
                params={"platform": "mobile"},
                follow_redirects=False,
            )
            self.assertEqual(start_mobile.status_code, 302)
            m_state = parse_qs(urlparse(start_mobile.headers["location"]).query)["state"][0]
            with patch("app.requests.post", return_value=fake_token_resp), patch(
                "app.id_token.verify_oauth2_token",
                return_value={
                    "aud": "web-flow-client.apps.googleusercontent.com",
                    "email": "oauth.user@gmail.com",
                    "email_verified": True,
                    "name": "OAuth User",
                },
            ):
                m_cb = self.client.get(
                    "/auth/google/callback",
                    params={"code": "google-auth-code-456", "state": m_state},
                )
            self.assertEqual(m_cb.status_code, 200)
            self.assertIn("heychatbot://auth-callback?code=", m_cb.text)

    def test_hey_chatbot_wake_greeting_and_password_setup(self) -> None:
        token = self._signup_token("wake-user")
        wake = self.client.post(
            "/ai/chat",
            headers={"Authorization": f"Bearer {token}"},
            json={"prompt": "Hey Chatbot", "localContext": "Staff note: lab viva at 4 PM"},
        )
        self.assertEqual(wake.status_code, 200)
        self.assertEqual(wake.json()["source"], "wake-greeting")
        self.assertIn("Hey Chatbot", wake.json()["reply"])
        self.assertEqual(self.client.get("/discussions", headers={"Authorization": f"Bearer {token}"}).json()["discussions"], [])

        chg = self.client.post(
            "/auth/change-password",
            headers={"Authorization": f"Bearer {token}"},
            json={"currentPassword": "StrongPassword123!", "newPassword": "UpdatedPassword456!"},
        )
        self.assertEqual(chg.status_code, 200)
        login_ok = self.client.post(
            "/auth/login",
            json={"identifier": "wake-user", "password": "UpdatedPassword456!"},
        )
        self.assertEqual(login_ok.status_code, 200)

    def test_google_oauth_flat_and_web_json_scopes_and_diagnostics(self) -> None:
        from urllib.parse import parse_qs, urlparse
        from security import describe_google_oauth_status

        flat_cfg = json.dumps(
            {
                "client_id": "flat-web-client.apps.googleusercontent.com",
                "client_secret": "flat-secret-never-logged",
                "redirect_uris": ["https://hey-chatbot-backend.onrender.com/auth/google/callback"],
            }
        )
        with patch.dict(os.environ, {"GOOGLE_OAUTH_CLIENT": flat_cfg}, clear=False):
            diag = describe_google_oauth_status("https://hey-chatbot-backend.onrender.com/auth/google/callback")
            self.assertTrue(diag["webFlowReady"])
            self.assertEqual(diag["jsonFormat"], "flat-json")
            self.assertTrue(diag["redirectUriInJson"])
            self.assertNotIn("flat-secret-never-logged", json.dumps(diag))

            cfg = self.client.get("/auth/google/config")
            self.assertEqual(cfg.status_code, 200)
            self.assertEqual(cfg.json()["jsonFormat"], "flat-json")
            self.assertNotIn("flat-secret-never-logged", cfg.text)

            start = self.client.get(
                "/auth/google/start",
                params={"platform": "mobile"},
                follow_redirects=False,
            )
            self.assertEqual(start.status_code, 302)
            q = parse_qs(urlparse(start.headers["location"]).query)
            scopes = q["scope"][0]
            self.assertIn("https://www.googleapis.com/auth/gmail.readonly", scopes)
            self.assertIn("https://www.googleapis.com/auth/gmail.compose", scopes)
            self.assertIn("https://www.googleapis.com/auth/calendar.readonly", scopes)
            state_val = q["state"][0]

            fake_token_resp = MagicMock(ok=True, status_code=200)
            fake_token_resp.json.return_value = {
                "id_token": "fake-google-id-token",
                "access_token": "ya29.test-access-token",
                "refresh_token": "1//test-refresh-token",
                "scope": scopes,
                "expires_in": 3600,
            }
            with patch("app.requests.post", return_value=fake_token_resp), patch(
                "app.id_token.verify_oauth2_token",
                return_value={
                    "aud": "flat-web-client.apps.googleusercontent.com",
                    "email": "calendar.user@gmail.com",
                    "email_verified": True,
                    "name": "Calendar User",
                },
            ):
                cb = self.client.get(
                    "/auth/google/callback",
                    params={"code": "google-code-scopes", "state": state_val},
                )
            self.assertEqual(cb.status_code, 200)
            saved_user = self.app.state.store.get_user_by_email("calendar.user@gmail.com")
            self.assertIsNotNone(saved_user)
            toks = self.app.state.store.get_user_google_tokens(saved_user["userId"])
            self.assertIsNotNone(toks)
            self.assertEqual(toks["refresh_token"], "1//test-refresh-token")

    def test_signed_session_survives_ephemeral_db_restart(self) -> None:
        token = self._signup_token("app_stay_logged")
        with self.app.state.store._connect() as conn:
            conn.execute("DELETE FROM users WHERE user_id = ?", ("app_stay_logged",))
        self.assertIsNone(self.app.state.store.get_user_by_id("app_stay_logged"))

        prof = self.client.get("/auth/profile", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(prof.status_code, 200)
        self.assertEqual(prof.json()["profile"]["email"], "app_stay_logged@example.com")
        self.assertIsNotNone(self.app.state.store.get_user_by_id("app_stay_logged"))


if __name__ == "__main__":
    unittest.main()


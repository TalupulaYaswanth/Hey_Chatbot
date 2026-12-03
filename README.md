# Hey Chatbot — Hybrid AWS, Windows & Android AI Co-Pilot

Monorepo for **Hey Chatbot** (`ap-south-1`), combining a security-hardened AWS serverless backend, a Windows 10/11 desktop co-pilot (`HeyChatbot.exe`), and an Android companion APK (`mobile-android/`).

## Repository Layout

- [bootstrap-ec2.sh](file:///d:/aws_project/aws_p1/bootstrap-ec2.sh) — Ubuntu 24.04 (`t3.small`) EC2 bootstrap script installing Python 3.12, AWS CLI v2, AWS SAM CLI, and Docker.
- [cloud-backend/](file:///d:/aws_project/aws_p1/cloud-backend/template.yaml) — AWS SAM template and Python 3.12 Lambdas (`ws_handler.py`, `gmail_triage.py`, `calendar_sync.py`), DynamoDB (`HeyChatbotState` with SSE-KMS and 24h TTL), Secrets Manager (`GEMINI_API_KEY`, `GOOGLE_OAUTH_CLIENT`, `WEBSOCKET_AUTH_TOKEN`), API Gateway WebSocket + HTTP API, and 15-minute EventBridge Scheduler.
- [desktop-client/](file:///d:/aws_project/aws_p1/desktop-client/main.py) — Windows system-tray client (`pystray`) with offline wake-word gate (`openWakeWord`), Gemini Live (`gemini-3.8-live`), Screen Mentor with privacy auto-pause (`mss` + `Pillow`), Windows Credential Manager (`keyring`), SQLite + APScheduler meeting auto-launcher, `winotify` toast alerts, and `Ctrl+Shift+M` Emergency Privacy Kill Switch.
- [mobile-android/](file:///d:/aws_project/aws_p1/mobile-android/README.md) — Kotlin + Jetpack Compose Android companion app storing per-user tokens in Android Keystore (`EncryptedSharedPreferences`) and building to an installable APK.
- [Jenkinsfile](file:///d:/aws_project/aws_p1/Jenkinsfile) — Multi-stage CI/CD pipeline running tests, SAM lint/deploy, Windows `.exe` packaging, and Android `.apk` builds.

## Security Model

- **Shared Gemini API key protection:** `GEMINI_API_KEY` stays strictly in AWS Secrets Manager (`hey-chatbot/GEMINI_API_KEY`). Authenticated clients request short-lived, single-use ephemeral tokens via WebSocket (`get_gemini_token`), so no user receives your master key.
- **Per-user Email & Calendar login:** Every laptop and Android user signs into their own Gmail & Google Calendar on first launch and stores tokens locally in Windows Credential Manager or Android Keystore (`EncryptedSharedPreferences`).
- **Offline audio & screen privacy:** Zero mic audio leaves the laptop until wake-word score > 0.5 or Push-to-Talk; screen streaming auto-pauses on sensitive window titles (`Password`, `Bitwarden`, `1Password`, `Bank`, `UPI`, `.env`, `Credentials`, `InPrivate`, `Incognito`, `WhatsApp`).

## Quick Start

### 1. Deploy Cloud Backend (`ap-south-1`)

```bash
cd cloud-backend
sam build && sam deploy --guided
```

Populate Secrets Manager after deployment:

```bash
aws secretsmanager put-secret-value \
  --region ap-south-1 \
  --secret-id hey-chatbot/GEMINI_API_KEY \
  --secret-string "YOUR_GEMINI_DEVELOPER_API_KEY"
```

### 2. Build Portable Windows Laptop EXE

```powershell
cd desktop-client
.\build_windows_installer.ps1
```

### 3. Build Android Mobile APK

You do **not** need to download Android Studio or Python build tools locally—push to GitHub and [ci-build-and-deploy.yml](file:///d:/aws_project/aws_p1/.github/workflows/ci-build-and-deploy.yml) automatically tests everything, builds both `HeyChatbot-Android-APK` (`app-debug.apk`) and `HeyChatbot-Windows-EXE` (`HeyChatbot.exe`), and deploys `cloud-backend/` to `ap-south-1` / EC2.

Or build locally with Android SDK:

```powershell
cd mobile-android
.\gradlew.bat assembleDebug
```

### 4. GitHub Actions & Jenkins CI/CD Setup

- **GitHub Actions (recommended, zero local downloads):** Push to GitHub, add `AWS_ROLE_TO_ASSUME` (or `AWS_ACCESS_KEY_ID` + `AWS_SECRET_ACCESS_KEY`) and optional `EC2_INSTANCE_ID` in GitHub Repository Secrets/Variables, then download `HeyChatbot-Android-APK` and `HeyChatbot-Windows-EXE` from the workflow run's **Artifacts** section.
- **Jenkins:** Create a **Pipeline** job pointing to [Jenkinsfile](file:///d:/aws_project/aws_p1/Jenkinsfile).

# Hey Chatbot — Render, Windows & Android AI Co-Pilot (with Future AWS Support)

Monorepo for **Hey Chatbot**, featuring a Render-ready FastAPI + WebSocket backend ([render-backend/](file:///d:/aws_project/aws_p1/render-backend/app.py)), a Windows 10/11 desktop co-pilot (`HeyChatbot.exe`), an Android companion APK (`mobile-android/`), and optional AWS SAM / Terraform / Ansible definitions kept in place for future AWS deployment (`ap-south-1`).

## Repository Layout

- [docs/](file:///d:/aws_project/aws_p1/docs/index.html) — Responsive web landing page & download portal (deployable directly via **GitHub Pages** `/docs`, Render, Netlify, or Vercel, and also served at `/` by `render-backend/`) with interactive Charts/Alarms/Sound-Orb preview and 1-click APK/EXE download buttons.
- [render.yaml](file:///d:/aws_project/aws_p1/render.yaml) & [render-backend/](file:///d:/aws_project/aws_p1/render-backend/app.py) — Active Render Web Service (`FastAPI + Uvicorn`) serving `/health`, `/auth/*`, WebSockets (`/ws` and `/`), `/gmail-webhook`, and `/calendar/sync` over SQLite with zero AWS dependencies.
- [cloud-backend/](file:///d:/aws_project/aws_p1/cloud-backend/template.yaml) & [bootstrap-ec2.sh](file:///d:/aws_project/aws_p1/bootstrap-ec2.sh) — Preserved AWS SAM Lambdas, DynamoDB, Secrets Manager, and EC2/Terraform/Ansible automation for future AWS deployment.
- [desktop-client/](file:///d:/aws_project/aws_p1/desktop-client/main.py) — Windows system-tray client (`pystray`) with offline wake-word gate (`openWakeWord`), Gemini Live (`gemini-3.8-live`), Screen Mentor with privacy auto-pause (`mss` + `Pillow`), Windows Credential Manager (`keyring`), SQLite + APScheduler meeting auto-launcher, `winotify` toast alerts, and `Ctrl+Shift+M` Emergency Privacy Kill Switch.
- [mobile-android/](file:///d:/aws_project/aws_p1/mobile-android/README.md) — Kotlin + Jetpack Compose Android companion app storing per-user tokens in Android Keystore (`EncryptedSharedPreferences`) and building to an installable APK.
- [Jenkinsfile](file:///d:/aws_project/aws_p1/Jenkinsfile) — Multi-stage CI/CD pipeline running tests, SAM lint/deploy, Windows `.exe` packaging, and Android `.apk` builds.

## Security Model

- **Shared Gemini API key protection:** `GEMINI_API_KEY` stays strictly in AWS Secrets Manager (`hey-chatbot/GEMINI_API_KEY`). Authenticated clients request short-lived, single-use ephemeral tokens via WebSocket (`get_gemini_token`), so no user receives your master key.
- **Per-user Email & Calendar login:** Every laptop and Android user signs into their own Gmail & Google Calendar on first launch and stores tokens locally in Windows Credential Manager or Android Keystore (`EncryptedSharedPreferences`).
- **Offline audio & screen privacy:** Zero mic audio leaves the laptop until wake-word score > 0.5 or Push-to-Talk; screen streaming auto-pauses on sensitive window titles (`Password`, `Bitwarden`, `1Password`, `Bank`, `UPI`, `.env`, `Credentials`, `InPrivate`, `Incognito`, `WhatsApp`).

## Quick Start

### 1. Deploy Backend to Render (Recommended for Submission)

1. Push this repository to GitHub (`main`), open [Render Dashboard](https://dashboard.render.com/), and click **New + -> Blueprint**.
2. Select `TalupulaYaswanth/Hey_Chatbot` — Render reads [render.yaml](file:///d:/aws_project/aws_p1/render.yaml), builds `render-backend/`, auto-generates `WEBSOCKET_AUTH_TOKEN`, and exposes:
   - Health URL: `https://<your-service>.onrender.com/health`
   - HTTP Auth URL (for Mobile & Desktop settings): `https://<your-service>.onrender.com`
   - WebSocket URL (for Mobile & Desktop settings): `wss://<your-service>.onrender.com/ws`
3. In Render **Environment**, set `GEMINI_API_KEY` (and optional `GOOGLE_OAUTH_CLIENT` JSON) whenever ready. Copy `WEBSOCKET_AUTH_TOKEN` from Render **Environment** into the app's WS Auth Token field.

### 2. Optional Future AWS Deployment (`ap-south-1`)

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

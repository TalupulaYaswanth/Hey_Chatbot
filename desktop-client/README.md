# Hey Chatbot — Windows Desktop Client

Windows co-pilot client connecting to the AWS API Gateway WebSocket backend (`ap-south-1`).

## 1. Store Credentials in Windows Credential Manager

Never create `.env` files with plaintext secrets. Store credentials directly in Windows Credential Manager:

```powershell
cd d:\aws_project\aws_p1\desktop-client
python -m security.vault `
  --ws-token "YOUR_WEBSOCKET_AUTH_TOKEN" `
  --ws-url "wss://YOUR_API_ID.execute-api.ap-south-1.amazonaws.com/prod" `
  --google-refresh-token "YOUR_GOOGLE_REFRESH_TOKEN" `
  --gemini-api-key "YOUR_GEMINI_API_KEY"
```

## 2. PyInstaller Build for Windows Startup

Build a standalone background executable (`dist\HeyChatbot.exe`):

```powershell
cd d:\aws_project\aws_p1\desktop-client
pyinstaller --noconfirm --onefile --windowed --name HeyChatbot `
  --hidden-import=keyring.backends.Windows `
  --hidden-import=pystray._win32 `
  main.py
```

To launch automatically at Windows sign-in, copy a shortcut to `dist\HeyChatbot.exe` into `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup` (or open `Win+R` -> `shell:startup`).

# Hey Chatbot — Android Mobile Client (APK)

Companion Android app (Kotlin + Jetpack Compose) so users can install an APK on their phone while keeping each user's Email & Calendar credentials inside Android Keystore (`EncryptedSharedPreferences`) and keeping the shared `GEMINI_API_KEY` strictly on AWS.

## Build the Installable APK

1. Install the Android CLI and SDK (if not already installed):
   - Windows:
     ```cmd
     curl -fsSL https://dl.google.com/android/cli/latest/windows_x86_64/install.cmd -o "%TEMP%\i.cmd" && "%TEMP%\i.cmd"
     android sdk install platforms/android-35 build-tools/35.0.0
     ```
2. Generate the Gradle wrapper or open `mobile-android/` in Android Studio, then build the APK:
   ```powershell
   cd d:\aws_project\aws_p1\mobile-android
   .\gradlew.bat assembleDebug
   ```
   Output APK: `app\build\outputs\apk\debug\app-debug.apk` (or use `.\gradlew.bat assembleRelease` with your signing keystore for distribution).
3. Install onto a connected Android device:
   ```powershell
   android install --apks=app\build\outputs\apk\debug\app-debug.apk
   ```
   Or copy `app-debug.apk` / signed `app-release.apk` directly to any Android phone and tap to install.

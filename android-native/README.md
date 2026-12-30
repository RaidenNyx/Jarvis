# J.A.R.V.I.S. Native Android App (Phase 3 · Background Wake, Widget & Firebase Ready)

Native **Kotlin + Jetpack Compose + Material 3** Android client for J.A.R.V.I.S., connecting directly to the live backend at `https://jarvis-hud.cloud.run` over encrypted HTTPS + WSS.

> Debug builds use `applicationIdSuffix = ".native"` (`com.raidennyx.jarvis.native`), so they install **side-by-side** alongside the existing v1.5.1 TWA (`com.raidennyx.jarvis`) in `../android/`.

## Implemented in Phase 3 (`2.0.0-alpha3`)
- **Background Foreground Wake-Word Service** (`JarvisWakeService.kt`):
  - Android 14+ compliant `FOREGROUND_SERVICE_MICROPHONE` service with ongoing low-priority notification and **Stop** action.
  - Listens for your wake word (`Hey Jarvis`, Japanese katakana/hiragana aliases, or custom wake word) while the app is minimized/backgrounded, automatically pauses when `MainActivity` is open, and launches Jarvis directly with the captured command (`ACTION_WAKE_COMMAND`).
- **Home-Screen Voice Widget** (`JarvisVoiceWidget.kt`):
  - Dark graphite pill widget with one-tap **Speak** (`ACTION_LISTEN`), **Briefing** (`ACTION_BRIEFING`), and **Studio** (`ACTION_STUDIO`) actions.
- **Firebase Auth, Firestore (`jarvis-db`) & FCM Push Drop-In**:
  - Real `CloudFirebaseManager.kt` + `JarvisMessagingService.kt` matching `jarvis/web/firebase-client.js` collections (`memories`, `notes`, `reminders` filtered by `ownerId == uid`) and syncing cloud memories back to the agent (`sync_cloud_memories`).
  - Conditionally applies `com.google.gms.google-services` only when `app/google-services.json` is present, so builds stay clean immediately.

## Activating Firebase Google Sign-In & FCM Push
1. Open **Firebase Console** for project **`inspired-superstate-ftpdm`**.
2. Add an Android app with package name `com.raidennyx.jarvis.native` (debug) and/or `com.raidennyx.jarvis` (release), registering the certificate SHA-1 fingerprints (also one-tap copyable inside **Settings → Google Account, Cloud Sync & FCM**):
   - **Debug SHA-1**: `BD:31:3C:35:62:43:3B:61:83:E0:69:C5:11:DF:82:1D:F6:07:6E:35`
   - **Release SHA-1**: `D1:0F:BC:B3:CA:90:9D:07:72:B2:B1:51:74:8B:AC:C0:E5:43:E5:FB`
3. Download `google-services.json`, place it in `android-native/app/google-services.json`, and rebuild the APK.
4. For server-initiated FCM background pushes, wire `firebase-admin` on the backend to send to the device tokens stored by `JarvisMessagingService`.

## Previous Phase 2 Highlights
- **5-Tab Material 3 UI** (`HUD`, `Studio`, `Systems`, `Archive`, `Settings`) + floating mini-player bar.
- **Classic Graphite ↔ Anime Pearl-Sakura** animated theme with drifting sakura petals + automatic English ↔ Japanese switch.
- **Gemini Live Voice** (`/ws/live`, 16 kHz AEC/NS `AudioRecord` + 24 kHz `AudioTrack` barge-in), **Cloud TTS** with native fallback, 18 languages, 8 presets.
- **Music Studio (Lyria 4 Direct)** with Remix mode, local persistent cache, Media3 ExoPlayer seek bar, lyrics viewer, and `MediaStore` Downloads export.
- **In-app YouTube player** (`youtube-nocookie.com`), inline image grids, source chips, file attachments, Share-to-Jarvis, launcher shortcuts, AES-256-GCM encrypted multi-provider vault, offline queue, and Desktop Companion PC pairing.

## Build (Debug APK)
```bash
ANDROID_SDK_ROOT=/opt/android-sdk ANDROID_HOME=/opt/android-sdk gradle --no-daemon assembleDebug
```
Output: `app/build/outputs/apk/debug/app-debug.apk`

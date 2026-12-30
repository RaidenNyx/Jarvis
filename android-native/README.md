# J.A.R.V.I.S. Native Android (Phase 1)

Native Kotlin + Jetpack Compose Android client connecting directly to the live Jarvis Cloud Run backend (`https://jarvis-hud.cloud.run`).

- Kept separate from `android/` (the v1.5.1 Trusted Web Activity APK) so both stay intact during Phases 1–3.
- Debug builds use `applicationIdSuffix = ".native"` (`com.raidennyx.jarvis.native`) so you can install it side-by-side alongside the v1.5.1 TWA.
- Release builds reuse the existing `~/.jarvis-android/keystore.properties` signing config for `com.raidennyx.jarvis`.

## Phase 1 Included
- Classic Graphite & Anime Pearl-Sakura Compose themes (toggle auto-switches `en-GB` ↔ `ja-JP` and syncs `/ws`).
- Real-time OkHttp `/ws` client with encrypted `jarvis_sid` cookie persistence and exponential reconnect backoff.
- Animated Compose voice core orb, streaming chat (`TEXT_BLOCK_DELTA`), tool activity, and approve/deny permission cards (`REQUIRE_USER_CONFIRM`).
- Native Android `SpeechRecognizer` push-to-talk + `TextToSpeech` voice output.
- Systems tab (live CPU/RAM/Disk vitals, countdown timers, reminders CRUD) & Archive tab (notes and memories CRUD).
- Android Keystore (`EncryptedSharedPreferences` AES-256-GCM) API key vault + server health check.

## Build
```bash
ANDROID_SDK_ROOT=/opt/android-sdk gradle -I ~/.jarvis-android/mirror.init.gradle assembleDebug
```
Output APK: `app/build/outputs/apk/debug/app-debug.apk`

# J.A.R.V.I.S. Native Android App (Phase 2 · Full Website Parity)

Native **Kotlin + Jetpack Compose + Material 3** Android client for J.A.R.V.I.S., connecting directly to the live backend at `https://jarvis-hud.cloud.run` over encrypted HTTPS + WSS.

> Debug builds use `applicationIdSuffix = ".native"` (`com.raidennyx.jarvis.native`), so they install **side-by-side** alongside the existing v1.5.1 TWA (`com.raidennyx.jarvis`) in `../android/`.

## Implemented in Phase 2 (`2.0.0-alpha2`)
- **5-Tab Clean Material 3 UI**: `HUD`, `Studio`, `Systems`, `Archive`, and `Settings` + persistent floating **Mini-Player Bar** above the bottom navigation bar.
- **Dual Animated Themes**: Smooth **Classic Graphite** (cyan/indigo) ↔ **Anime Pearl-Sakura** (floating sakura petals canvas + automatic English ↔ Japanese language & voice preset switch).
- **Voice & Gemini Live**:
  - Bidirectional **Gemini Live Voice** (`/ws/live`) with native `AudioRecord` (16 kHz PCM16 + hardware AEC & NoiseSuppressor) and `AudioTrack` (24 kHz PCM16 + barge-in flush).
  - **Cloud TTS** (`/api/voice/tts`: Edge Neural / Gemini / OpenAI / DashScope) with automatic native Android `TextToSpeech` fallback, **18 languages**, **8 voice presets**, rate/pitch sliders, and Test Voice preview.
  - Push-to-talk + in-app **Wake Word** (`Hey Jarvis` / Japanese katakana aliases / custom wake word) + auto-listen + voice approvals (`approve`/`はい`, `deny`/`いいえ`).
- **Music Studio (Lyria 4 Direct)**:
  - Compose & multi-turn **Remix** (`lyria-4`, `lyria-3.5`, `lyria-3-clip-preview`; WAV restricted to `lyria-4`).
  - Persistent local cache (`StudioMusicStore`, surviving Cloud Run cold starts), **Media3 ExoPlayer** playback with seek bar, lyrics viewer, `MediaStore` Save-to-Downloads (`Downloads/Jarvis/`), and delete.
- **In-App Video Player & Rich Chat**:
  - Minimizable / maximizable YouTube `WebView` player (`youtube-nocookie.com`) with queue Prev/Next and external `ACTION_VIEW` handoff.
  - Inline image grids (Coil `AsyncImage`), tappable web `SourceChip` links, embedded Lyria track cards, `LaunchAction` cards (Copy Prompt + Open), tool traces, LaTeX math cleanup, local chat history, and offline message queue.
- **Files, Intents & Shortcuts**:
  - Multi-file & image upload (`POST /api/attachments`, max 5 files / 8 MB each).
  - Android **Share-to-Jarvis** (`ACTION_SEND` `text/plain` and `image/*`).
  - App launcher shortcuts: **Talk to Jarvis** and **Daily Briefing**.
- **Systems & Archive**:
  - Live CPU/RAM/Disk telemetry, server specs, countdown timers (`+1m`, `+5m`, `+15m`, custom duration, local notifications), and reminders CRUD.
  - Segmented `Notes`, `Memory`, `Tasks`, and color-coded `Log` views with search filter.
- **Grouped Settings & Encrypted Vault**:
  - AES-256-GCM `EncryptedSharedPreferences` vault for `gemini`, `openai`, `anthropic`, `deepseek`, `dashscope`, and `tavily` keys with multi-key silent restore on reconnect, Clear Keys, and non-secret JSON Export/Import.
  - Desktop Companion PC pairing (`PAIR PC`, `REVOKE`, Copy command) and local alert test.

## Phase 3 Roadmap (Not Yet Bundled)
- **Native Firebase Google Sign-In & FCM background push** require adding `google-services.json` and registering the Android SHA-1 fingerprint in Firebase Console.
- Background foreground-service wake word & home-screen voice widget.

## Build (Debug APK)
```bash
ANDROID_SDK_ROOT=/opt/android-sdk ANDROID_HOME=/opt/android-sdk gradle --no-daemon assembleDebug
```
Output: `app/build/outputs/apk/debug/app-debug.apk`

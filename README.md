# J.A.R.V.I.S.

**Live Demo:** [jarvis-hud.cloud.run](https://jarvis-hud.cloud.run)

A voice-enabled personal AI assistant with a modern, movie-inspired holographic HUD powered by **AgentScope 2.0**.

Jarvis runs locally or on **Google Cloud Run** with a real-time WebSocket event stream, desktop & mobile voice support, British/male voice tuning (plus **Google Gemini TTS**), an inbuilt **YouTube & Spotify music player** (including Spotify **Liked Songs** & personal playlists), zero-key live **breaking news**, **weather**, and **image search**, **Firebase Auth + Firestore** sync, multi-provider LLM support, and an offline **Local Command Mode** so it works immediately out of the box.

## Features

- **Modern Holographic HUD**:
  - Frosted obsidian-and-cyan optical interface with a 60fps audio-reactive canvas core (`STANDBY`, `LISTENING`, `PROCESSING`, `EXECUTING`, `SPEAKING`, `AWAITING APPROVAL`, `ALERT`)
  - Minimal main stage — full conversation history lives strictly inside **ARCHIVE → CHAT** (alongside **TASKS**, **MEM**, **NOTES**, and **LOG**)
  - Left-rail glass **TELEMETRY** card (`CPU` / `MEM` / `DISK` bars + active timer pill) on desktop, paired with the docked music player below it
  - Streamlined floating voice dock (**WAKE** · **MIC** · **VOICE** · **STOP** when busy) and rounded command capsule
  - Responsive mobile layout (`390×844` friendly) that automatically moves the music player above the voice dock
- **Voice Pipeline (Desktop & Mobile Safe)**:
  - Push-to-talk (tap the orb, press `Space`, or click **MIC**) and continuous wake-word detection (`"Hey Jarvis…"`, customizable)
  - Barge-in / interruption (speak over Jarvis or press `Esc` / **STOP**)
  - Hands-free voice confirmations (`"approve"` / `"always allow"` / `"deny"`)
  - **Speech Output (TTS)**:
    - **Google Gemini TTS** (`gemini-3.8-flash-lite-tts` via `v1beta`, male voice **`Charon`**)
    - **OpenAI TTS** (`gpt-4o-mini-tts`, voice `onyx`)
    - **DashScope Qwen TTS** (`qwen3-tts-flash`)
    - **Browser SpeechSynthesis** (zero-key fallback with British/male voice ranking + streaming sentence-by-sentence playback)
  - Optional speech transcription endpoint (`POST /api/voice/stt`) using OpenAI Whisper
- **Inbuilt Music Player (YouTube & Spotify)**:
  - Glass player docked under telemetry on desktop (or above the voice dock on mobile) with album art, animated equalizer pulse, click-to-seek progress bar, **volume slider + mute**, **VID** video preview toggle, external link, and transport controls
  - **YouTube** (zero-key playback via YouTube IFrame Player API, optional `YOUTUBE_API_KEY` for Data API v3 search, plus optional Google **Link YouTube** `youtube.readonly` scope)
  - **Spotify** (browser-side **OAuth 2.0 PKCE** — no client secret required):
    - Supports single-track search, **Liked Songs** (`GET /v1/me/tracks`), **personal playlists** (`GET /v1/me/playlists` + `/items`), **shuffle**, and continuous queue playback via the Web Playback SDK (Premium) or official Spotify Embed fallback (Free / mobile)
    - Voice/text controls: *"Play Elden Ring main theme"*, *"Play songs from my Liked Songs playlist on Spotify"*, *"Shuffle my workout playlist"*, *"Pause"*, *"Skip"*, *"Previous"*, *"Stop"*, *"Mute"*
- **AgentScope 2.0 Core & Multi-Provider LLMs**:
  - Uses `Agent`, `Toolkit`, `AgentState`, `PermissionContext`, `UserConfirmResultEvent`, and live `AgentEvent` streaming
  - Supports **Google Gemini** (`gemini-3.5-flash-lite` default with `thinking_level: "MINIMAL"` and thought-signature restoration), **OpenAI** (and compatible APIs), **Anthropic**, **Alibaba DashScope**, **DeepSeek**, and **local Ollama**
  - Auto-detects key prefixes (`AQ.…` / `AIza…` for Gemini, `sk-ant-…` for Anthropic, `sk-…` for OpenAI) and guards against provider mismatches
  - Optional compact tool mode (`JARVIS_COMPACT_TOOLS=1`) to reduce token usage on serverless deployments
  - Human-in-the-loop permission prompts for file edits, writes, and shell execution (`default`, `accept_edits`, `explore`, `bypass`)
- **Personal Assistant Tools & Cloud Sync**:
  - Zero-key **breaking news** (Google News RSS), **weather** (Open-Meteo with geocoding cache), **image search** (Wikipedia / Wikimedia Commons rendered inline in `#live-media` and **ARCHIVE → CHAT**), **web search** (DuckDuckGo Instant Answer API), SSRF-safe URL fetching, and AST-based calculator
  - Live system vitals (`psutil`), countdown timers, reminders (`in 15m`, `18:30`, ISO timestamps), notes, and long-term memory
  - Local persistence via SQLite (`data/jarvis.db`) with automatic JSON fallback when `libsqlite3` is unavailable
  - Optional **Firebase Auth (Google Sign-In) + Firestore Enterprise** sync (`memories`, `notes`, `reminders`) — voice/chat saves mirror directly to Firestore with multi-tab deduplication
- **Zero-Key Local Command Mode**: Works immediately before adding any API key (greetings, time, diagnostics, weather, news, images, YouTube/Spotify music & controls, math, timers, reminders, notes, memory, and web search).

## Quick Start

```bash
# Install dependencies (Python 3.12+)
uv sync

# Launch the Jarvis HUD server (http://127.0.0.1:8000)
uv run python main.py
```

Or use the CLI script / flags:

```bash
# Launch without auto-opening a browser on a custom port
uv run jarvis --port 8080 --no-browser

# Run interactive terminal mode
uv run jarvis --cli
```

> **Voice tip**: Use Chrome, Edge, or Safari for built-in Web Speech recognition (`SpeechRecognition`). On mobile, tap the orb for push-to-talk (mobile browsers restrict continuous wake-word listening).

## Configuration

Copy `.env.example` to `.env` (or configure keys live inside the HUD **Settings** drawer):

```bash
cp .env.example .env
```

Supported environment variables:

| Variable | Provider / Feature | Default |
| --- | --- | --- |
| `GEMINI_API_KEY` | Google Gemini (`AQ.…` or `AIza…`) | `gemini-3.5-flash-lite` (TTS: `gemini-3.8-flash-lite-tts` / `Charon`) |
| `OPENAI_API_KEY` | OpenAI / compatible (+ optional `OPENAI_BASE_URL`) | `gpt-4o-mini` (TTS: `onyx`) |
| `ANTHROPIC_API_KEY` | Anthropic (Claude) | `claude-sonnet-4-5` |
| `DASHSCOPE_API_KEY` | Alibaba DashScope (Qwen) | `qwen-plus` |
| `DEEPSEEK_API_KEY` | DeepSeek | `deepseek-chat` |
| `OLLAMA_HOST` / `OLLAMA_MODEL` | Local Ollama | `qwen2.5:7b` |
| `YOUTUBE_API_KEY` | Optional YouTube Data API v3 search | Falls back to zero-key search |
| `JARVIS_COMPACT_TOOLS` | Omit coding/workspace tools to trim tokens (`1`/`true`) | `0` |

API keys are stored with `SecretStr` and never echoed back by `/api/config` or `/api/status`.

### Connecting Spotify (Optional)
1. Create an app in the [Spotify Developer Dashboard](https://developer.spotify.com/dashboard).
2. Add the **exact** Redirect URI shown in **Settings → COPY** (with trailing `/`, e.g. `https://jarvis-hud.cloud.run/`), check **Web API** + **Web Playback SDK**, and click **Save**.
3. While in Development Mode, add your Spotify email under **User Management**.
4. Paste your public **Spotify App Client ID** in **Settings** and click **CONNECT** (grants playback, Liked Songs, and playlist read scopes).

### Firebase / Firestore Sync (Optional)
Copy the template configs locally and fill in your own Firebase Web App details (the real files are gitignored):

```bash
cp firebase-applet-config.example.json firebase-applet-config.json
cp .firebaserc.example .firebaserc
```

Deploy `firestore.rules` to your Firestore database to enforce per-user document isolation (`memories`, `notes`, `reminders`).

> **Security**: `.env`, `data/`, `vendor/`, `firebase-applet-config.json`, and `.firebaserc` are gitignored so credentials and local runtime state are never committed.

## Architecture

```
jarvis/
├── asgi.py            # Cloud Run / uvicorn entrypoint
├── config.py          # JarvisConfig, SecretStr handling, AQ./AIza prefix detection & .env persistence
├── providers.py       # AgentScope 2.0 ChatModel factory, Gemini schema & thought-signature fixes
├── store.py           # Thread-safe SQLite store with JSON fallback (memories, notes, reminders, sessions)
├── telemetry.py       # psutil host vitals & countdown TimerManager
├── tools.py           # JarvisTool, safe AST calc, SSRF-safe fetch, news/weather/images/music & builtins
├── voice.py           # Gemini (Charon), OpenAI, and DashScope TTS + OpenAI Whisper STT adapters
├── local_fallback.py  # Offline Local Command Mode router
├── agent.py           # JarvisAgent wrapping AgentScope 2.0 Agent & confirmation flow
├── server.py          # Starlette WebSocket + REST server with background watcher & Firebase config endpoint
├── cli.py             # Rich CLI launcher (HUD server & --cli terminal mode)
└── web/
    ├── index.html          # Modern spatial HUD shell & left-rail layout
    ├── styles.css          # Frosted glass obsidian/cyan theme & responsive mobile styles
    ├── app.js              # Orb canvas, voice pipeline, WS client, Archive & Firestore mirroring
    ├── music-player.js     # YouTube IFrame API & Spotify OAuth PKCE / SDK / Embed player
    └── firebase-client.js  # Firebase Auth (Google + YouTube scope) & Firestore realtime sync
```

## Development & Tests

```bash
# Run Python unit tests
uv run pytest -v

# Check frontend JavaScript syntax
node --check jarvis/web/app.js
node --check jarvis/web/music-player.js
node --check jarvis/web/firebase-client.js
```

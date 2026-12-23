<div align="center">

<a href="https://jarvis-hud.cloud.run">
  <img src="assets/jarvis-hero.svg" width="100%" alt="J.A.R.V.I.S. — Voice-Enabled Personal AI Assistant HUD" />
</a>

<br />

<p>
  <a href="https://jarvis-hud.cloud.run"><img src="https://img.shields.io/badge/LIVE_DEMO-jarvis--hud.cloud.run-0a1926?style=for-the-badge&amp;labelColor=050d14&amp;color=38daf8" alt="Live Demo" /></a>
  <a href="https://github.com/RaidenNyx/Jarvis/releases/tag/v1.2.0"><img src="https://img.shields.io/badge/RELEASE-v1.2.0-0a1926?style=for-the-badge&amp;labelColor=050d14&amp;color=2de1a6" alt="Release v1.2.0" /></a>
  <img src="https://img.shields.io/badge/PYTHON-3.12%2B-0a1926?style=for-the-badge&amp;labelColor=050d14&amp;color=38daf8" alt="Python 3.12+" />
  <img src="https://img.shields.io/badge/AGENTSCOPE-2.0-0a1926?style=for-the-badge&amp;labelColor=050d14&amp;color=5ee7ff" alt="AgentScope 2.0" />
  <img src="https://img.shields.io/badge/CLOUD_RUN-LIVE-0a1926?style=for-the-badge&amp;labelColor=050d14&amp;color=f2a93b" alt="Google Cloud Run" />
  <img src="https://img.shields.io/badge/TESTS-21_PASSED-0a1926?style=for-the-badge&amp;labelColor=050d14&amp;color=2de1a6" alt="21 Tests Passing" />
</p>

<p>
  <a href="https://jarvis-hud.cloud.run"><strong>Live Demo</strong></a> ·
  <a href="#capabilities">Capabilities</a> ·
  <a href="#voice--media-commands">Commands</a> ·
  <a href="#quick-start">Quick Start</a> ·
  <a href="#configuration">Configuration</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#releases">Releases</a>
</p>

<p>
  A voice-enabled personal AI assistant with a sleek, movie-inspired holographic HUD powered by <strong>AgentScope 2.0</strong>.<br />
  Runs locally or on <strong>Google Cloud Run</strong> with real-time WebSocket streaming, male British/Gemini TTS, an inbuilt <strong>YouTube &amp; Spotify</strong> music player,<br />
  zero-key news, weather &amp; image search, safe website/app launchers, <strong>Firebase Auth + Firestore</strong> sync, and an offline <strong>Local Command Mode</strong>.
</p>

</div>

<img src="assets/jarvis-divider.svg" width="100%" alt="" />

## Capabilities

<table>
  <tr>
    <td width="50%" valign="top">
      <h3>Holographic HUD &amp; Mobile Layout</h3>
      <ul>
        <li>Frosted obsidian-and-cyan optical interface with a 60fps audio-reactive orb (<code>STANDBY</code>, <code>LISTENING</code>, <code>PROCESSING</code>, <code>EXECUTING</code>, <code>SPEAKING</code>, <code>AWAITING APPROVAL</code>, <code>ALERT</code>)</li>
        <li>Clean main stage — full transcript stays inside <strong>ARCHIVE → CHAT</strong> alongside <strong>TASKS</strong>, <strong>MEM</strong>, <strong>NOTES</strong>, and <strong>LOG</strong></li>
        <li>Left-rail glass <strong>TELEMETRY</strong> card (<code>CPU</code> / <code>MEM</code> / <code>DISK</code> + timer pill) paired with the docked music player on desktop</li>
        <li>Floating voice dock (<strong>WAKE</strong> · <strong>MIC</strong> · <strong>VOICE</strong> · <strong>STOP</strong>) and command capsule with dynamic <code>390×640</code> phone scaling</li>
        <li>Avatar/monogram account chip with unclipped popover menu (<strong>Switch account</strong> + <strong>Sign out</strong>)</li>
        <li><code>Cache-Control: no-store</code> on <code>/</code> and <code>no-cache</code> on <code>/static/*</code> so refreshes always load the latest build</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <h3>Voice Pipeline (Desktop &amp; Mobile)</h3>
      <ul>
        <li>Push-to-talk (tap orb, press <code>Space</code>, or click <strong>MIC</strong>) and continuous wake-word detection (<code>"Hey Jarvis…"</code>, customizable)</li>
        <li>Barge-in interruption (speak over Jarvis or press <code>Esc</code> / <strong>STOP</strong>)</li>
        <li>Hands-free voice confirmations (<code>"approve"</code> / <code>"always allow"</code> / <code>"deny"</code>)</li>
        <li><strong>Google Gemini TTS</strong> — <code>gemini-3.8-flash-lite-tts</code> via <code>v1beta</code>, male voice <strong><code>Charon</code></strong></li>
        <li><strong>OpenAI TTS</strong> (<code>gpt-4o-mini-tts</code>, voice <code>onyx</code>) &amp; <strong>DashScope Qwen TTS</strong> (<code>qwen3-tts-flash</code>)</li>
        <li>Zero-key <strong>Browser SpeechSynthesis</strong> fallback with British/male voice ranking + streaming sentence playback</li>
        <li>Optional Whisper transcription endpoint (<code>POST /api/voice/stt</code>)</li>
      </ul>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>Music Player (YouTube &amp; Spotify)</h3>
      <ul>
        <li>Glass player docked under telemetry on desktop (or above the voice dock on mobile) with album art, equalizer pulse, seek bar, <strong>volume slider + mute</strong>, <strong>VID</strong> toggle, external link &amp; transport controls</li>
        <li><strong>YouTube</strong>: zero-key playback via YouTube IFrame Player API, optional <code>YOUTUBE_API_KEY</code> (Data API v3), uploader-restriction fallback &amp; optional Google <strong>Link YouTube</strong> (<code>youtube.readonly</code>)</li>
        <li><strong>Spotify</strong> (browser-side <strong>OAuth 2.0 PKCE</strong> — no client secret): track search, <strong>Liked Songs</strong> (<code>GET /v1/me/tracks</code>), <strong>personal playlists</strong> (<code>GET /v1/me/playlists</code> + <code>/items</code>), <strong>shuffle</strong> &amp; continuous queue</li>
        <li>Uses the Web Playback SDK (Premium) or official Spotify Embed fallback (Free / mobile)</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <h3>AgentScope 2.0 &amp; Multi-Provider AI</h3>
      <ul>
        <li>Built on <code>Agent</code>, <code>Toolkit</code>, <code>AgentState</code>, <code>PermissionContext</code>, <code>UserConfirmResultEvent</code> &amp; live <code>AgentEvent</code> streaming</li>
        <li><strong>Google Gemini</strong> default (<code>gemini-3.5-flash-lite</code> with <code>thinking_level: "MINIMAL"</code> &amp; thought-signature restoration)</li>
        <li>Also supports <strong>OpenAI</strong> (+ compatible APIs), <strong>Anthropic</strong>, <strong>Alibaba DashScope</strong>, <strong>DeepSeek</strong> &amp; local <strong>Ollama</strong></li>
        <li>Auto-detects key prefixes (<code>AQ.…</code> / <code>AIza…</code> → Gemini, <code>sk-ant-…</code> → Anthropic, <code>sk-…</code> → OpenAI) and guards against provider mismatches</li>
        <li>Compact tool mode (<code>JARVIS_COMPACT_TOOLS=1</code>) trims serverless token overhead</li>
        <li>Permission modes: <code>default</code>, <code>accept_edits</code>, <code>explore</code>, <code>bypass</code></li>
      </ul>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>Tools, Launchers &amp; Local Mode</h3>
      <ul>
        <li>Zero-key <strong>breaking news</strong> (Google News RSS), <strong>weather</strong> (Open-Meteo + geocoding cache), <strong>image search</strong> (Wikipedia / Wikimedia inline in <code>#live-media</code> &amp; <strong>ARCHIVE → CHAT</strong>), <strong>web search</strong> (DuckDuckGo Instant Answer), SSRF-safe URL fetch &amp; AST calculator</li>
        <li><strong>Site &amp; App Launchers</strong>: <code>open_website</code> (strict HTTPS-only, blocks unsafe schemes/localhost/IPs/credentials) &amp; <code>open_app</code> (native deep-link + web fallback pills on web/mobile, allowlisted desktop launching locally)</li>
        <li><code>psutil</code> system vitals, countdown timers, reminders (<code>in 15m</code>, <code>18:30</code>, ISO), notes &amp; long-term memory</li>
        <li><strong>Zero-Key Local Command Mode</strong> works immediately before adding any API key</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <h3>Persistence &amp; Cloud Sync</h3>
      <ul>
        <li>Local thread-safe SQLite store (<code>data/jarvis.db</code>) with automatic JSON fallback when <code>libsqlite3</code> is unavailable</li>
        <li>Optional <strong>Firebase Auth (Google Sign-In) + Firestore Enterprise</strong> sync for <code>memories</code>, <code>notes</code> &amp; <code>reminders</code></li>
        <li>Voice/chat saves mirror directly to Firestore with multi-tab deduplication and live drawer badge counts</li>
        <li>Account switcher uses <code>prompt: "select_account"</code> and clears previous account items when switching UIDs</li>
        <li>API keys stored with <code>SecretStr</code> and never echoed by <code>/api/config</code> or <code>/api/status</code></li>
      </ul>
    </td>
  </tr>
</table>

<img src="assets/jarvis-divider.svg" width="100%" alt="" />

## Voice &amp; Media Commands

| Say or Type | What Happens |
| --- | --- |
| *"Breaking news"* · *"Weather in Tokyo"* | Fetches live RSS headlines or Open-Meteo forecast with zero API keys |
| *"Show me images of Iron Man"* | Renders Wikimedia images inline in the HUD and **ARCHIVE → CHAT** |
| *"Play Elden Ring main theme"* | Starts YouTube playback inside the docked music player |
| *"Play songs from my Liked Songs playlist on Spotify"* | Loads your Spotify Liked Songs queue with shuffle &amp; controls |
| *"Shuffle my workout playlist"* · *"Pause"* · *"Skip"* · *"Mute"* | Controls queue playback, transport, and player volume |
| *"Open YouTube and search lo-fi beats"* · *"Open openai.com"* | Opens safe HTTPS sites in a new tab (with fallback toast if popup-blocked) |
| *"Open WhatsApp"* · *"Launch Spotify"* | Shows one-tap native deep-link + web fallback pills (or launches locally on PC) |
| *"Save a note with the content Buy milk"* · *"Remind me in 15m"* | Saves locally and mirrors straight to Firestore when signed in |
| *"Diagnostics"* · *"Calculate 42 * 18"* | Reports host vitals or runs safe AST math offline |

<img src="assets/jarvis-divider.svg" width="100%" alt="" />

## Quick Start

```bash
# Install dependencies (Python 3.12+)
uv sync

# Launch the Jarvis HUD server (http://127.0.0.1:8000)
uv run python main.py
```

CLI shortcuts:

```bash
# Custom port without auto-opening a browser
uv run jarvis --port 8080 --no-browser

# Interactive terminal mode
uv run jarvis --cli
```

> **Voice & local PC tip**: Use Chrome, Edge, or Safari for built-in Web Speech recognition (`SpeechRecognition`). On mobile, tap the orb for push-to-talk (mobile browsers restrict continuous wake-word listening). Direct launching of raw desktop apps (Calculator, Notepad, File Explorer, Settings) requires running `uv run python main.py` locally; on `jarvis-hud.cloud.run`, websites and apps with URI schemes open via new tabs and one-tap deep-link pills.

<img src="assets/jarvis-divider.svg" width="100%" alt="" />

## Configuration

Copy `.env.example` to `.env` (or configure keys live inside the HUD **Settings** drawer):

```bash
cp .env.example .env
```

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

<details>
  <summary><strong>Connecting Spotify (Optional — OAuth 2.0 PKCE)</strong></summary>
  <br />
  <ol>
    <li>Create an app in the <a href="https://developer.spotify.com/dashboard">Spotify Developer Dashboard</a>.</li>
    <li>Add the <strong>exact</strong> Redirect URI shown in <strong>Settings → COPY</strong> (with trailing <code>/</code>, e.g. <code>https://jarvis-hud.cloud.run/</code>), check <strong>Web API</strong> + <strong>Web Playback SDK</strong>, and click <strong>Save</strong>.</li>
    <li>While in Development Mode, add your Spotify email under <strong>User Management</strong>.</li>
    <li>Paste your public <strong>Spotify App Client ID</strong> in <strong>Settings</strong> and click <strong>CONNECT</strong> (grants playback, Liked Songs, and playlist read scopes — no client secret required).</li>
  </ol>
</details>

<details>
  <summary><strong>Firebase Auth &amp; Firestore Sync (Optional)</strong></summary>
  <br />
  <p>Copy the template configs locally and fill in your own Firebase Web App details (the real files are gitignored):</p>

```bash
cp firebase-applet-config.example.json firebase-applet-config.json
cp .firebaserc.example .firebaserc
```

  <p>Deploy <code>firestore.rules</code> to your Firestore database to enforce per-user document isolation (<code>memories</code>, <code>notes</code>, <code>reminders</code>).</p>
</details>

> **Security**: `.env`, `data/`, `vendor/`, `firebase-applet-config.json`, and `.firebaserc` are gitignored so credentials and local runtime state are never committed. API keys are wrapped in `SecretStr` and never echoed back by `/api/config` or `/api/status`.

<img src="assets/jarvis-divider.svg" width="100%" alt="" />

## Architecture

<img src="assets/jarvis-architecture.svg" width="100%" alt="J.A.R.V.I.S. Real-Time Architecture Diagram" />

<details>
  <summary><strong>Explore Project File Tree</strong></summary>
  <br />

```
assets/
├── jarvis-hero.svg         # Animated holographic banner & reactor orb
├── jarvis-architecture.svg # Animated real-time data-flow diagram
└── jarvis-divider.svg      # Animated hairline section divider
jarvis/
├── asgi.py                 # Cloud Run / uvicorn entrypoint
├── config.py               # JarvisConfig, SecretStr handling, AQ./AIza prefix detection & .env persistence
├── providers.py            # AgentScope 2.0 ChatModel factory, Gemini schema & thought-signature fixes
├── store.py                # Thread-safe SQLite store with JSON fallback (memories, notes, reminders, sessions)
├── telemetry.py            # psutil host vitals & countdown TimerManager
├── tools.py                # JarvisTool, AST calc, SSRF-safe fetch, news/weather/images/music & site/app launchers
├── voice.py                # Gemini (Charon), OpenAI, and DashScope TTS + OpenAI Whisper STT adapters
├── local_fallback.py       # Offline Local Command Mode router
├── agent.py                # JarvisAgent wrapping AgentScope 2.0 Agent & confirmation flow
├── server.py               # Starlette WebSocket + REST server, Cache-Control headers & Firebase config endpoint
├── cli.py                  # Rich CLI launcher (HUD server & --cli terminal mode)
└── web/
    ├── index.html          # Spatial HUD shell, left-rail layout & body-level account popover
    ├── styles.css          # Frosted glass obsidian/cyan theme & responsive mobile breakpoints
    ├── app.js              # Orb canvas, voice pipeline, WS client, launchers, Archive & Firestore mirroring
    ├── music-player.js     # YouTube IFrame API & Spotify OAuth PKCE / SDK / Embed player
    └── firebase-client.js  # Firebase Auth (Google + YouTube scope, select_account) & Firestore realtime sync
```

</details>

<img src="assets/jarvis-divider.svg" width="100%" alt="" />

## Releases

| Version | Highlights |
| --- | --- |
| [**v1.2.0**](https://github.com/RaidenNyx/Jarvis/releases/tag/v1.2.0) *(Latest)* | Mobile player/orb overlap fix, avatar chip + unclipped menu (**Switch account** & **Sign out**), `open_website` / `open_app` launchers, `Cache-Control` headers, PR #1 merge |
| [**v1.1.0**](https://github.com/RaidenNyx/Jarvis/releases/tag/v1.1.0) | Gemini 3.5 Flash-Lite + male `Charon` TTS, YouTube & Spotify music player (Liked Songs, playlists, shuffle, volume/seek), Wikimedia image search, modern frosted HUD, Firestore voice sync |
| [**v1.0.1**](https://github.com/RaidenNyx/Jarvis/releases/tag/v1.0.1) | `AQ.` Gemini key auto-detection, provider/key mismatch guards, unconfigured Ollama ignore & better Gemini hints |
| [**v1.0.0**](https://github.com/RaidenNyx/Jarvis/releases/tag/v1.0.0) | Initial full assistant: AgentScope 2.0, WebSocket HUD, voice/wake word, Local Mode, core tools, Cloud Run + Firebase + Firestore sync |
| [**v0.1.0**](https://github.com/RaidenNyx/Jarvis/releases/tag/v0.1.0) | Initial Python project scaffold |

## Development &amp; Tests

```bash
# Run Python unit & integration tests (21 tests)
uv run pytest -v

# Check frontend JavaScript syntax
node --check jarvis/web/app.js
node --check jarvis/web/music-player.js
node --check jarvis/web/firebase-client.js
```

<img src="assets/jarvis-divider.svg" width="100%" alt="" />

<div align="center">
  <sub><strong>J.A.R.V.I.S.</strong> · Built with AgentScope 2.0 · Hosted on Google Cloud Run · <a href="https://jarvis-hud.cloud.run">jarvis-hud.cloud.run</a> · <a href="https://github.com/RaidenNyx/Jarvis/releases">Releases</a></sub>
</div>

<div align="center">

<a href="https://jarvis-hud.cloud.run">
  <img src="assets/jarvis-hero.svg" width="100%" alt="J.A.R.V.I.S. — Voice-Enabled Personal AI Assistant HUD" />
</a>

<br />

<p>
  <a href="https://jarvis-hud.cloud.run"><img src="https://img.shields.io/badge/LIVE_DEMO-jarvis--hud.cloud.run-0a1926?style=for-the-badge&amp;labelColor=050d14&amp;color=38daf8" alt="Live Demo" /></a>
  <a href="https://jarvis-hud.cloud.run/download/jarvis-v1.5.1.apk"><img src="https://img.shields.io/badge/ANDROID_APK-v1.5.1-0a1926?style=for-the-badge&amp;labelColor=050d14&amp;color=2de1a6" alt="Download Android APK" /></a>
  <a href="https://github.com/RaidenNyx/Jarvis/releases/tag/v1.5.1"><img src="https://img.shields.io/badge/RELEASE-v1.5.1-0a1926?style=for-the-badge&amp;labelColor=050d14&amp;color=2de1a6" alt="Release v1.5.1" /></a>
  <img src="https://img.shields.io/badge/PYTHON-3.12%2B-0a1926?style=for-the-badge&amp;labelColor=050d14&amp;color=38daf8" alt="Python 3.12+" />
  <img src="https://img.shields.io/badge/AGENTSCOPE-2.0-0a1926?style=for-the-badge&amp;labelColor=050d14&amp;color=5ee7ff" alt="AgentScope 2.0" />
  <img src="https://img.shields.io/badge/CLOUD_RUN-LIVE-0a1926?style=for-the-badge&amp;labelColor=050d14&amp;color=f2a93b" alt="Google Cloud Run" />
  <img src="https://img.shields.io/badge/TESTS-65_PASSED-0a1926?style=for-the-badge&amp;labelColor=050d14&amp;color=2de1a6" alt="65 Tests Passing" />
</p>

<p>
  <a href="https://jarvis-hud.cloud.run"><strong>Live Demo</strong></a> ·
  <a href="https://jarvis-hud.cloud.run/download/jarvis-v1.5.1.apk"><strong>Android APK</strong></a> ·
  <a href="#capabilities">Capabilities</a> ·
  <a href="#voice--media-commands">Commands</a> ·
  <a href="#quick-start">Quick Start</a> ·
  <a href="#configuration">Configuration</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#releases">Releases</a>
</p>

<p>
  A voice-enabled personal AI assistant with dual-mode <strong>Classic J.A.R.V.I.S. &amp; Anime Sakura OS</strong> HUD themes powered by <strong>AgentScope 2.0</strong>.<br />
  Runs locally or on <strong>Google Cloud Run</strong> with real-time WebSocket streaming, <strong>Gemini Live bidirectional voice</strong>, <strong>Edge Neural, Gemini, OpenAI &amp; DashScope 18-language TTS voices</strong>, <strong>Lyria 4 persistent Music Studio</strong>, <strong>YouTube &amp; Spotify Embed Controller API</strong>,<br />
  background <strong>VAPID Web Push</strong> reminders, an optional <strong>Desktop Companion Agent</strong>, strict CSP security headers, <strong>Firebase Auth + Firestore</strong> (with zero-knowledge encrypted key vault), and offline <strong>Local Command Mode</strong>.
</p>

</div>

<img src="assets/jarvis-divider.svg" width="100%" alt="" />

## Capabilities

<table>
  <tr>
    <td width="50%" valign="top">
      <h3>Dual-Theme Spatial HUD &amp; Mobile Layout</h3>
      <ul>
        <li><strong>Classic J.A.R.V.I.S. Mode</strong>: Smoked-obsidian studio glass, corner calibration framing, telemetry card, integrated floating command &amp; voice console row, and 60fps volumetric holographic core</li>
        <li><strong>Anime Mode (Sakura Studio OS)</strong>: Morning-sky porcelain canvas (<code>#eef4ff → #fff1f6</code>), high-contrast frosted white surfaces, floating cherry blossoms, and a morphing <strong>5-petal Sakura Mandala</strong> core</li>
        <li>Clean main stage — full transcript stays inside <strong>ARCHIVE → CHAT</strong> alongside <strong>TASKS</strong>, <strong>MEM</strong>, <strong>NOTES</strong>, and <strong>LOG</strong></li>
        <li>Left-rail glass <strong>TELEMETRY</strong> card paired with the docked music player on desktop and zero-overlap <code>390×640</code> phone layout</li>
        <li>Avatar/monogram account chip with unclipped popover menu (<strong>Switch account</strong> + <strong>Sign out</strong>) and fresh-asset cache headers</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <h3>Voice Pipeline (Edge Neural, 18 Languages &amp; Anime OS)</h3>
      <ul>
        <li>Push-to-talk (tap core, press <code>Space</code>, or click <strong>MIC</strong>), wake-word detection, barge-in (<code>Esc</code> / <strong>STOP</strong>), and synchronized single-stream audio queueing</li>
        <li><strong>Auto JA ↔ EN Mode Switching</strong>: Toggling Anime Mode switches speech/STT/LLM to Japanese (<code>ja-JP</code>); returning to Classic Mode restores British English (<code>en-GB</code>)</li>
        <li><strong>Edge Neural TTS (Free, Zero-Quota)</strong> with British male (<code>RyanNeural</code>), Japanese anime (<code>NanamiNeural</code> / <code>KeitaNeural</code>), and 18-language automatic fallback</li>
        <li><strong>8 voice presets</strong> including <code>J.A.R.V.I.S.</code>, <code>Anime · Bright</code>, <code>Soft</code>, <code>Tsundere</code>, <code>Senpai</code>, <code>Shonen</code>, <code>Cool</code> &amp; <code>Warm</code> backed by <strong>Edge Neural</strong>, <strong>Gemini TTS</strong>, <strong>OpenAI</strong>, <strong>DashScope</strong> &amp; browser fallback</li>
        <li><strong>18 languages</strong> + localized <strong>TEST VOICE</strong> sample phrases &amp; optional Whisper STT</li>
      </ul>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>Music &amp; Video Players (YouTube &amp; Spotify)</h3>
      <ul>
        <li><strong>Music dock</strong> under telemetry on desktop (above voice dock on mobile): album art, EQ pulse, seek bar, <strong>volume slider + mute</strong>, <strong>VID</strong> toggle, external link &amp; transport controls</li>
        <li><strong>Floating YouTube Video Player</strong>: uncluttered <code>normal</code> PiP card, <strong>minimized</strong> pill (keeps playback alive in background) &amp; <strong>maximized</strong> theater modal (<code>Esc</code> to restore) with queue prev/next &amp; auto-pause of music</li>
        <li><strong>YouTube</strong>: zero-key playback via YouTube IFrame API / <code>youtube.com/embed</code>, optional <code>YOUTUBE_API_KEY</code> &amp; Google <strong>Link YouTube</strong> (<code>youtube.readonly</code>)</li>
        <li><strong>Spotify</strong> (<strong>OAuth 2.0 PKCE</strong> — no client secret): track search, <strong>Liked Songs</strong>, <strong>personal playlists</strong>, <strong>shuffle</strong>, Web Playback SDK (Premium) &amp; Embed fallback (Free/mobile)</li>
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
| *"Watch Elden Ring trailer"* · *"Minimize video"* · *"Maximize video"* | Plays YouTube videos in a floating PiP player (minimizable pill / theater modal) |
| *"Open YouTube and search lo-fi beats"* · *"Open openai.com"* | Opens safe HTTPS sites in a new tab (with fallback toast if popup-blocked) |
| *"Open WhatsApp"* · *"Launch Spotify"* | Shows one-tap native deep-link + web fallback pills (or launches locally on PC) |
| *"Switch to Anime mode"* · *"アニメモードにして"* · *"Classic mode"* | Switches between Sakura Studio OS (`ja-JP`) and Classic J.A.R.V.I.S. (`en-GB`) |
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

> **Android App (TWA)**: Download the signed APK directly at [`jarvis-v1.5.1.apk`](https://jarvis-hud.cloud.run/download/jarvis-v1.5.1.apk) (or [`/download/latest.apk`](https://jarvis-hud.cloud.run/download/latest.apk), `com.raidennyx.jarvis`, Digital Asset Links verified, launcher shortcuts included) and allow **Install unknown apps** when prompted. Live web updates appear automatically without reinstalling.
>
> **Voice & local PC tip**: Use Chrome, Edge, or Safari for built-in Web Speech recognition (`SpeechRecognition`), or click **`LIVE`** for bidirectional Gemini Live voice with barge-in. To launch raw desktop apps, control system media, read clipboard, or inspect files from the hosted HUD, open **Settings → Desktop Companion Agent**, click **PAIR PC**, and run the printed `python -m jarvis.companion --server ... --token ...` command locally.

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
| `TAVILY_API_KEY` | Optional Tavily web search | Falls back to DuckDuckGo &amp; Wikipedia |
| `YOUTUBE_API_KEY` | Optional YouTube Data API v3 search | Falls back to zero-key search |
| `JARVIS_TTS_PROVIDER` | TTS backend (`auto`, `edge`, `gemini`, `openai`, `dashscope`, `browser`) | `auto` (Edge Neural fallback on failure) |
| `JARVIS_USER_CITY` | Default city for weather &amp; daily briefing | `Bengaluru` |
| `JARVIS_UI_MODE` | Spatial HUD theme (`jarvis` classic or `anime` Sakura OS) | `jarvis` |
| `JARVIS_VOICE_LANGUAGE` | Voice &amp; reply language (`auto`, `ja-JP`, `en-GB`, …) | `auto` (`ja-JP` in Anime Mode) |
| `JARVIS_VOICE_PRESET` | Voice persona (`jarvis`, `anime_bright`, `anime_soft`, `anime_tsundere`, `anime_senpai`, `anime_shonen`, `anime_cool`, `warm`) | `jarvis` |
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
├── config.py               # JarvisConfig, SecretStr handling, AQ./AIza detection, 18 languages & anime voice presets
├── providers.py            # AgentScope 2.0 ChatModel factory, Gemini schema & thought-signature fixes
├── store.py                # Thread-safe SQLite store with JSON fallback (memories, notes, reminders, sessions)
├── telemetry.py            # psutil host vitals & countdown TimerManager
├── tools.py                # JarvisTool, AST calc, SSRF-safe fetch, news/weather/images/music/video & launchers
├── voice.py                # Multilingual Edge Neural/Gemini/OpenAI/DashScope TTS & Whisper STT
├── local_fallback.py       # Offline Local Command Mode router (including English & Japanese mode triggers)
├── agent.py                # JarvisAgent wrapping AgentScope 2.0 Agent, voice prompt tuning & confirmations
├── server.py               # Starlette WebSocket + REST server, Cache-Control headers & isolated sessions
├── cli.py                  # Rich CLI launcher (HUD server & --cli terminal mode)
└── web/
    ├── index.html          # Spatial HUD shell, corner frame, unified console row, voice options & video player
    ├── styles.css          # Classic Obsidian Studio HUD & Anime Sky-Porcelain Sakura OS themes + mobile breakpoints
    ├── app.js              # Dual-mode Volumetric Core / Sakura Mandala orb, sakura petals, voice queue, WS & Firestore
    ├── music-player.js     # YouTube IFrame API & Spotify OAuth PKCE / SDK / Embed player
    ├── video-player.js     # Floating minimizable/maximizable YouTube video player (PiP / pill / theater)
    └── firebase-client.js  # Firebase Auth (Google + YouTube/Workspace scopes, select_account) & Firestore realtime sync
```

</details>

<img src="assets/jarvis-divider.svg" width="100%" alt="" />

## Releases

| Version | Highlights |
| --- | --- |
| [**v1.5.1**](https://github.com/RaidenNyx/Jarvis/releases/tag/v1.5.1) *(Latest)* | **Gemini Live Fix, Voice-First UI Revamp &amp; CI Hardening**: Fixed Gemini Live HTTP `404` by targeting `api_version="v1beta"`, migrating default model to **`gemini-live-1`** with automatic fallback (`gemini-4-live` → `gemini-3.1-flash-live-preview` → `gemini-2.5-flash-native-audio-preview-12-2025`), omitting `language_code` for legacy `2.5` models, handling `go_away`/`interaction_status`, deduping Live errors, and surfacing actionable error text. Revamped **Classic Graphite** &amp; **Anime Pearl-Sakura** UIs with fixed `34×34` mobile circular header buttons (eliminating Anime Mode Settings-icon clipping down to `360px`), petals layered behind controls, frosted deduped pill toasts, unified pill composer + right-aligned mic dock, and fade-masked mobile prompt chips (`sw.js` `v155`). Made APK redirect test hermetic, hardened `/download/latest.apk` (`is_file`/symlink/self-redirect guards + `no-cache`), declared `cryptography>=42.0`, hardened `ci.yml`, and added multi-viewport Classic/Anime header/dock regression checks to Playwright E2E *(`v1.5.1` APK, 65 tests passing)* |
| [**v1.5.0**](https://github.com/RaidenNyx/Jarvis/releases/tag/v1.5.0) | **Major Platform Upgrade + Full Audit Fix Rollup**: Added bidirectional **Gemini Live Voice** (`/ws/live` proxy + `live-voice.js` + `LIVE` dock toggle with instant barge-in), **Persistent Music Library** (`JarvisStore` disk/SQLite + optional `JARVIS_MUSIC_GCS_BUCKET` + Systems drawer Studio Library), real **RFC 8291/8292 VAPID Web Push** reminder alerts (`jarvis/web_push.py` + `sw.js`), **Local Desktop Companion Agent** (`python -m jarvis.companion`, SHA-256 hashed pairing, allowlisted PC app/media/clipboard/file/screenshot RPCs with approval gating), **Spotify Embed IFrame Controller API** (real progress, pause/resume, seek, auto-advance), **Strict CSP &amp; Security Headers** (zero `unsafe-inline` in `script-src`), **GitHub Actions CI + Playwright E2E** (`.github/workflows/ci.yml`), **Zero-Knowledge Firestore Key Vault** (`keyVaults/{uid}` rules + PBKDF2/AES-GCM), **`/download/latest.apk`** redirect with superseded APKs pruned, plus all 22 security/voice/math/wake/sync audit fixes (`validate_public_url` SSRF guards, bounded chunked uploads, DOCX zip-bomb cap, UTF-8 boundary fix, CJK echo 2-grams, nested LaTeX, per-provider key restore, turn-gated offline queue) *(`v1.5.0` APK, 64 tests passing)* |
| [**v1.4.12**](https://github.com/RaidenNyx/Jarvis/releases/tag/v1.4.12) | Fixed Google Flow Music launcher UX: surfaced dismissible **`#live-studio-card`** directly on the main HUD (not only inside Archive), replaced racing `<a href>` + async clipboard write with synchronous `execCommand("copy")` **before** opening `https://flowmusic.google/` (with Clipboard API fallback), persisted `jarvis_last_flow_prompt` so Settings **OPEN FLOW MUSIC** copies your last prompt, made Jarvis replies/tool notes honest about manual paste (no public API/URL auto-fill), and broadened Flow Music local fallback matchers while guarding troubleshooting questions *(auto-loaded by `v1.4.9` APK, 50 tests passing)* |
| [**v1.4.11**](https://github.com/RaidenNyx/Jarvis/releases/tag/v1.4.11) | Added **Lyria 4 Music Studio** (`jarvis/music_studio.py`, `lyria-4`/`lyria-3.5`/`lyria-3-clip-preview` via Gemini `v1beta/interactions` with multi-turn `previous_interaction_id` edits, MP3/WAV output, optional image/instrumental audio references, HTTP `206` Range streaming &amp; `?download=1` downloads) plus one-tap **Open in Flow Music** launcher (`https://flowmusic.google/`) for free daily credits, `generate_music`/`edit_music`/`open_flow_music` tools &amp; local fallback routing, native HTML5 `<audio>` player controls (`DL`, `LYRICS`, `REMIX`, `FLOW`), dual-theme Archive song &amp; launcher cards, and Settings model selector *(auto-loaded by `v1.4.9` APK, 50 tests passing)* |
| [**v1.4.10**](https://github.com/RaidenNyx/Jarvis/releases/tag/v1.4.10) | Fixed Japanese wake word detection (`ja-JP` in Anime Mode `auto`, restart active mic on language/mode change, capture `lastInterim` in wake/armed mode, 850 ms interim trigger + live heard preview, `NFKC` + kana separator collapse + expanded ASR aliases/prefixes &amp; honorific stripping), upgraded web search (Tavily `include_answer`/`topic="news"`, parallel zero-key Wikipedia extracts incl. JP shinjitai + locale-aware Google News RSS + HN Algolia + Stack Overflow + DuckDuckGo Instant, JP search triggers, clickable Archive source chips), and added full file &amp; image attachments (paperclip, drag-and-drop, paste, images/audio `DataBlock`, pure-Python DOCX/PDF/code/text extraction, `POST/DELETE /api/attachments`, Local Mode summaries, Archive pills) *(auto-loaded by `v1.4.9` APK, 45 tests passing)* |
| [**v1.4.9**](https://github.com/RaidenNyx/Jarvis/releases/tag/v1.4.9) | Full-repo High/Medium/Low bug-fix release: off-loop DashScope TTS (`Parameters(voice=...)`), Gemini `2.5-pro` thinking budget &amp; UUID signature guards, AgentScope confirm lock/partial-confirm/dangling-call cleanup, `.env` rollback &amp; `JARVIS_MODEL` unset, SQLite `LIKE` escape &amp; locked session saves, idle-safe session eviction, WS `Set-Cookie`, deferred timer/reminder pops, STT 10 MB cap, scheme-aware origin &amp; `/static/downloads/` block, SSRF CGNAT &amp; URL/math/due-date/YouTube-ID hardening, Local Mode collision &amp; `cancel timer` fixes, deny-first voice confirm, Firebase `jarvis-cloud-ready` + `reauthenticateWithPopup` + sign-out memory clear, YouTube Liked Songs &amp; SDK/async races, code-safe LaTeX stripping, `sw.js` HTTP `200`/`waitUntil`, monochrome TWA notification icon &amp; `.debug`-safe shortcuts (`v1.4.9` APK, 41 tests passing) |
| [**v1.4.8**](https://github.com/RaidenNyx/Jarvis/releases/tag/v1.4.8) | Removed ElevenLabs across backend, HUD, docs &amp; tests (with safe legacy `"elevenlabs"` → `"auto"` fallback &amp; `localStorage` cleanup), plus full-repo bug audit fixes: `.env` `unset_key`, `/api/health` cookie leak fix, Local Mode `set_ui_mode` config sync, modulo/factorial/exponent math guards, briefing weather error guard &amp; tighter fallback regexes, account-switch OAuth token clearing, YouTube/Spotify player race &amp; status fixes, speech/history/offline-sync/Calendar all-day/reminder fixes (`v1.4.8` APK) |
| [**v1.4.7**](https://github.com/RaidenNyx/Jarvis/releases/tag/v1.4.7) | Fixed silent audio/TTS playback: guarded `SILENT_WAV` unlock race on `sharedAudio`, preserved `speakingToken` across cloud→browser fallback so remaining chunks aren't dropped, checked both queues in `REPLY_END`, added `speechSynthesis.resume()` + Android `80ms` post-cancel delay, explicitly unmuted `sharedAudio`, and fell back through free zero-quota Edge Neural TTS before browser SpeechSynthesis *(auto-loaded by `v1.4.4` APK)* |
| [**v1.4.6**](https://github.com/RaidenNyx/Jarvis/releases/tag/v1.4.6) | Registered `email_check` and `calendar_check` as AgentScope tools in `build_toolkit()` &amp; system prompt so LLM mode triggers Gmail/Calendar lookups instead of refusing access, broadened Local Mode phrasings (`"tell me my mails"`, `"read my mail"`), queued spoken summaries of top 3 emails/events after replies, and surfaced real Google API `403` errors *(auto-loaded by `v1.4.4` APK)* |
| [**v1.4.5**](https://github.com/RaidenNyx/Jarvis/releases/tag/v1.4.5) | Fixed Classic J.A.R.V.I.S. mode continuing to speak Japanese after switching back from Anime Mode: `CRITICAL RESPONSE LANGUAGE` + `MODE JUST SWITCHED` end-of-prompt override, immediate server-side `set_ui_mode` config sync, poisoned `jarvis_jarvis_lang` scrub/guard, stop lingering TTS on mode switch, and fresh-server sync guard *(auto-loaded by `v1.4.4` APK)* |
| [**v1.4.4**](https://github.com/RaidenNyx/Jarvis/releases/tag/v1.4.4) | Voice-language &amp; math hardening (`zh-CN`/`ta-IN`/`bn-IN` Edge detection, verified FR/DE/IT voices, immediate server sync, per-mode language memory, JP voice confirmations, echo-safe barge-in, currency-safe `$5+$10` &amp; unbraced LaTeX cleanup, JP/spoken math, factorial cap), configurable default city &amp; optional Tavily search, read-only Google Calendar &amp; Gmail linking, live 12-bar waveform &amp; PWA install button, persistent chat history &amp; offline queue, Web Crypto encrypted key backup/restore, and Android launcher shortcuts (`v1.4.4` APK) |
| [**v1.4.3**](https://github.com/RaidenNyx/Jarvis/releases/tag/v1.4.3) | Free zero-quota **Edge Neural TTS** (18 langs + anime prosody, British `RyanNeural` &amp; JP `NanamiNeural`/`KeitaNeural`), MediaSession lock-screen controls, daily/morning briefing tool &amp; command, Wikipedia search fallback, YouTube OAuth playlist/liked-video playback, Firestore memory→prompt sync &amp; due-reminder alerts, PWA shortcuts &amp; static shell cache, Settings Export/Import, SQLite/session-pruning &amp; embed/video fixes *(auto-loaded by `v1.4.2` APK)* |
| [**v1.4.2**](https://github.com/RaidenNyx/Jarvis/releases/tag/v1.4.2) | Per-user Cloud Run session isolation (`HttpOnly` `jarvis_sid` + cross-origin guards), device-local API key memory &amp; auto-restore, clean TTS quota cooldown with `retryDelay` &amp; single-flight fetch, mobile toast clearance, atomic config updates, hashed voice caches, `websockets-sansio`, and Android TWA rotation &amp; backup-off APK |
| [**v1.4.1**](https://github.com/RaidenNyx/Jarvis/releases/tag/v1.4.1) | Japanese wake-word support (`ジャービス`, `ねえジャービス`, etc.), faster replies (`eleven_flash_v2_5` default, HTTP keep-alive pool, cached 402 fallback voice, pipelined first-sentence cloud TTS, JA punctuation split, 640-token Gemini cap), and plain-text math formatting removing LaTeX `$...$` delimiters from chat &amp; speech |
| [**v1.4.0**](https://github.com/RaidenNyx/Jarvis/releases/tag/v1.4.0) | Complete Classic Obsidian &amp; Anime Sky-Porcelain Sakura OS UI overhaul, morphing Volumetric Core / 5-petal Sakura Mandala canvas, unified floating command console, ElevenLabs anime/character TTS with auto library fallback, single-stream speech queue, automatic JA ↔ EN mode switching, and signed Android TWA APK |
| [**v1.3.0**](https://github.com/RaidenNyx/Jarvis/releases/tag/v1.3.0) | 18 voice languages (TTS/STT/LLM), 7 voice styles including 5 anime presets, and minimal floating YouTube video player (normal PiP, background-playing minimized pill, maximized theater modal) |
| [**v1.2.0**](https://github.com/RaidenNyx/Jarvis/releases/tag/v1.2.0) | Mobile player/orb overlap fix, avatar chip + unclipped menu (**Switch account** & **Sign out**), `open_website` / `open_app` launchers, `Cache-Control` headers, PR #1 merge |
| [**v1.1.0**](https://github.com/RaidenNyx/Jarvis/releases/tag/v1.1.0) | Gemini 3.5 Flash-Lite + male `Charon` TTS, YouTube & Spotify music player (Liked Songs, playlists, shuffle, volume/seek), Wikimedia image search, modern frosted HUD, Firestore voice sync |
| [**v1.0.1**](https://github.com/RaidenNyx/Jarvis/releases/tag/v1.0.1) | `AQ.` Gemini key auto-detection, provider/key mismatch guards, unconfigured Ollama ignore & better Gemini hints |
| [**v1.0.0**](https://github.com/RaidenNyx/Jarvis/releases/tag/v1.0.0) | Initial full assistant: AgentScope 2.0, WebSocket HUD, voice/wake word, Local Mode, core tools, Cloud Run + Firebase + Firestore sync |
| [**v0.1.0**](https://github.com/RaidenNyx/Jarvis/releases/tag/v0.1.0) | Initial Python project scaffold |

## Development &amp; Tests

```bash
# Run Python unit & integration tests (32 tests)
uv run pytest -v

# Check frontend JavaScript syntax
node --check jarvis/web/app.js
node --check jarvis/web/music-player.js
node --check jarvis/web/video-player.js
node --check jarvis/web/firebase-client.js
```

<img src="assets/jarvis-divider.svg" width="100%" alt="" />

<div align="center">
  <sub><strong>J.A.R.V.I.S.</strong> · Built with AgentScope 2.0 · Hosted on Google Cloud Run · <a href="https://jarvis-hud.cloud.run">jarvis-hud.cloud.run</a> · <a href="https://github.com/RaidenNyx/Jarvis/releases">Releases</a></sub>
</div>

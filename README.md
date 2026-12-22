# J.A.R.V.I.S.

A voice-enabled personal AI assistant with an audio-reactive HUD powered by **AgentScope 2.0**.

Jarvis runs locally with a real-time WebSocket event stream, wake-word detection, hands-free voice approvals, live host telemetry, countdown timers, persistent memory/notes/reminders in SQLite, multi-provider LLM support, and an offline **Local Command Mode** so it works immediately even before adding an API key.

## Features

- **Audio-Reactive Holographic HUD**: 60fps canvas voice core driven by live microphone FFT analysis (Web Audio API) and state transitions (`STANDBY`, `LISTENING`, `PROCESSING`, `EXECUTING`, `SPEAKING`, `AWAITING APPROVAL`).
- **Voice Pipeline**:
  - Push-to-talk (click the orb, press `Space`, or click **LISTEN**)
  - Continuous wake-word detection (`"Hey Jarvis…"`, customizable phrase)
  - Barge-in / interruption (speak over Jarvis or press `Esc` / **STOP**)
  - Hands-free voice confirmations (`"approve"` / `"always allow"` / `"deny"`)
  - Speech output via **Browser SpeechSynthesis** (zero keys), **OpenAI TTS**, or **AgentScope `DashScopeTTSModel`**
  - Optional speech transcription endpoint (`POST /api/voice/stt`) using OpenAI Whisper
- **AgentScope 2.0 Core**:
  - Uses `Agent`, `Toolkit`, `AgentState`, `PermissionContext`, `UserConfirmResultEvent`, and live `AgentEvent` streaming
  - Supports **OpenAI** (and compatible endpoints like Groq/OpenRouter/LM Studio/vLLM), **Anthropic**, **Google Gemini**, **Alibaba DashScope**, **DeepSeek**, and **local Ollama**
  - Human-in-the-loop permission prompts for file edits, writes, and shell execution (`default`, `accept_edits`, `explore`, `bypass`)
  - Native AgentScope task tools (`TaskCreate`, `TaskList`, `TaskGet`, `TaskUpdate`) synced to the HUD's **TASKS** tab
- **Personal Assistant Tools & SQLite Persistence**:
  - Live system vitals (CPU, RAM, disk, load average, uptime, battery) via `psutil`
  - Countdown timers with live HUD progress bars and voice alerts
  - Reminders with relative/clock parsing (`in 15m`, `18:30`, ISO timestamps) and background due-time voice notifications
  - Long-term memories and personal notes stored locally in `data/jarvis.db`
  - Live weather via Open-Meteo (no API key required)
  - Web search (DuckDuckGo Instant Answer API) and SSRF-protected URL fetching
  - Safe AST-based math calculator (no `eval()`)
- **Zero-Key Local Command Mode**: Starts immediately without an API key and handles time, diagnostics, weather, search, math, timers, reminders, notes, and memory locally.

## Quick Start

```bash
# Install dependencies (Python 3.12+)
uv sync

# Launch the Jarvis HUD server (http://127.0.0.1:8000)
uv run python main.py
```

Or use the installed script / flags:

```bash
# Launch without auto-opening a browser on a custom port
uv run jarvis --port 8080 --no-browser

# Run interactive terminal mode
uv run jarvis --cli
```

> **Voice tip**: Use Chrome, Edge, or Safari for built-in Web Speech recognition (`SpeechRecognition`). Firefox users can type commands or add an OpenAI API key for cloud STT/TTS.

## Configuration

Copy `.env.example` to `.env` (or configure live inside the HUD **Settings** drawer):

```bash
cp .env.example .env
```

Supported provider environment variables:

| Provider | Environment Variable | Default Model |
| --- | --- | --- |
| OpenAI / compatible | `OPENAI_API_KEY` (+ optional `OPENAI_BASE_URL`) | `gpt-4o-mini` |
| Anthropic | `ANTHROPIC_API_KEY` | `claude-sonnet-4-5` |
| Google Gemini | `GEMINI_API_KEY` | `gemini-2.5-flash` |
| DashScope (Qwen) | `DASHSCOPE_API_KEY` | `qwen-plus` |
| DeepSeek | `DEEPSEEK_API_KEY` | `deepseek-chat` |
| Ollama (local) | `OLLAMA_HOST` / `OLLAMA_MODEL` | `qwen2.5:7b` |

API keys are stored with `SecretStr`, never echoed back in `/api/config` or `/api/status`, and `.env` / `data/` are gitignored.

## Architecture

```
jarvis/
├── config.py          # JarvisConfig with SecretStr handling & .env persistence
├── providers.py       # AgentScope 2.0 multi-provider ChatModel factory
├── store.py           # Thread-safe SQLite store (memories, notes, reminders, sessions)
├── telemetry.py       # psutil host vitals & countdown TimerManager
├── tools.py           # JarvisTool, safe AST calc, SSRF-safe fetch, weather/search/memory, builtins
├── voice.py           # OpenAI TTS/Whisper & AgentScope DashScopeTTSModel adapters
├── local_fallback.py  # Offline command router when no LLM key is set
├── agent.py           # JarvisAgent wrapping AgentScope 2.0 Agent & confirmation flow
├── server.py          # Starlette WebSocket + REST server with background watcher
├── cli.py             # Rich CLI launcher (HUD server & --cli terminal mode)
└── web/               # Vanilla HTML/CSS/JS holographic audio-reactive HUD
```

## Development & Tests

```bash
uv run pytest -v
```

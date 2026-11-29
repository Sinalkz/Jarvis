# J.A.R.V.I.S.

A personal, modular voice and chat AI assistant built as a passion and hobby project by a Computer Science student (`a.lakzaee`). Designed to be fast, genuine, and cross-platform (Windows & macOS), starting with daily briefings, idea sparring/debating, and Google Calendar management — with a clean plugin/tool foundation for future local PC automation, Docker workflows, and deployment tasks.

## Core Architecture

- **Modular Voice & Text Brain**: Unified agent loop driving both streaming voice conversations and typed chat with shared memory and tools.
- **Sub-Second Streaming Voice Pipeline**:
  - Browser `AudioWorklet` (`16 kHz` mono PCM) $\rightarrow$ **ElevenLabs Scribe Realtime** WebSocket STT
  - **xAI Grok** streaming LLM (with swappable adapters for OpenAI, Gemini, Groq, and local Ollama)
  - Sentence-chunked **ElevenLabs Streaming TTS** (`eleven_flash_v2_5`, `24 kHz` PCM) with hands-free VAD and instant barge-in interruption
- **Genuine & Opinionated Sparring Mode**: Switchable **Standard** and **Debate (Devil's Advocate)** modes that push back on weak assumptions and persist ideas/counterarguments in local SQLite + FTS5.
- **Daily Briefings**: Aggregates Google Calendar events & conflict warnings, open idea threads from memory, local weather (Open-Meteo), and configurable RSS/Atom feeds into spoken summaries and HUD cards.
- **Google Calendar OAuth2**: Full read, create, reschedule, and delete with confirmation gates before modifying or deleting existing events.
- **Extensible Risk-Tiered Tool Registry**: `read_only`, `mutating`, and `system_exec` tiers with audit logging and an MCP-compatible bridge ready for Phase 2 system/Docker skills.

## Cross-Platform Setup (Windows & macOS)

### Prerequisites
- Python 3.12+ and [`uv`](https://docs.astral.sh/uv/)
- Node.js 20+ (for building the React HUD)

### 1. Install Backend Dependencies
```bash
uv sync
```

### 2. Build the Web HUD
```bash
cd frontend
npm install
npm run build
cd ..
```

### 3. Configure Environment
Copy `.env.example` to `.env` or configure everything interactively inside the HUD **Setup Wizard** on first launch:
- `XAI_API_KEY` (for xAI Grok; or configure OpenAI / Gemini / Groq / Ollama)
- `ELEVENLABS_API_KEY` and `ELEVENLABS_VOICE_ID` (for real-time Scribe STT + Flash TTS)
- Google Cloud Desktop OAuth2 `credentials.json` placed in `data/credentials.json` (optional, for Google Calendar)

### 4. Launch Jarvis
```bash
uv run jarvis serve
```
Open `http://127.0.0.1:8000` in Chrome or Edge (you can also install it as a standalone desktop window via your browser's **Install App** option).

## Development

Run backend tests and lint checks:
```bash
uv run pytest -v
uv run ruff check src tests
```

Run frontend dev server with hot reload (proxies `/api` and `/ws` to FastAPI):
```bash
# Terminal 1
uv run jarvis serve --reload --no-browser
# Terminal 2
cd frontend && npm run dev
```

## Roadmap
- **Phase 1 (Current)**: Streaming voice + chat HUD, xAI Grok + multi-provider LLM router, Debate mode & SQLite FTS5 idea memory, Daily Briefings, Google Calendar OAuth2, Setup Wizard.
- **Phase 2 (Upcoming)**: Read-only PC search & file finder, Docker container diagnostics & controls, project deployment workflows, and MCP server tool plugins behind HUD approval cards.

# JARVIS — personal AI assistant for Windows 11 (with an Android companion)

JARVIS is a real desktop application, not a website: a Python 3.12 service that
runs on your PC, a native PySide6 window that hosts a holographic interface, and
a Kotlin/Compose Android companion that pairs once over a QR code and then stays
connected over an encrypted channel.

```
┌──────────────── Windows 11 PC ─────────────────┐        ┌──── Android ────┐
│  JARVIS.exe  (PySide6 shell)                   │        │  Companion app  │
│      │  QtWebEngine                           │        │  (Kotlin)       │
│      ▼                                         │        │       │         │
│  jarvis/ui  ──►  FastAPI server (uvicorn)      │◄──────►│  encrypted      │
│                   ├── AI router (Gemini/OpenAI/│  LAN   │  WebSocket      │
│                   │   Ollama)                  │  AES-  │  + QR pairing   │
│                   ├── automation tools         │  GCM   │                 │
│                   ├── SQLite memory            │        └─────────────────┘
│                   └── device pairing/transfer  │
└────────────────────────────────────────────────┘
```

## What works today

| Area | Status |
| --- | --- |
| AI brain: Gemini, any OpenAI-compatible endpoint, Ollama | Implemented; needs your key or a local model |
| Automatic online → local failover, honest "no provider" reply | Implemented and tested |
| Conversation memory, reminders, tasks, long-term notes (SQLite) | Implemented and tested |
| Tool calling: open apps/sites/folders, find files, read + summarise PDFs, screenshots, volume, media, CPU/RAM/disk/battery | Implemented; Windows-specific tools report what they need on other systems |
| Confirmation tokens for destructive actions, audit log, emergency stop | Implemented and tested |
| Voice: Whisper STT, wake word, TTS, mute/interrupt | Code complete; requires the optional voice packages |
| QR pairing, device auth, AES-256-GCM channel, file transfer | Implemented and tested |
| Holographic interface (dashboard, chat, devices, automation, settings) | Implemented |
| Android companion (Kotlin + Compose, one-time pairing) | Source complete; APK built by GitHub Actions |
| Windows installer | Inno Setup definition + PyInstaller spec |

Honest limits: the cloud AI providers need credentials you supply; the voice
pipeline needs its optional packages and a microphone; Windows automation only
does something real on Windows; and the Android APK must be compiled (the
workflow in this repository does it for you).

## Quick start on Windows 11

```powershell
git clone <this repo> jarvis
cd jarvis
powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
```

The script creates `.venv`, installs the server and desktop dependencies, copies
`.env.example` to `.env`, and adds a Start-menu shortcut. Then launch JARVIS:

```powershell
.\run_jarvis.bat
```

To include the voice pipeline (faster-whisper, wake word, audio device):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1 -WithVoice
```

Headless/server-only start (no desktop window, opens your browser):

```powershell
python -m jarvis --no-window
```

### AI providers

JARVIS works with whichever of these you have, and switches automatically:

1. **Gemini** — set `GEMINI_API_KEY` (or paste it in Settings → AI).
2. **OpenAI-compatible** — set `OPENAI_API_KEY` and optionally `OPENAI_BASE_URL`
   (works with OpenAI, OpenRouter, Groq, LM Studio, vLLM…).
3. **Ollama (offline)** — install [Ollama](https://ollama.com), then
   `ollama pull llama3.2:3b`. JARVIS detects it at `http://127.0.0.1:11434`.

With no provider configured, JARVIS says so plainly instead of inventing an
answer. Keys are stored in the Windows Credential Manager through `keyring`, not
in the SQLite database or the `.env` file.

### Building the Windows installer

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1
```

Produces `dist\JARVIS\JARVIS.exe` and, when Inno Setup 6 is installed,
`dist\installer\JARVIS-Setup.exe`.

## Android companion

The companion is a Kotlin/Jetpack Compose app in `android/`.

**Get the APK** — run the *Android APK* workflow (Actions → Android APK → Run
workflow). It uploads `JARVIS-companion-<sha>.apk` as a downloadable artifact;
install it on the phone (allow "install unknown apps" for your file manager).

**Build locally** (Android Studio or the command line):

```bash
cd android
gradle :app:assembleDebug      # -> app/build/outputs/apk/debug/app-debug.apk
```

**Pair**: open JARVIS on the PC → Devices → *Pair a phone*, then scan the QR code
with the companion. Pairing is remembered; the phone reconnects on its own
whenever both are on the same Wi-Fi.

**Security model**: the QR carries a single-use, expiring pairing token. The
phone's device secret is delivered sealed with the pairing key (AES-256-GCM), is
stored in Android EncryptedSharedPreferences, and authenticates every connection.
All frames on the device socket are encrypted with a channel key derived through
HKDF-SHA256, so plaintext never crosses the LAN.

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest tests -q
```

The suite covers the AI router and honest offline behaviour, automation
permissions and confirmation tokens, emergency stop, audit logging, pairing and
device authentication, encrypted frames, file-transfer limits and the HTTP API.

## Project layout

```
jarvis/
  ai/          providers (gemini, openai, ollama), router, intent engine, brain
  automation/  apps, files, media, system, documents, registry (tool catalogue)
  devices/     crypto, pairing, encrypted channel, file transfer
  voice/       speech-to-text, text-to-speech, wake word, audio device
  memory/      SQLite store: conversations, reminders, tasks, notes
  security/    permissions, confirmation tokens, audit log, secret storage
  server/      FastAPI app, REST API, WebSockets, state
  ui/          holographic interface (HTML/CSS/JS + service worker)
  desktop/     PySide6 window and packaged entry point
android/       Kotlin companion app
installer/     Inno Setup definition
scripts/       Windows setup/build helpers
tests/         pytest suite
```

## Documentation

* [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md) — every common failure,
  including missing API keys, no microphone, Ollama not found, pairing issues and
  the Android build.
* [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — how the modules fit together
  and the wire protocol.

## Privacy

Everything is stored locally (`%LOCALAPPDATA%\JARVIS`): conversations, memory,
audit log and transferred files. Screenshots, microphone and camera are only
touched when you ask for them, and every sensitive action needs an explicit
confirmation. Nothing is uploaded anywhere except the AI provider you configure.

## License

Personal use. Review `jarvis/security/permissions.py` before granting JARVIS
automation access to folders you care about.

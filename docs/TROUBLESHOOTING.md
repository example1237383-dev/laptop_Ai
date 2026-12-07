# Troubleshooting

Every entry below is a real failure mode of this project. Start with the health
check, which tells you what the server thinks is configured:

```
http://127.0.0.1:3000/api/health
```

## JARVIS says "no AI provider is configured"

That message is correct behaviour, not a bug: JARVIS will not fabricate an answer
without a model. Fix one of these:

* **Gemini** — put `GEMINI_API_KEY=...` in `.env`, or paste the key in
  Settings → AI. Get one at <https://aistudio.google.com/apikey>.
* **OpenAI-compatible** — `OPENAI_API_KEY=...` and, for anything other than
  OpenAI itself, `OPENAI_BASE_URL=https://your-host/v1`.
* **Ollama (offline)** — install Ollama, run `ollama pull llama3.2:3b`, confirm
  `ollama list` works. JARVIS probes `http://127.0.0.1:11434`.

After editing `.env`, restart JARVIS (`run_jarvis.bat`), or use Settings → AI to
apply it live. The Settings screen writes keys to the Windows Credential Manager
through `keyring`; the `.env` file is only a convenience for keys you are happy
to keep on disk.

## "Ollama is installed but JARVIS still says offline"

1. `curl http://127.0.0.1:11434/api/tags` — if that fails, the Ollama service is
   not running (start it from the Start menu).
2. The model name must exist: `OLLAMA_MODEL=llama3.2:3b` must match `ollama list`.
3. On a laptop with a 256 GB SSD, prefer a small model (`llama3.2:3b`,
   `qwen2.5:3b`). JARVIS checks VRAM before suggesting a model and never
   downloads one automatically.

## Wake word or voice does nothing

The voice pipeline is optional because it is heavy:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1 -WithVoice
```

Then check, in order:

* `python -c "import sounddevice; print(sounddevice.query_devices())"` lists a
  microphone. If it is empty, Windows has no default input device — fix that in
  Settings → System → Sound.
* Microphone permission: Settings → Privacy & security → Microphone → let
  desktop apps access it.
* The first Whisper run downloads model weights; on a slow connection the first
  transcription can take a while. Subsequent runs are local.
* `openwakeword` needs the model files it downloads on first use. If the download
  is blocked, continuous wake-word listening is unavailable, but the
  push-to-talk button and typed chat still work.

Muting (the microphone button, or the tray menu) always wins — check it is not
muted before assuming a bug.

## "PySide6 is not installed" when launching

The window is optional; the server is not.

```powershell
.\.venv\Scripts\pip install -r requirements-desktop.txt
```

Or run without a window: `python -m jarvis --no-window`, then open the printed
URL in a browser.

## The window opens but shows a blank page

The interface is served by the local server, so a blank page means the server did
not start. Look at the console output from `run_jarvis.bat`:

* `Address already in use` — another JARVIS or another app owns the port. JARVIS
  picks a free port automatically when started with `python -m jarvis`; if you
  pinned `PORT`, change it.
* A Python traceback — install dependencies again
  (`pip install -r requirements.txt`) and check the message; it names the missing
  module.

If the tray icon works but the window is blank, press `Ctrl+Shift+J` to
re-show it, or `Ctrl+R` inside the window to reload.

## Automation refuses to run a tool

Two deliberate gates:

1. **Permissions.** Destructive tools (delete, move, rename) and system changes
   are gated. Grant them in Automation → Permissions. This is stored per tool.
2. **Confirmation tokens.** A sensitive action returns a confirmation request
   instead of running. Confirm it in the chat ("yes") or in the Automation
   screen. Tokens expire; re-ask if one expired.

Also check the emergency stop: once triggered, every tool is blocked until you
release it in the Automation screen. That is the intended behaviour.

## Windows-only tools report "needs pywin32/pycaw"

Those packages are Windows-only and installed by `requirements-desktop.txt`.
On macOS/Linux the tool tells you it is unsupported rather than pretending to
work — that is by design. Volume control specifically needs `pycaw` + `comtypes`.

## The phone will not pair

* Phone and PC must be on the **same Wi-Fi**. Guest networks and "client
  isolation" block it; so do many VPNs. Turn the VPN off for pairing.
* Windows Firewall: allow Python (or JARVIS.exe) on **private** networks when
  prompted. If you dismissed the prompt:
  `New-NetFirewallRule -DisplayName "JARVIS" -Direction Inbound -Program "$PWD\.venv\Scripts\python.exe" -Action Allow -Profile Private`.
* The QR code expires (short-lived token, by design). Press *Pair a phone* again
  for a fresh code.
* The QR lists every local address the PC has. The phone tries each one, so a
  stale VPN adapter is harmless — but if pairing still fails, connect the phone
  to the PC's hotspot and retry, or check `/api/status` on the PC for the URL.

## The phone shows "no longer paired"

The desktop entry was revoked, or the data directory was reset (which wipes the
device table). Unpair in the app and scan a fresh QR code. Pairing is remembered
after that; you do not need to repeat it on every launch.

## File transfer fails

* Uploads are capped (25 MB per file) — the phone reports a clear error above the
  cap.
* Downloads are limited to folders you authorised for JARVIS. Add the folder in
  Automation → Permissions first.
* If the phone is on mobile data instead of Wi-Fi, the local address is
  unreachable. File transfer is a LAN feature.

## Android APK: where do I get it, and how do I build it?

The APK is built by GitHub Actions, not committed:

1. Open the repository → **Actions** → **Android APK** → **Run workflow**.
2. When it finishes, download the `JARVIS-companion-apk` artifact.
3. On the phone, open the `.apk` and allow installing from that source.

Locally:

```bash
cd android
gradle :app:assembleDebug
```

Requires JDK 17 and the Android SDK (`ANDROID_HOME`). Common errors:

* `SDK location not found` — set `ANDROID_HOME` or add `android/local.properties`
  with `sdk.dir=C:\\Users\\<you>\\AppData\\Local\\Android\\Sdk`.
* `Unsupported class file major version` — you are on the wrong JDK; use 17.
* Compose compiler errors — the Compose plugin version is pinned in
  `android/build.gradle.kts`; keep it matched to the Kotlin version there.

## Building the Windows installer fails

* `pyinstaller: command not found` — run `scripts\setup_windows.ps1` first.
* `ISCC.exe not found` — install Inno Setup 6, or skip the installer step; the
  one-folder app in `dist\JARVIS\` is already runnable.
* Antivirus blocks the freshly built `.exe` — add an exclusion for `dist\`, or
  sign the binary.

## The audit log shows something I did not do

Every tool run, confirmation, denial and device connection is recorded with a
timestamp. Open Automation → Activity. If you see an action you do not recognise,
hit **Emergency stop**, then revoke the phone in Devices and rotate any API keys
in Settings → AI. Nothing in JARVIS can execute a shell command; actions are
limited to the registered tools.

## Resetting JARVIS

Close it, then delete `%LOCALAPPDATA%\JARVIS` (or `~/.jarvis`). That removes
conversations, memory, audit history, paired devices and transferred files. Keys
stored via `keyring` live in the Windows Credential Manager — remove them there
if you want a truly clean slate.

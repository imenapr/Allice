# Allice

A local-first, voice-controlled desktop assistant with a live 3D HUD, smart turn detection, screen vision, dynamic Windows app launching, and MCP tool support.

## What Problem It Solves

Most voice assistants force you into either cloud lock-in or tedious manual setup. Allice gives you a single voice loop + 3D HUD that works out of the box with **your choice of Gemini (cloud) or Ollama (local)**, guides you through setup in the browser on first launch, and lets you talk hands-free with wake-word or push-to-talk hotkey fallback.

---

## Architecture

```text
Mic (sounddevice)
  └─▶ Wake Word (optional .pkl / .onnx) or Hotkey (F8) / HUD TALK button
        └─▶ Local STT (faster-whisper + Smart Turn Detection)
              └─▶ LLM Brain (Gemini API or Local Ollama)
                    ├── Built-in PC Tools (open_app, see_screen, interact_screen)
                    └── MCP Tools (mcp_servers.json — e.g. Composio)
                          └─▶ Pipelined TTS (edge-tts + pygame.mixer)
                                └─▶ Live HUD (127.0.0.1:3000 ◀── 127.0.0.1:8765/state)
```

### Key Features
- **First-Run Setup Wizard & Settings UI:** Automatically opens in the HUD when no `config.json` exists, with live **Test Connection** (Gemini), **Ollama auto-detection**, **Mic selector**, **Test Voice**, and port/monitor settings.
- **Dual LLM Backend:** Use **Gemini** (cloud) or **Ollama** (100% local), switchable via HUD button or voice (*"switch to local"* / *"switch to Gemini"*), with automatic fallback on quota errors.
- **Local STT + Smart Turn Detection:** Runs `faster-whisper` locally on CPU (`int8`) or CUDA, checking short pauses semantically so it responds quickly without cutting off mid-thought.
- **Optional Wake Word + Hotkey Fallback:** Uses a custom wake word if present, or falls back cleanly to `F8` push-to-talk and the HUD **TALK** button.
- **Screen Vision & App Launching:** `see_screen`, `interact_screen`, and dynamic `open_app` (discovers installed Windows apps automatically—no hardcoded app list).
- **MCP Support:** Standard `mcp_servers.json` client using the official `mcp` Python SDK.

---

## Quick Start (Windows)

### Option 1: One-Step Launch (`start.bat`)
1. Clone this repository and double-click `start.bat` (or run `start.bat` in CMD/PowerShell).
2. `start.bat` automatically creates `.venv`, installs `requirements.txt`, launches the HUD (`http://127.0.0.1:3000`), and opens the **First-Run Setup Wizard**.
3. Follow the wizard to pick **Gemini** (paste your API key) or **Ollama** (pick a pulled local model), select your mic and voice, and click **Save & Start Allice**.

### Option 2: Manual Python Setup
```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```
Then open `http://127.0.0.1:3000` (serve `hud/out` or run `npm run dev` inside `hud/`).

---

## First-Run Setup: Gemini vs. Ollama

- **Gemini (Cloud):** Get a free API key from [Google AI Studio](https://aistudio.google.com/), paste it in the Setup Wizard, and click **Test Connection**. Your key is saved locally in `.env` (gitignored).
- **Ollama (Local):** Install [Ollama](https://ollama.com/), pull a model (e.g. `ollama pull llama3.2`), and make sure Ollama is running. Click **Refresh** in the Setup Wizard to select your model.

---

## Troubleshooting

- **No microphone detected / wrong mic:** Open **SETTINGS** in the HUD top-right, pick your microphone from the dropdown, and save.
- **Ollama not detected:** Run `ollama serve` in a terminal and pull at least one model (`ollama pull llama3.2`), then click **Refresh** in Settings.
- **`edge-tts` plays no audio or errors:** `edge-tts` requires an internet connection and an active Windows audio output device. Use **Test Voice** in Settings to verify `pygame.mixer` playback.
- **No wake-word model:** That's normal on a fresh clone—Allice automatically falls back to **`F8`** push-to-talk and the HUD **TALK** button. You can also train a custom wake word using `trainer/train_wakeword.py`.
- **Single monitor only:** In **SETTINGS**, uncheck *"Open fullscreen on second monitor"* so the HUD opens normally on your primary screen.

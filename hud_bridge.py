"""HTTP telemetry and setup/settings bridge between Allice Python engine and the HUD."""

from __future__ import annotations

import json
import os
import shutil
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import httpx2
import psutil
import sounddevice as sd
from google import genai

from config import config_exists, load_config, resolve_path, save_config, save_env_keys
from tts import POPULAR_VOICES, EdgeTTSAdapter

try:
    import pynvml

    pynvml.nvmlInit()
    _NVML_HANDLE = pynvml.nvmlDeviceGetHandleByIndex(0)
except Exception:
    _NVML_HANDLE = None

VALID_STATES = {"IDLE", "LISTENING", "THINKING", "SPEAKING"}


def _read_vram() -> dict[str, int] | None:
    if _NVML_HANDLE is None:
        return None
    try:
        info = pynvml.nvmlDeviceGetMemoryInfo(_NVML_HANDLE)
        return {
            "used": int(info.used // (1024 * 1024)),
            "total": int(info.total // (1024 * 1024)),
        }
    except Exception:
        return None


def _list_input_devices() -> list[dict[str, Any]]:
    devices: list[dict[str, Any]] = []
    try:
        default_in = sd.default.device[0] if isinstance(sd.default.device, (list, tuple)) else sd.default.device
        for idx, dev in enumerate(sd.query_devices()):
            if int(dev.get("max_input_channels", 0)) > 0:
                devices.append({
                    "index": idx,
                    "name": str(dev.get("name", f"Mic {idx}")),
                    "is_default": idx == default_in,
                })
    except Exception:
        pass
    return devices


def _detect_ollama(ollama_url: str = "http://127.0.0.1:11434") -> dict[str, Any]:
    installed = shutil.which("ollama") is not None
    running = False
    models: list[str] = []
    try:
        resp = httpx2.get(f"{ollama_url.rstrip('/')}/api/tags", timeout=1.5)
        if resp.status_code == 200:
            running = True
            installed = True
            data = resp.json()
            models = [str(m.get("name", "")) for m in data.get("models", []) if m.get("name")]
    except Exception:
        pass
    return {"installed": installed, "running": running, "models": models}


def _wakeword_available(cfg: dict[str, Any]) -> bool:
    rel = cfg.get("wakeword", {}).get("model_path", "wakeword/alice.pkl")
    candidates = [
        resolve_path(rel),
        resolve_path("wakeword/alice.pkl"),
        resolve_path("models/wakeword/alice.pkl"),
        resolve_path("wakeword/alice.onnx"),
        resolve_path("models/wakeword/alice.onnx"),
    ]
    return any(p.exists() for p in candidates)


class HudBridge:
    """Thread-safe state store and local HTTP server for the live HUD & setup wizard."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 8765,
        active_model: str = "GEMINI",
        needs_setup: bool | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self._lock = threading.Lock()
        self.stop_event = threading.Event()
        self.shutdown_event = threading.Event()
        self.setup_complete_event = threading.Event()
        self.config_updated_event = threading.Event()
        self.manual_trigger_event = threading.Event()
        self.mic_enabled = True

        cfg = load_config()
        setup_needed = (not config_exists()) if needs_setup is None else bool(needs_setup)
        if not setup_needed:
            self.setup_complete_event.set()

        self._state: dict[str, Any] = {
            "source": "live",
            "state": "IDLE",
            "activity": "idle",
            "emotion": "calm",
            "busy": False,
            "level": 0.0,
            "active_model": active_model,
            "use_local": False,
            "gemini_locked": False,
            "needs_setup": setup_needed,
            "wakeword_available": _wakeword_available(cfg),
            "config": cfg,
            "has_gemini_key": bool(os.environ.get("GEMINI_API_KEY", "").strip()),
            "has_composio_key": bool(
                os.environ.get("COMPOSIO_API_KEY", "").strip()
                or os.environ.get("COMPOSIO_CONSUMER_KEY", "").strip()
            ),
            "heard": "",
            "reply": "",
            "line": "",
            "line_i": 0,
            "lines": [],
            "lang": "en",
            "voice": "wakeword",
            "mic": True,
            "think": False,
            "tools": {},
            "models": [{"name": active_model, "status": "active"}],
        }
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._last_cpu: float | None = None
        self._last_ram: float | None = None
        self._last_vram: dict[str, int] | None = None
        self._last_sys_ts: float = 0.0
        psutil.cpu_percent(interval=None)

    def start(self) -> None:
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            def _send_cors_headers(self) -> None:
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Allice-HUD")

            def _send_json(self, code: int, payload: dict[str, Any]) -> None:
                body = json.dumps(payload).encode("utf-8")
                try:
                    self.send_response(code)
                    self._send_cors_headers()
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
                    pass

            def _read_json(self) -> dict[str, Any]:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length > 0 else b"{}"
                try:
                    data = json.loads(raw.decode("utf-8"))
                    return data if isinstance(data, dict) else {}
                except Exception:
                    return {}

            def do_OPTIONS(self) -> None:  # noqa: N802
                self.send_response(204)
                self._send_cors_headers()
                self.end_headers()

            def do_GET(self) -> None:  # noqa: N802
                path = self.path.split("?")[0]
                if path == "/state":
                    self._send_json(200, bridge.snapshot())
                elif path == "/setup/options":
                    cfg = load_config()
                    ollama_url = str(cfg.get("llm", {}).get("ollama_url", "http://127.0.0.1:11434"))
                    self._send_json(
                        200,
                        {
                            "mics": _list_input_devices(),
                            "ollama": _detect_ollama(ollama_url),
                            "voices": POPULAR_VOICES,
                            "wakeword_found": _wakeword_available(cfg),
                        },
                    )
                else:
                    self.send_response(404)
                    self.end_headers()

            def do_POST(self) -> None:  # noqa: N802
                path = self.path.split("?")[0]
                body = self._read_json()

                if path == "/command":
                    bridge._handle_command(body)
                    self._send_json(200, {"ok": True})
                    return

                if path == "/setup/test-gemini":
                    key = str(body.get("api_key") or os.environ.get("GEMINI_API_KEY", "")).strip()
                    model = str(body.get("model") or "gemini-3.5-flash-lite").strip()
                    if not key:
                        self._send_json(200, {"ok": False, "message": "Enter a Gemini API key first."})
                        return
                    try:
                        client = genai.Client(api_key=key)
                        resp = client.models.generate_content(model=model, contents="Reply with OK.")
                        text = (resp.text or "").strip()
                        self._send_json(200, {"ok": True, "message": f"Connected ({model}): {text[:40]}"})
                    except Exception as exc:
                        self._send_json(200, {"ok": False, "message": str(exc)[:200]})
                    return

                if path == "/setup/test-tts":
                    voice = str(body.get("voice") or "en-US-JennyNeural").strip()
                    try:
                        tts = EdgeTTSAdapter(voice=voice)
                        tts.speak("Hello, I am Allice. Voice output is working.")
                        self._send_json(200, {"ok": True, "message": f"Played sample with {voice}."})
                    except Exception as exc:
                        self._send_json(200, {"ok": False, "message": str(exc)[:200]})
                    return

                if path == "/setup/save":
                    cfg_patch = body.get("config") or {}
                    gemini_key = body.get("gemini_api_key")
                    composio_key = body.get("composio_api_key")
                    save_env_keys(gemini_api_key=gemini_key, composio_api_key=composio_key)
                    saved = save_config(cfg_patch)
                    bridge._apply_saved_config(saved)
                    self._send_json(200, {"ok": True, "config": saved})
                    return

                self.send_response(404)
                self.end_headers()

            def log_message(self, format: str, *args: Any) -> None:
                return

        self._server = ThreadingHTTPServer((self.host, self.port), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    def _apply_saved_config(self, saved: dict[str, Any]) -> None:
        with self._lock:
            self._state["config"] = saved
            self._state["needs_setup"] = False
            self._state["wakeword_available"] = _wakeword_available(saved)
            self._state["has_gemini_key"] = bool(os.environ.get("GEMINI_API_KEY", "").strip())
            self._state["has_composio_key"] = bool(
                os.environ.get("COMPOSIO_API_KEY", "").strip()
                or os.environ.get("COMPOSIO_CONSUMER_KEY", "").strip()
            )
        self.setup_complete_event.set()
        self.config_updated_event.set()

    def _handle_command(self, cmd: dict[str, Any]) -> None:
        ctype = cmd.get("type")
        with self._lock:
            if ctype == "mic":
                on = bool(cmd.get("on", True))
                self.mic_enabled = on
                self._state["mic"] = on
                self._state["voice"] = "wakeword" if on else "paused"
            elif ctype == "stop":
                self.stop_event.set()
            elif ctype == "shutdown":
                self.stop_event.set()
                self.shutdown_event.set()
                self.setup_complete_event.set()
            elif ctype == "trigger":
                self.manual_trigger_event.set()
            elif ctype == "lang":
                lang = str(cmd.get("lang", "en"))
                if lang in ("en", "ka"):
                    self._state["lang"] = lang
            elif ctype == "backend":
                if not self._state.get("gemini_locked", False):
                    use_local = bool(cmd.get("use_local", False))
                    self._state["use_local"] = use_local
                    self._state["active_model"] = "LOCAL OLLAMA" if use_local else self._state.get("_gemini_label", "GEMINI")
                    status = "working" if self._state["state"] == "THINKING" else "active"
                    self._state["models"] = [{"name": self._state["active_model"], "status": status}]

    def set_tool(self, name: str, tool_info: dict[str, Any]) -> None:
        entry = dict(tool_info)
        entry.setdefault("ts", time.time())
        entry.setdefault("name", name)
        entry.setdefault("status", "running")
        with self._lock:
            self._state["tools"][name] = entry

    def clear_tool(self, name: str) -> None:
        with self._lock:
            self._state["tools"].pop(name, None)

    def clear_tools(self) -> None:
        with self._lock:
            self._state["tools"] = {}

    def set_active_model(self, model_label: str) -> None:
        label = model_label.strip().upper() or "GEMINI"
        with self._lock:
            if not label.startswith("LOCAL"):
                self._state["_gemini_label"] = label
            self._state["active_model"] = label
            status = "working" if self._state["state"] == "THINKING" else "active"
            self._state["models"] = [{"name": label, "status": status}]

    def set_backend_state(self, use_local: bool, gemini_locked: bool, model_label: str) -> None:
        label = model_label.strip().upper() or "GEMINI"
        with self._lock:
            self._state["use_local"] = bool(use_local)
            self._state["gemini_locked"] = bool(gemini_locked)
            if not label.startswith("LOCAL"):
                self._state["_gemini_label"] = label
            self._state["active_model"] = label
            status = "working" if self._state["state"] == "THINKING" else "active"
            self._state["models"] = [{"name": label, "status": status}]

    def get_use_local(self) -> bool:
        with self._lock:
            return bool(self._state.get("use_local", False))

    def set_state(self, state: str) -> None:
        upper = state.strip().upper()
        if upper not in VALID_STATES:
            raise ValueError(f"Invalid HUD state: {state}")
        lower = upper.lower()
        with self._lock:
            self._state["state"] = upper
            self._state["activity"] = lower
            self._state["busy"] = upper == "THINKING"
            self._state["emotion"] = "thinking" if upper == "THINKING" else "calm"
            model_name = self._state["active_model"]
            model_status = "working" if upper == "THINKING" else "active"
            self._state["models"] = [{"name": model_name, "status": model_status}]
            if upper in ("IDLE", "THINKING"):
                self._state["level"] = 0.0

    def set_level(self, level: float) -> None:
        clamped = max(0.0, min(1.0, float(level)))
        with self._lock:
            self._state["level"] = clamped

    def get_lang(self) -> str:
        with self._lock:
            return str(self._state.get("lang", "en"))

    def set_heard(self, text: str) -> None:
        with self._lock:
            self._state["heard"] = text

    def set_reply(self, text: str) -> None:
        with self._lock:
            self._state["reply"] = text
            self._state["line_i"] = 0
            self._state["lines"] = []

    def set_subtitle(self, index: int, lines: list[str]) -> None:
        with self._lock:
            self._state["line_i"] = max(0, int(index))
            self._state["lines"] = list(lines)
            if 0 <= index < len(lines):
                self._state["line"] = lines[index]

    def snapshot(self) -> dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            if now - self._last_sys_ts >= 1.0 or self._last_ram is None:
                sample = float(psutil.cpu_percent(interval=None))
                if sample > 0.0 or self._last_cpu is None:
                    self._last_cpu = sample if sample > 0.0 else None
                self._last_ram = psutil.virtual_memory().percent
                self._last_vram = _read_vram()
                self._last_sys_ts = now
            data = dict(self._state)
            data["cpu"] = self._last_cpu
            data["ram"] = self._last_ram
            data["vram"] = self._last_vram
        data["ts"] = time.time()
        return data

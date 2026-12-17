"""Allice entrypoint: First-Run Setup -> Wake Word / Hotkey -> Smart Turn STT -> Brain -> Pipelined TTS + HUD."""

from __future__ import annotations

import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import scipy.signal
import sounddevice as sd
from pynput import keyboard

import tools
from brain import BrainRouter
from config import config_exists, load_config, resolve_path
from hud_bridge import HudBridge
from mcp_client import MCPManager
from stt import LocalSTT
from tts import EdgeTTSAdapter

SAMPLE_RATE = 16000
FRAME_SAMPLES = 1280  # 80 ms per frame at 16 kHz
SHORT_PAUSE_SEC = 0.55
EXTENDED_PAUSE_SEC = 1.8
INITIAL_GRACE_SEC = 2.0
MAX_RECORD_SEC = 15.0
POST_SPEECH_LISTEN_SEC = 20.0
MIN_RMS_FLOOR = 0.005
MAX_RMS_FLOOR = 0.035

_INCOMPLETE_ENDINGS = {
    "and", "or", "but", "so", "because", "if", "when", "while", "though",
    "although", "unless", "until", "that", "which", "who", "whom", "whose",
    "where", "to", "of", "in", "on", "at", "for", "with", "from", "by",
    "about", "as", "into", "like", "the", "a", "an", "my", "your", "our",
    "their", "this", "these", "those", "is", "are", "was", "were", "be",
    "being", "been", "have", "has", "had", "do", "does", "did", "can",
    "could", "will", "would", "should", "may", "might", "must", "um", "uh",
    "erm", "hmm", "wait", "actually",
}


def _frame_rms(frame: np.ndarray) -> float:
    floats = frame.astype(np.float32) / 32768.0
    return float(np.sqrt(np.mean(floats * floats)))


def _calibrate_noise_floor(stream: sd.InputStream, frames: int = 5) -> float:
    samples: list[float] = []
    for _ in range(frames):
        data, _ = stream.read(FRAME_SAMPLES)
        samples.append(_frame_rms(data[:, 0]))
    median_rms = float(np.median(samples)) if samples else MIN_RMS_FLOOR
    return min(MAX_RMS_FLOOR, max(MIN_RMS_FLOOR, median_rms * 2.2))


def extract_features(audio_data: np.ndarray) -> np.ndarray:
    if len(audio_data) == 0:
        return np.zeros(3, dtype=np.float32)
    floats = audio_data.astype(np.float32)
    energy = np.sqrt(np.mean(floats * floats))
    zcr = np.mean(np.abs(np.diff(np.signbit(audio_data).astype(int))))
    try:
        f, Pxx = scipy.signal.welch(floats, fs=SAMPLE_RATE, nperseg=min(256, len(audio_data)))
        total_power = np.sum(Pxx)
        centroid = np.sum(f * Pxx) / total_power if total_power > 0 else 0.0
    except Exception:
        centroid = 0.0
    return np.array([energy, zcr, centroid], dtype=np.float32)


def is_turn_complete(text: str) -> bool:
    stripped = text.strip()
    if not stripped or stripped.endswith(("...", ",", ";", ":", "-")):
        return False
    body = stripped[:-1].strip() if stripped.endswith((".", "?", "!")) else stripped
    words = body.lower().split()
    if not words:
        return False
    return words[-1].strip(".,!?;:\"'()-") not in _INCOMPLETE_ENDINGS


def _load_wakeword(cfg: dict[str, Any]) -> tuple[str, Any]:
    """Load optional wake-word model (.pkl or .onnx); return ('none', None) if skipped/missing."""
    ww_cfg = cfg.get("wakeword", {})
    mode = str(ww_cfg.get("mode", "auto")).lower()
    if mode in ("hotkey", "hud"):
        return "none", None

    rel = ww_cfg.get("model_path", "wakeword/alice.pkl")
    candidates = [
        resolve_path(rel),
        resolve_path("wakeword/alice.pkl"),
        resolve_path("models/wakeword/alice.pkl"),
        resolve_path("wakeword/alice.onnx"),
        resolve_path("models/wakeword/alice.onnx"),
    ]
    for path in candidates:
        if not path.exists():
            continue
        try:
            if path.suffix.lower() == ".pkl":
                return "pkl", joblib.load(path)
            if path.suffix.lower() == ".onnx":
                from openwakeword.model import Model as WakeWordModel

                return "onnx", WakeWordModel(wakeword_models=[str(path)], inference_framework="onnx")
        except Exception as exc:
            print(f"[WakeWord] Failed to load {path}: {exc}")
    return "none", None


def _start_hotkey_listener(hotkey_name: str, trigger_event: threading.Event) -> keyboard.Listener | None:
    """Start a global push-to-talk hotkey listener (e.g. 'f8')."""
    target = hotkey_name.strip().lower()
    target_key = getattr(keyboard.Key, target, None)

    def _on_press(key: Any) -> None:
        if target_key is not None and key == target_key:
            trigger_event.set()
        elif hasattr(key, "char") and key.char and key.char.lower() == target:
            trigger_event.set()

    try:
        listener = keyboard.Listener(on_press=_on_press)
        listener.daemon = True
        listener.start()
        return listener
    except Exception as exc:
        print(f"[Hotkey] Could not bind '{hotkey_name}': {exc}")
        return None


def _record_utterance(
    stream: sd.InputStream,
    hud: HudBridge,
    stt: LocalSTT,
    lang: str,
    noise_floor: float,
    initial_frames: list[np.ndarray] | None = None,
) -> tuple[np.ndarray, str]:
    chunks: list[np.ndarray] = list(initial_frames) if initial_frames else []
    frame_sec = FRAME_SAMPLES / SAMPLE_RATE
    short_pause_frames = max(1, int(round(SHORT_PAUSE_SEC / frame_sec)))
    extended_pause_frames = max(short_pause_frames + 1, int(round(EXTENDED_PAUSE_SEC / frame_sec)))
    max_frames = int(round(MAX_RECORD_SEC / frame_sec))
    grace_frames = int(round(INITIAL_GRACE_SEC / frame_sec))

    silent_run = 0
    heard_speech = bool(initial_frames)
    checked_pause = False
    cached_text = ""

    for idx in range(max_frames):
        if hud.shutdown_event.is_set():
            break
        data, _ = stream.read(FRAME_SAMPLES)
        frame = data[:, 0].copy()
        chunks.append(frame)

        rms = _frame_rms(frame)
        hud.set_level(min(1.0, rms * 10.0))

        if rms >= noise_floor:
            heard_speech = True
            silent_run = 0
            checked_pause = False
            cached_text = ""
        else:
            if heard_speech or idx >= grace_frames:
                silent_run += 1

        if heard_speech and silent_run == short_pause_frames and not checked_pause:
            checked_pause = True
            cached_text = stt.transcribe(np.concatenate(chunks), lang=lang)
            if is_turn_complete(cached_text):
                break

        if silent_run >= extended_pause_frames:
            break

    hud.set_level(0.0)
    if not heard_speech or not chunks:
        return np.array([], dtype=np.int16), ""
    return np.concatenate(chunks), cached_text


def _detect_backend_switch(user_text: str) -> bool | None:
    low = user_text.lower()
    local_phrases = (
        "turn to ollama", "switch to ollama", "use ollama",
        "turn to local", "switch to local", "use local",
        "switch to allice", "turn to allice", "switch to alice", "turn to alice",
    )
    cloud_phrases = (
        "turn to gemini", "switch to gemini", "use gemini",
        "turn to cloud", "switch to cloud", "use cloud",
    )
    if any(p in low for p in local_phrases):
        return True
    if any(p in low for p in cloud_phrases):
        return False
    return None


def _apply_backend_switch(target_local: bool, hud: HudBridge, brain: BrainRouter) -> str:
    if target_local:
        hud.set_state("THINKING")
        hud.set_active_model("LOADING LOCAL...")
        hud.set_reply("Loading local Ollama model...")
        try:
            brain.warmup_local()
        except Exception as exc:
            print(f"[Brain] Ollama warmup failed: {exc}")
            hud.set_backend_state(brain.use_local, brain.gemini_locked, brain.display_name)
            return "Could not start the local Ollama model. Make sure Ollama is running."
        brain.set_use_local(True)
        hud.set_backend_state(brain.use_local, brain.gemini_locked, brain.display_name)
        return "Switched to local Ollama model."

    if not brain.set_use_local(False):
        hud.set_backend_state(brain.use_local, brain.gemini_locked, brain.display_name)
        return "Gemini is locked for this session due to quota limits."

    hud.set_state("THINKING")
    hud.set_active_model("CONNECTING GEMINI...")
    brain.stop_local()
    hud.set_backend_state(brain.use_local, brain.gemini_locked, brain.display_name)
    return "Switched to Gemini cloud model."


def _respond(
    audio: np.ndarray,
    prefetched_text: str,
    hud: HudBridge,
    stt: LocalSTT,
    brain: BrainRouter,
    tts: EdgeTTSAdapter,
    active_lang: str,
) -> bool:
    if audio.size == 0:
        return False

    hud.set_state("THINKING")
    user_text = prefetched_text or stt.transcribe(audio, lang=active_lang)
    if not user_text:
        print("[STT] No speech recognized.")
        hud.set_state("IDLE")
        return False

    print(f"[You ({active_lang})] {user_text}")
    hud.set_heard(user_text)

    switch_target = _detect_backend_switch(user_text)
    if switch_target is not None:
        reply = _apply_backend_switch(switch_target, hud, brain)
    else:
        desired_local = hud.get_use_local()
        if desired_local != brain.use_local:
            _apply_backend_switch(desired_local, hud, brain)
        try:
            reply = brain.ask(user_text, lang=active_lang, on_tool=hud.set_tool)
            hud.set_backend_state(brain.use_local, brain.gemini_locked, brain.display_name)
        except Exception as exc:
            print(f"[Brain Error] {exc}", file=sys.stderr)
            traceback.print_exc()
            reply = "Sorry, I hit an error reaching the AI backend."

    if not reply:
        hud.set_state("IDLE")
        return False

    print(f"[Allice] {reply}")
    hud.stop_event.clear()

    def _on_tts_start() -> None:
        hud.set_reply(reply)
        hud.set_state("SPEAKING")

    tts.speak(
        reply,
        stop_event=hud.stop_event,
        on_level=hud.set_level,
        on_start=_on_tts_start,
        on_sentence=lambda idx, lines: hud.set_subtitle(idx, lines),
        lang=active_lang,
    )
    return True


def main() -> int:
    cfg = load_config()
    hud_cfg = cfg.get("hud", {})
    bridge_host = str(hud_cfg.get("bridge_host", "127.0.0.1"))
    bridge_port = int(hud_cfg.get("bridge_port", 8765))
    first_run = not config_exists()

    # Priority 1: Start HUD bridge immediately so the HUD (and first-run wizard) connects right away.
    hud = HudBridge(host=bridge_host, port=bridge_port, active_model="SETUP" if first_run else "GEMINI", needs_setup=first_run)
    hud.start()
    hud.set_state("IDLE")
    print(f"[Allice] Live HUD bridge running on http://{bridge_host}:{bridge_port}/state")

    if first_run:
        print("[Allice] First run detected — waiting for setup wizard in the HUD...")
        while not hud.setup_complete_event.is_set() and not hud.shutdown_event.is_set():
            time.sleep(0.2)
        if hud.shutdown_event.is_set():
            hud.stop()
            return 0
        cfg = load_config()

    hud.config_updated_event.clear()

    # Priority 2: Core voice pipeline.
    print("[Allice] Initializing AI brain...")
    brain = BrainRouter(cfg=cfg)
    hud.set_backend_state(brain.use_local, brain.gemini_locked, brain.display_name)

    stt_cfg = cfg.get("stt", {})
    print(f"[Allice] Initializing faster-whisper STT ({stt_cfg.get('model_size', 'base.en')})...")
    stt = LocalSTT(
        model_size=str(stt_cfg.get("model_size", "base.en")),
        device=str(stt_cfg.get("device", "cpu")),
        compute_type=str(stt_cfg.get("compute_type", "int8")),
    )
    mic_device = stt_cfg.get("mic_device")

    tts_cfg = cfg.get("tts", {})
    tts = EdgeTTSAdapter(voice=str(tts_cfg.get("voice", "en-US-JennyNeural")))

    ww_type, ww_model = _load_wakeword(cfg)
    ww_threshold = float(cfg.get("wakeword", {}).get("threshold", 0.25))
    hotkey = str(cfg.get("wakeword", {}).get("hotkey", "f8"))
    hotkey_listener = _start_hotkey_listener(hotkey, hud.manual_trigger_event)

    # Priority 3: Background MCP + app discovery.
    mcp = MCPManager()

    def _load_extras() -> None:
        try:
            mcp.connect_all()
            if mcp.function_declarations:
                brain.attach_mcp(mcp)
        except Exception as exc:
            print(f"[MCP] Background init error: {exc}")
        try:
            tools._get_installed_apps()
        except Exception:
            pass

    threading.Thread(target=_load_extras, daemon=True).start()

    print(f"[Allice] Active backend: {brain.display_name}")
    if ww_type == "none":
        print(f"[Allice] Trigger: Press '{hotkey.upper()}' or click TALK in the HUD.")
    else:
        print(f"[Allice] Trigger: Say 'Alice', press '{hotkey.upper()}', or click TALK in the HUD.")

    noise_floor = MIN_RMS_FLOOR

    try:
        while not hud.shutdown_event.is_set():
            if hud.config_updated_event.is_set():
                hud.config_updated_event.clear()
                cfg = load_config()
                brain.reload_from_config(cfg)
                tts.set_voice(str(cfg.get("tts", {}).get("voice", "en-US-JennyNeural")))
                mic_device = cfg.get("stt", {}).get("mic_device")
                ww_type, ww_model = _load_wakeword(cfg)
                hud.set_backend_state(brain.use_local, brain.gemini_locked, brain.display_name)

            triggered_audio: np.ndarray = np.array([], dtype=np.int16)
            prefetched_text = ""
            active_lang = hud.get_lang()

            with sd.InputStream(
                samplerate=SAMPLE_RATE,
                channels=1,
                dtype="int16",
                blocksize=FRAME_SAMPLES,
                device=mic_device,
            ) as stream:
                noise_floor = _calibrate_noise_floor(stream)
                if ww_type == "onnx" and ww_model is not None:
                    ww_model.reset()
                hud.set_state("IDLE")

                while not hud.shutdown_event.is_set() and not hud.config_updated_event.is_set():
                    if hud.get_use_local() != brain.use_local:
                        _apply_backend_switch(hud.get_use_local(), hud, brain)
                        hud.set_state("IDLE")

                    if hud.manual_trigger_event.is_set():
                        hud.manual_trigger_event.clear()
                        print("\n[Trigger] Manual/Hotkey activated")
                        hud.set_state("LISTENING")
                        hud.set_heard("")
                        active_lang = hud.get_lang()
                        triggered_audio, prefetched_text = _record_utterance(
                            stream, hud, stt, active_lang, noise_floor
                        )
                        break

                    data, _ = stream.read(FRAME_SAMPLES)
                    frame = data[:, 0]

                    if ww_type == "none":
                        continue

                    if ww_type == "pkl":
                        if _frame_rms(frame) < noise_floor:
                            continue
                        feat = extract_features(frame)
                        probs = ww_model.predict_proba([feat])[0]
                        prob = float(probs[1]) if len(probs) > 1 else float(probs[0])
                        triggered = prob >= ww_threshold
                    else:
                        scores = ww_model.predict(frame)
                        prob = float(scores.get("alice", 0.0))
                        triggered = prob >= 0.45

                    if triggered:
                        print(f"\n[WakeWord] detected (score={prob:.2f})")
                        hud.set_state("LISTENING")
                        hud.set_heard("")
                        active_lang = hud.get_lang()
                        triggered_audio, prefetched_text = _record_utterance(
                            stream, hud, stt, active_lang, noise_floor
                        )
                        break

            if hud.shutdown_event.is_set() or hud.config_updated_event.is_set():
                continue

            if not _respond(triggered_audio, prefetched_text, hud, stt, brain, tts, active_lang):
                hud.set_state("IDLE")
                continue

            while not hud.shutdown_event.is_set():
                follow_audio: np.ndarray = np.array([], dtype=np.int16)
                follow_text = ""
                active_lang = hud.get_lang()

                hud.set_state("LISTENING")
                with sd.InputStream(
                    samplerate=SAMPLE_RATE,
                    channels=1,
                    dtype="int16",
                    blocksize=FRAME_SAMPLES,
                    device=mic_device,
                ) as listen_stream:
                    start = time.monotonic()
                    while time.monotonic() - start < POST_SPEECH_LISTEN_SEC:
                        if hud.shutdown_event.is_set():
                            break
                        data, _ = listen_stream.read(FRAME_SAMPLES)
                        frame = data[:, 0].copy()
                        rms = _frame_rms(frame)
                        hud.set_level(min(1.0, rms * 10.0))
                        if rms >= noise_floor or hud.manual_trigger_event.is_set():
                            hud.manual_trigger_event.clear()
                            active_lang = hud.get_lang()
                            follow_audio, follow_text = _record_utterance(
                                listen_stream,
                                hud,
                                stt,
                                active_lang,
                                noise_floor,
                                initial_frames=[frame],
                            )
                            break
                    hud.set_level(0.0)

                if hud.shutdown_event.is_set() or follow_audio.size == 0:
                    break

                if not _respond(follow_audio, follow_text, hud, stt, brain, tts, active_lang):
                    break

            hud.set_state("IDLE")

    except KeyboardInterrupt:
        print("\n[Allice] Shutting down...")
    finally:
        if hotkey_listener is not None:
            hotkey_listener.stop()
        hud.stop()
        mcp.close()
        brain.stop_local()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

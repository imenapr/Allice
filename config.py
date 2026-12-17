"""Configuration and local secret management for Allice."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent
CONFIG_PATH = ROOT_DIR / "config.json"
ENV_PATH = ROOT_DIR / ".env"

DEFAULT_CONFIG: dict[str, Any] = {
    "llm": {
        "provider": "gemini",
        "gemini_model": "gemini-3.5-flash-lite",
        "ollama_model": "llama3.2",
        "ollama_url": "http://127.0.0.1:11434",
    },
    "stt": {
        "model_size": "base.en",
        "device": "cpu",
        "compute_type": "int8",
        "mic_device": None,
    },
    "wakeword": {
        "mode": "auto",  # auto | wakeword | hotkey | hud
        "model_path": "wakeword/alice.pkl",
        "threshold": 0.25,
        "hotkey": "f8",
    },
    "tts": {
        "engine": "edge-tts",
        "voice": "en-US-JennyNeural",
    },
    "hud": {
        "bridge_host": "127.0.0.1",
        "bridge_port": 8765,
        "hud_port": 3000,
        "fullscreen_second_monitor": True,
    },
}


def config_exists() -> bool:
    return CONFIG_PATH.exists()


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config() -> dict[str, Any]:
    """Load config.json merged over DEFAULT_CONFIG, plus .env into os.environ."""
    load_dotenv(ENV_PATH, override=False)
    if not CONFIG_PATH.exists():
        return copy.deepcopy(DEFAULT_CONFIG)
    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return _deep_merge(DEFAULT_CONFIG, raw)
    except Exception:
        pass
    return copy.deepcopy(DEFAULT_CONFIG)


def save_config(cfg: dict[str, Any]) -> dict[str, Any]:
    """Persist sanitized config.json (no API keys) and return the merged config."""
    merged = _deep_merge(DEFAULT_CONFIG, cfg)
    CONFIG_PATH.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
    return merged


def save_env_keys(
    gemini_api_key: str | None = None,
    composio_api_key: str | None = None,
) -> None:
    """Update .env with provided keys without deleting unrelated entries."""
    lines: list[str] = []
    if ENV_PATH.exists():
        lines = ENV_PATH.read_text(encoding="utf-8").splitlines()

    updates: dict[str, str] = {}
    if gemini_api_key is not None and gemini_api_key.strip():
        clean = gemini_api_key.strip().strip('"').strip("'")
        updates["GEMINI_API_KEY"] = clean
        os.environ["GEMINI_API_KEY"] = clean
    if composio_api_key is not None and composio_api_key.strip():
        clean = composio_api_key.strip().strip('"').strip("'")
        updates["COMPOSIO_API_KEY"] = clean
        os.environ["COMPOSIO_API_KEY"] = clean

    if not updates:
        return

    seen: set[str] = set()
    new_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        replaced = False
        for k, v in updates.items():
            if stripped.startswith(f"{k}="):
                new_lines.append(f"{k}={v}")
                seen.add(k)
                replaced = True
                break
        if not replaced:
            new_lines.append(line)

    for k, v in updates.items():
        if k not in seen:
            new_lines.append(f"{k}={v}")

    ENV_PATH.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def resolve_path(rel_or_abs: str | Path) -> Path:
    """Resolve a path relative to ROOT_DIR if not already absolute."""
    p = Path(rel_or_abs)
    return p if p.is_absolute() else ROOT_DIR / p

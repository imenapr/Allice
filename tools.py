"""Dynamic PC tools for Allice: screen vision, UI interaction, and smart app launching."""

from __future__ import annotations

import difflib
import io
import json
import os
import shutil
import subprocess
import time
import winreg
from pathlib import Path
from typing import Any

import pyautogui
import pyperclip
from PIL import Image, ImageGrab

pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.05

_APP_CACHE_TTL_SEC = 300.0
_app_cache: list[tuple[str, str, str]] = []  # (display_name, kind, target)
_app_cache_ts: float = 0.0

# Tracks the last captured screenshot's mapping to real screen pixels.
_last_screen_map: dict[str, int] = {
    "screen_w": 1920,
    "screen_h": 1080,
    "img_w": 1280,
    "img_h": 720,
}


def _scan_shortcuts() -> list[tuple[str, str, str]]:
    """Discover .lnk and .url shortcuts from Start Menu and Desktop."""
    roots = [
        Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        Path.home() / "Desktop",
    ]
    found: list[tuple[str, str, str]] = []
    for root in roots:
        if not root.exists():
            continue
        for item in root.rglob("*"):
            if item.suffix.lower() in (".lnk", ".url") and item.is_file():
                name = item.stem.strip()
                if name and "uninstall" not in name.lower():
                    found.append((name, "file", str(item)))
    return found


def _scan_app_paths() -> list[tuple[str, str, str]]:
    """Discover executables registered in Windows App Paths."""
    found: list[tuple[str, str, str]] = []
    subkey = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, subkey) as key:
                count = winreg.QueryInfoKey(key)[0]
                for idx in range(count):
                    exe_name = winreg.EnumKey(key, idx)
                    try:
                        with winreg.OpenKey(key, exe_name) as app_key:
                            exe_path, _ = winreg.QueryValueEx(app_key, "")
                            if exe_path:
                                clean_path = str(exe_path).strip().strip('"')
                                stem = Path(exe_name).stem.strip()
                                found.append((stem, "file", clean_path))
                    except OSError:
                        continue
        except OSError:
            continue
    return found


def _scan_uwp_apps() -> list[tuple[str, str, str]]:
    """Discover Microsoft Store / UWP apps dynamically via Get-StartApps."""
    found: list[tuple[str, str, str]] = []
    try:
        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress",
            ],
            capture_output=True,
            text=True,
            timeout=6,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode == 0 and proc.stdout.strip():
            data = json.loads(proc.stdout)
            if isinstance(data, dict):
                data = [data]
            for entry in data:
                name = str(entry.get("Name", "")).strip()
                app_id = str(entry.get("AppID", "")).strip()
                if name and app_id:
                    found.append((name, "uwp", app_id))
    except Exception:
        pass
    return found


def _get_installed_apps(force_refresh: bool = False) -> list[tuple[str, str, str]]:
    global _app_cache, _app_cache_ts
    now = time.monotonic()
    if not force_refresh and _app_cache and (now - _app_cache_ts < _APP_CACHE_TTL_SEC):
        return _app_cache

    apps = _scan_shortcuts() + _scan_app_paths() + _scan_uwp_apps()
    _app_cache = apps
    _app_cache_ts = now
    return apps


def open_app(app_name: str) -> dict[str, Any]:
    """Dynamically find and launch an installed Windows application by name."""
    query = app_name.strip()
    if not query:
        return {"ok": False, "error": "Empty app name."}

    q_lower = query.lower()

    # 1. Direct executable on PATH (e.g. notepad, calc, cmd, wt)
    which_hit = shutil.which(query)
    if which_hit:
        os.startfile(which_hit)
        return {"ok": True, "launched": Path(which_hit).stem, "target": which_hit}

    # 2. Score dynamically discovered apps (Start Menu, Desktop, App Paths, UWP)
    apps = _get_installed_apps()
    best_score = 0.0
    best_match: tuple[str, str, str] | None = None

    for name, kind, target in apps:
        n_lower = name.lower()
        if n_lower == q_lower:
            score = 1.0
        elif q_lower in n_lower:
            score = 0.85 + 0.1 * (len(q_lower) / max(1, len(n_lower)))
        elif n_lower in q_lower:
            score = 0.75
        else:
            score = difflib.SequenceMatcher(None, q_lower, n_lower).ratio()
            # Boost token overlap
            q_words = set(q_lower.split())
            n_words = set(n_lower.split())
            if q_words and q_words.issubset(n_words):
                score = max(score, 0.82)

        # Prefer Start Menu / direct files over UWP on tie
        if kind == "file":
            score += 0.02

        if score > best_score:
            best_score = score
            best_match = (name, kind, target)

    if best_match is None or best_score < 0.52:
        return {
            "ok": False,
            "error": f"Could not find an installed app matching '{query}'.",
        }

    name, kind, target = best_match
    try:
        if kind == "uwp":
            subprocess.Popen(
                ["explorer.exe", f"shell:AppsFolder\\{target}"],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        else:
            os.startfile(target)
        return {"ok": True, "launched": name, "target": target, "confidence": round(best_score, 2)}
    except Exception as exc:
        return {"ok": False, "error": f"Failed to launch '{name}': {exc}"}


def capture_screen_jpeg(max_width: int = 1280) -> tuple[bytes, dict[str, int]]:
    """Capture the primary monitor as a resized JPEG and update coordinate mapping."""
    img = ImageGrab.grab()
    orig_w, orig_h = img.size

    if orig_w > max_width:
        scale = max_width / orig_w
        new_size = (max_width, max(1, int(round(orig_h * scale))))
        img = img.resize(new_size, Image.Resampling.LANCZOS)

    img_w, img_h = img.size
    _last_screen_map.update(
        {
            "screen_w": orig_w,
            "screen_h": orig_h,
            "img_w": img_w,
            "img_h": img_h,
        }
    )

    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=80)
    return buf.getvalue(), dict(_last_screen_map)


def see_screen(question: str = "Describe what is currently on the screen.") -> dict[str, Any]:
    """Capture the user's primary screen so Allice can see and answer or interact with it."""
    jpeg_bytes, dims = capture_screen_jpeg()
    return {
        "ok": True,
        "question": question,
        "image_bytes": jpeg_bytes,
        "screen_width": dims["screen_w"],
        "screen_height": dims["screen_h"],
        "image_width": dims["img_w"],
        "image_height": dims["img_h"],
        "note": (
            f"Screenshot captured at {dims['img_w']}x{dims['img_h']} "
            f"(mapped to real screen {dims['screen_w']}x{dims['screen_h']}). "
            "Use coordinates in the screenshot space when calling interact_screen."
        ),
    }


def _scale_coords(x: int | None, y: int | None) -> tuple[int | None, int | None]:
    if x is None or y is None:
        return None, None
    img_w = max(1, _last_screen_map["img_w"])
    img_h = max(1, _last_screen_map["img_h"])
    scr_w = _last_screen_map["screen_w"]
    scr_h = _last_screen_map["screen_h"]

    # If coordinates appear to be within the resized screenshot space, scale to real screen.
    if 0 <= x <= img_w and 0 <= y <= img_h and (img_w != scr_w or img_h != scr_h):
        sx = int(round(x * (scr_w / img_w)))
        sy = int(round(y * (scr_h / img_h)))
        return sx, sy
    return int(x), int(y)


def interact_screen(
    action: str,
    x: int | None = None,
    y: int | None = None,
    text: str = "",
    keys: str = "",
    scroll_amount: int = 0,
) -> dict[str, Any]:
    """Interact with the screen via mouse or keyboard.

    Supported actions: click, double_click, right_click, move, type, hotkey, scroll.
    """
    act = action.strip().lower()
    sx, sy = _scale_coords(x, y)

    try:
        if act == "move":
            if sx is None or sy is None:
                return {"ok": False, "error": "x and y are required for move."}
            pyautogui.moveTo(sx, sy, duration=0.15)
            return {"ok": True, "action": "move", "x": sx, "y": sy}

        if act in ("click", "double_click", "right_click"):
            if sx is not None and sy is not None:
                pyautogui.moveTo(sx, sy, duration=0.1)
            if act == "click":
                pyautogui.click()
            elif act == "double_click":
                pyautogui.doubleClick()
            else:
                pyautogui.rightClick()
            return {"ok": True, "action": act, "x": sx, "y": sy}

        if act == "type":
            if not text:
                return {"ok": False, "error": "text is required for type."}
            if text.isascii():
                pyautogui.write(text, interval=0.01)
            else:
                pyperclip.copy(text)
                pyautogui.hotkey("ctrl", "v")
            return {"ok": True, "action": "type", "chars": len(text)}

        if act == "hotkey":
            if not keys:
                return {"ok": False, "error": "keys is required for hotkey (e.g. 'ctrl+c')."}
            parts = [k.strip().lower() for k in keys.replace("-", "+").split("+") if k.strip()]
            pyautogui.hotkey(*parts)
            return {"ok": True, "action": "hotkey", "keys": parts}

        if act == "scroll":
            if sx is not None and sy is not None:
                pyautogui.moveTo(sx, sy, duration=0.08)
            pyautogui.scroll(int(scroll_amount))
            return {"ok": True, "action": "scroll", "amount": int(scroll_amount)}

        return {"ok": False, "error": f"Unsupported action '{action}'."}
    except Exception as exc:
        return {"ok": False, "error": f"Screen interaction failed: {exc}"}

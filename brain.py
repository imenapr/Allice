"""LLM provider interface + Gemini cloud & local Ollama implementations for Allice."""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

import ollama
from dotenv import load_dotenv
from google import genai
from google.genai import types

from config import ENV_PATH, ROOT_DIR, load_config
from tools import interact_screen, open_app, see_screen

if TYPE_CHECKING:
    from mcp_client import MCPManager

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
FALLBACK_GEMINI_MODELS = ("gemini-3.5-flash-lite", "gemini-3.8-flash")
DEFAULT_OLLAMA_MODEL = "llama3.2"
MAX_HISTORY_MESSAGES = 20

_VOICE_RULES = (
    "You are responding via spoken voice output (text-to-speech). "
    "Keep every reply concise, natural, and conversational—usually 1 to 3 short sentences. "
    "Never use markdown formatting, bullet points, numbered lists, asterisks, backticks, or emojis. "
    "Answer directly with the fewest words needed. "
    "You have tools to open installed Windows apps (open_app), see the user's screen (see_screen), "
    "and click/type/use hotkeys on the screen (interact_screen). Use them whenever the user asks to "
    "open an app, look at their screen, or interact with what is on screen."
)

_QUOTA_MARKERS = (
    "429",
    "resource_exhausted",
    "quota",
    "rate limit",
    "ratelimit",
    "exceeded",
    "insufficient",
)

_TOOL_REGISTRY: dict[str, Callable[..., dict[str, Any]]] = {
    "open_app": open_app,
    "see_screen": see_screen,
    "interact_screen": interact_screen,
}

_BUILTIN_TOOL_DECLARATIONS = [
    types.FunctionDeclaration(
        name="open_app",
        description="Dynamically find and launch any installed Windows application by name.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "app_name": types.Schema(
                    type=types.Type.STRING,
                    description="Name of the application to open (e.g. 'spotify', 'chrome', 'calculator').",
                ),
            },
            required=["app_name"],
        ),
    ),
    types.FunctionDeclaration(
        name="see_screen",
        description="Capture a screenshot of the user's primary monitor to see what is on screen.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "question": types.Schema(
                    type=types.Type.STRING,
                    description="What to look for or describe on the screen.",
                ),
            },
            required=["question"],
        ),
    ),
    types.FunctionDeclaration(
        name="interact_screen",
        description="Interact with the screen via mouse or keyboard (click, double_click, right_click, move, type, hotkey, scroll). Call see_screen first if you need coordinates.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "action": types.Schema(
                    type=types.Type.STRING,
                    description="Action: click, double_click, right_click, move, type, hotkey, or scroll.",
                ),
                "x": types.Schema(type=types.Type.INTEGER, description="X coordinate in screenshot space."),
                "y": types.Schema(type=types.Type.INTEGER, description="Y coordinate in screenshot space."),
                "text": types.Schema(type=types.Type.STRING, description="Text to type (for action='type')."),
                "keys": types.Schema(type=types.Type.STRING, description="Hotkey combo like 'ctrl+c' or 'alt+tab' (for action='hotkey')."),
                "scroll_amount": types.Schema(type=types.Type.INTEGER, description="Scroll clicks (positive=up, negative=down)."),
            },
            required=["action"],
        ),
    ),
]


def _read_context_file(filename: str, max_chars: int | None = None) -> str:
    path = ROOT_DIR / filename
    if not path.exists():
        alt = ROOT_DIR / filename.lower()
        if not alt.exists():
            return ""
        path = alt
    text = path.read_text(encoding="utf-8", errors="replace").strip()
    if max_chars is not None and len(text) > max_chars:
        text = text[:max_chars]
    return text


def build_system_instruction() -> str:
    """Assemble system_instruction from Allice.md, user.md, Memory.md, and voice rules."""
    sections: list[str] = [_VOICE_RULES]
    for label, fname, limit in (
        ("IDENTITY & BEHAVIOR (Allice.md)", "Allice.md", None),
        ("USER PROFILE (user.md)", "user.md", 4000),
        ("PERSISTENT MEMORY (Memory.md)", "Memory.md", 8000),
    ):
        content = _read_context_file(fname, max_chars=limit)
        if content:
            sections.append(f"## {label}\n{content}")
    return "\n\n".join(sections)


def clean_for_speech(text: str) -> str:
    """Strip markdown symbols and extra whitespace so TTS reads cleanly."""
    cleaned = re.sub(r"[*_`#>]+", "", text)
    cleaned = re.sub(r"^\s*[-•]\s+", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def is_quota_error(exc: Exception) -> bool:
    """Return True if the exception indicates token/quota exhaustion."""
    msg = str(exc).lower()
    return any(marker in msg for marker in _QUOTA_MARKERS)


def _format_tool_output(name: str, result: dict[str, Any]) -> str:
    if not result.get("ok", True) and "error" in result:
        return str(result["error"])
    if result.get("auth_url_opened"):
        return "Opened authorization link in browser"
    if name == "open_app":
        return f"Opened {result.get('launched', '')}"
    if name == "see_screen":
        return f"Captured {result.get('image_width')}x{result.get('image_height')} screen"
    if name == "interact_screen":
        act = result.get("action", "")
        if "x" in result and result["x"] is not None:
            return f"{act} at ({result['x']}, {result['y']})"
        if "keys" in result:
            return f"hotkey {'+'.join(result['keys'])}"
        return f"{act} ok"
    if "result" in result:
        return str(result["result"])[:160]
    return json.dumps(result)


class LLMProvider(ABC):
    """Minimal interface for adding cloud or local LLM providers."""

    @property
    @abstractmethod
    def display_name(self) -> str:
        """Short uppercase label shown in the HUD top-right corner."""

    @abstractmethod
    def generate(
        self,
        prompt: str,
        history: list[dict[str, str]],
        system_instruction: str,
        run_tool: Callable[[str, dict[str, Any]], dict[str, Any]],
    ) -> str:
        """Generate a speech-ready reply for the prompt."""

    def reset(self) -> None:
        """Optional hook to reset provider-side chat state."""


class GeminiProvider(LLMProvider):
    """Google Gemini provider using google-genai with tool calling."""

    def __init__(
        self,
        api_key: str,
        model: str,
        system_instruction: str,
        tool_declarations: list[types.FunctionDeclaration],
    ) -> None:
        self.model = model
        self._client = genai.Client(api_key=api_key)
        self._config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=0.7,
            max_output_tokens=300,
            tools=[types.Tool(function_declarations=tool_declarations)],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        self._chat = self._client.chats.create(model=self.model, config=self._config)

    @property
    def display_name(self) -> str:
        return self.model.replace("-", " ").upper()

    def reset(self) -> None:
        self._chat = self._client.chats.create(model=self.model, config=self._config)

    def generate(
        self,
        prompt: str,
        history: list[dict[str, str]],
        system_instruction: str,
        run_tool: Callable[[str, dict[str, Any]], dict[str, Any]],
    ) -> str:
        try:
            response = self._chat.send_message(prompt)
        except Exception as exc:
            msg = str(exc)
            if ("NOT_FOUND" in msg or "404" in msg or "503" in msg or "UNAVAILABLE" in msg) and self.model != FALLBACK_GEMINI_MODELS[1]:
                self.model = FALLBACK_GEMINI_MODELS[1]
                self._chat = self._client.chats.create(model=self.model, config=self._config)
                response = self._chat.send_message(prompt)
            else:
                raise

        for _ in range(5):
            calls = getattr(response, "function_calls", None) or []
            if not calls:
                break

            next_parts: list[types.Part] = []
            for fc in calls:
                name = fc.name or ""
                args = dict(fc.args or {})
                result = run_tool(name, args)

                image_bytes = result.pop("image_bytes", None)
                next_parts.append(types.Part.from_function_response(name=name, response=result))
                if image_bytes:
                    next_parts.append(types.Part.from_bytes(data=image_bytes, mime_type="image/jpeg"))

            response = self._chat.send_message(next_parts)

        return clean_for_speech(response.text or "")


class OllamaProvider(LLMProvider):
    """Local Ollama provider."""

    def __init__(self, model: str, host: str = "http://127.0.0.1:11434") -> None:
        self.model = model
        self.host = host
        self._client = ollama.Client(host=host)

    @property
    def display_name(self) -> str:
        return f"LOCAL ({self.model.upper()})"

    def warmup(self) -> None:
        self._client.generate(model=self.model, prompt="", keep_alive="10m")

    def stop(self) -> None:
        try:
            subprocess.run(
                ["ollama", "stop", self.model],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception:
            pass

    def generate(
        self,
        prompt: str,
        history: list[dict[str, str]],
        system_instruction: str,
        run_tool: Callable[[str, dict[str, Any]], dict[str, Any]],
    ) -> str:
        messages = [{"role": "system", "content": system_instruction}]
        messages.extend(history)
        messages.append({"role": "user", "content": prompt})

        try:
            resp = self._client.chat(model=self.model, messages=messages)
            content = resp.get("message", {}).get("content", "") if isinstance(resp, dict) else resp.message.content
            return clean_for_speech(content or "")
        except Exception as exc:
            raise RuntimeError(f"Ollama local model '{self.model}' failed: {exc}")


class BrainRouter:
    """Routes between configured LLM providers (Gemini cloud + Ollama local fallback)."""

    def __init__(
        self,
        cfg: dict[str, Any] | None = None,
        mcp_manager: MCPManager | None = None,
    ) -> None:
        self.mcp_manager = mcp_manager
        self._lock = threading.Lock()
        self._history: list[dict[str, str]] = []
        self.system_instruction = build_system_instruction()
        self.gemini: GeminiProvider | None = None
        self.ollama: OllamaProvider = OllamaProvider(DEFAULT_OLLAMA_MODEL)
        self._use_local = False
        self.gemini_locked = False
        self.reload_from_config(cfg or load_config())

    def _collect_tool_declarations(self) -> list[types.FunctionDeclaration]:
        decls = list(_BUILTIN_TOOL_DECLARATIONS)
        if self.mcp_manager is not None and self.mcp_manager.function_declarations:
            decls.extend(self.mcp_manager.function_declarations)
        return decls

    def reload_from_config(self, cfg: dict[str, Any]) -> None:
        """Apply updated config.json and .env settings live."""
        load_dotenv(ENV_PATH, override=True)
        llm_cfg = cfg.get("llm", {})
        api_key = os.environ.get("GEMINI_API_KEY", "").strip().strip('"').strip("'")
        gemini_model = str(llm_cfg.get("gemini_model") or DEFAULT_GEMINI_MODEL).strip()
        ollama_model = str(llm_cfg.get("ollama_model") or DEFAULT_OLLAMA_MODEL).strip()
        ollama_url = str(llm_cfg.get("ollama_url") or "http://127.0.0.1:11434").strip()
        preferred = str(llm_cfg.get("provider") or "gemini").lower()

        with self._lock:
            self.ollama = OllamaProvider(model=ollama_model, host=ollama_url)
            if api_key:
                self.gemini = GeminiProvider(
                    api_key=api_key,
                    model=gemini_model,
                    system_instruction=self.system_instruction,
                    tool_declarations=self._collect_tool_declarations(),
                )
                self.gemini_locked = False
                self._use_local = preferred == "ollama"
            else:
                self.gemini = None
                self.gemini_locked = True
                self._use_local = True

    def attach_mcp(self, mcp_manager: MCPManager) -> None:
        """Attach an already-connected MCPManager and refresh Gemini tools."""
        with self._lock:
            self.mcp_manager = mcp_manager
            if self.gemini is not None:
                api_key = os.environ.get("GEMINI_API_KEY", "").strip().strip('"').strip("'")
                if api_key:
                    self.gemini = GeminiProvider(
                        api_key=api_key,
                        model=self.gemini.model,
                        system_instruction=self.system_instruction,
                        tool_declarations=self._collect_tool_declarations(),
                    )

    @property
    def local_model(self) -> str:
        return self.ollama.model

    @property
    def display_name(self) -> str:
        if self._use_local or self.gemini is None:
            return self.ollama.display_name
        return self.gemini.display_name

    @property
    def use_local(self) -> bool:
        return self._use_local

    def set_use_local(self, value: bool) -> bool:
        if self.gemini_locked and not value:
            return False
        self._use_local = bool(value)
        return True

    def warmup_local(self) -> None:
        self.ollama.warmup()

    def stop_local(self) -> None:
        self.ollama.stop()

    def _append_history(self, user_prompt: str, reply: str) -> None:
        self._history.append({"role": "user", "content": user_prompt})
        self._history.append({"role": "assistant", "content": reply})
        if len(self._history) > MAX_HISTORY_MESSAGES:
            self._history = self._history[-MAX_HISTORY_MESSAGES:]

    def _run_tool(
        self,
        name: str,
        args: dict[str, Any],
        on_tool: Callable[[str, dict[str, Any]], None] | None,
    ) -> dict[str, Any]:
        fn = _TOOL_REGISTRY.get(name)
        is_mcp = fn is None and self.mcp_manager is not None and self.mcp_manager.has_tool(name)
        if fn is None and not is_mcp:
            return {"ok": False, "error": f"Unknown tool: {name}"}

        if on_tool is not None:
            on_tool(name, {"name": name, "status": "running", "output": json.dumps(args)})

        t0 = time.monotonic()
        try:
            result = self.mcp_manager.call_tool(name, args) if is_mcp else fn(**args)  # type: ignore[misc]
        except Exception as exc:
            result = {"ok": False, "error": str(exc)}
        elapsed_ms = int((time.monotonic() - t0) * 1000)

        if on_tool is not None:
            status = "complete" if result.get("ok", True) else "error"
            on_tool(
                name,
                {
                    "name": name,
                    "status": status,
                    "output": _format_tool_output(name, result),
                    "elapsed_ms": elapsed_ms,
                },
            )
        return result

    def ask(
        self,
        text: str,
        lang: str = "en",
        on_tool: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> str:
        prompt = text.strip()
        if not prompt:
            return ""
        if lang == "ka":
            prompt = f"[Respond in Georgian] {prompt}"

        def _exec_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
            return self._run_tool(name, args, on_tool)

        if not self._use_local and self.gemini is not None and not self.gemini_locked:
            try:
                reply = self.gemini.generate(prompt, self._history, self.system_instruction, _exec_tool)
                if reply:
                    self._append_history(prompt, reply)
                    return reply
            except Exception as exc:
                msg = str(exc)
                if is_quota_error(exc):
                    print(f"[Brain] Gemini quota exhausted ({exc}) — locking session to '{self.ollama.model}'.")
                    self.gemini_locked = True
                    self._use_local = True
                elif "503" in msg or "UNAVAILABLE" in msg:
                    print(f"[Brain] Gemini busy (503) — trying '{self.ollama.model}' for this turn.")
                    try:
                        reply = self.ollama.generate(prompt, self._history, self.system_instruction, _exec_tool)
                        if reply:
                            self._append_history(prompt, reply)
                        return reply
                    except Exception:
                        return "Gemini is temporarily busy right now. Please try again in a moment."
                else:
                    raise

        self._use_local = True
        reply = self.ollama.generate(prompt, self._history, self.system_instruction, _exec_tool)
        if reply:
            self._append_history(prompt, reply)
        return reply

    def reset(self) -> None:
        self._history.clear()
        if self.gemini is not None:
            self.gemini.reset()


GeminiBrain = BrainRouter

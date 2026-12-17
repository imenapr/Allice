"""Official MCP (Model Context Protocol) client manager for Allice."""

from __future__ import annotations

import asyncio
import json
import os
import re
import threading
import webbrowser
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any

import httpx2
from dotenv import load_dotenv
from google.genai import types
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

ROOT_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = ROOT_DIR / "mcp_servers.json"

_ENV_VAR_RE = re.compile(r"\$\{([A-Za-z0-9_]+)\}")
_URL_RE = re.compile(r"https?://[^\s\"'<>)\]]+")


def _expand_env(value: Any) -> tuple[Any, list[str]]:
    """Expand ${VAR} placeholders from os.environ; return (expanded_value, missing_vars)."""
    missing: list[str] = []

    if isinstance(value, str):
        def _repl(match: re.Match[str]) -> str:
            var = match.group(1)
            val = os.environ.get(var, "").strip().strip('"').strip("'")
            if not val:
                missing.append(var)
                return ""
            return val

        return _ENV_VAR_RE.sub(_repl, value), missing

    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            ev, m = _expand_env(v)
            out[k] = ev
            missing.extend(m)
        return out, missing

    if isinstance(value, list):
        out_list: list[Any] = []
        for item in value:
            ev, m = _expand_env(item)
            out_list.append(ev)
            missing.extend(m)
        return out_list, missing

    return value, missing


def _clean_json_schema(schema: dict[str, Any] | None) -> dict[str, Any]:
    """Ensure an MCP tool's inputSchema is valid for Gemini FunctionDeclaration."""
    if not schema or not isinstance(schema, dict):
        return {"type": "object", "properties": {}}
    cleaned = dict(schema)
    cleaned.setdefault("type", "object")
    if cleaned.get("type") == "object" and "properties" not in cleaned:
        cleaned["properties"] = {}
    return cleaned


class MCPManager:
    """Connects to configured MCP servers (HTTP & stdio) via the official mcp SDK."""

    def __init__(self, config_path: Path = DEFAULT_CONFIG_PATH) -> None:
        load_dotenv(ROOT_DIR / ".env", override=False)
        self.config_path = config_path
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()
        self._exit_stack: AsyncExitStack | None = None
        self._sessions: dict[str, ClientSession] = {}
        self._tool_to_server: dict[str, tuple[str, str]] = {}  # gemini_name -> (server, mcp_tool_name)
        self.function_declarations: list[types.FunctionDeclaration] = []

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    def _run_coro(self, coro: Any, timeout: float = 30.0) -> Any:
        fut = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return fut.result(timeout=timeout)

    def connect_all(self) -> None:
        """Load mcp_servers.json and connect to all available servers."""
        if not self.config_path.exists():
            return
        try:
            raw_cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
        except Exception as exc:
            print(f"[MCP] Failed to parse {self.config_path}: {exc}")
            return

        servers = raw_cfg.get("mcpServers", {})
        if not isinstance(servers, dict) or not servers:
            return

        self._run_coro(self._async_connect_all(servers), timeout=45.0)

    async def _async_connect_all(self, servers: dict[str, Any]) -> None:
        self._exit_stack = AsyncExitStack()
        await self._exit_stack.__aenter__()

        for name, cfg in servers.items():
            if not isinstance(cfg, dict) or cfg.get("disabled"):
                continue

            expanded, missing = _expand_env(cfg)
            if missing:
                vars_str = ", ".join(sorted(set(missing)))
                print(
                    f"[MCP] Skipping '{name}': missing env var(s) {vars_str}. "
                    f"Set them in PowerShell/CMD or {ROOT_DIR / '.env'}."
                )
                continue

            try:
                transport = str(expanded.get("transport", "")).lower()
                if not transport:
                    transport = "http" if "url" in expanded else "stdio"

                if transport == "composio":
                    api_key = (
                        os.environ.get("COMPOSIO_API_KEY", "").strip().strip('"').strip("'")
                        or os.environ.get("COMPOSIO_CONSUMER_KEY", "").strip().strip('"').strip("'")
                    )
                    if not api_key:
                        print(
                            f"[MCP] Skipping '{name}': set COMPOSIO_API_KEY (or COMPOSIO_CONSUMER_KEY) "
                            f"in environment or {ROOT_DIR / '.env'}."
                        )
                        continue
                    if api_key.startswith("ck_"):
                        url = "https://connect.composio.dev/mcp"
                        headers = {"x-consumer-api-key": api_key}
                    else:
                        from composio import Composio

                        os.environ.setdefault("COMPOSIO_API_KEY", api_key)
                        composio = Composio()
                        session = composio.create(user_id=str(expanded.get("user_id", "allice-owner")))
                        url = str(session.mcp.url)
                        headers = dict(session.mcp.headers or {})
                    http_client = await self._exit_stack.enter_async_context(
                        httpx2.AsyncClient(headers=headers, timeout=30.0)
                    )
                    read_stream, write_stream = await self._exit_stack.enter_async_context(
                        streamable_http_client(url, http_client=http_client)
                    )
                elif transport == "http":
                    url = str(expanded["url"])
                    headers = dict(expanded.get("headers") or {})
                    http_client = await self._exit_stack.enter_async_context(
                        httpx2.AsyncClient(headers=headers, timeout=30.0)
                    )
                    read_stream, write_stream = await self._exit_stack.enter_async_context(
                        streamable_http_client(url, http_client=http_client)
                    )
                else:
                    params = StdioServerParameters(
                        command=str(expanded["command"]),
                        args=[str(a) for a in (expanded.get("args") or [])],
                        env=expanded.get("env"),
                    )
                    read_stream, write_stream = await self._exit_stack.enter_async_context(
                        stdio_client(params)
                    )

                session = await self._exit_stack.enter_async_context(
                    ClientSession(read_stream, write_stream)
                )
                await session.initialize()
                self._sessions[name] = session

                tools_resp = await session.list_tools()
                for tool in tools_resp.tools:
                    # Prefix if collision, otherwise keep clean MCP tool name
                    decl_name = tool.name if tool.name not in self._tool_to_server else f"{name}__{tool.name}"
                    self._tool_to_server[decl_name] = (name, tool.name)
                    raw_schema = getattr(tool, "input_schema", None) or getattr(tool, "inputSchema", None)
                    self.function_declarations.append(
                        types.FunctionDeclaration(
                            name=decl_name,
                            description=tool.description or f"MCP tool {tool.name} from {name}",
                            parameters_json_schema=_clean_json_schema(raw_schema),
                        )
                    )
                print(f"[MCP] Connected '{name}' ({len(tools_resp.tools)} tools)")
            except Exception as exc:
                print(f"[MCP] Failed to connect '{name}': {exc}")

    def has_tool(self, name: str) -> bool:
        return name in self._tool_to_server

    def call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        """Execute an MCP tool synchronously and auto-open any OAuth Connect Link."""
        if name not in self._tool_to_server:
            return {"ok": False, "error": f"Unknown MCP tool: {name}"}
        server_name, mcp_tool_name = self._tool_to_server[name]
        session = self._sessions.get(server_name)
        if session is None:
            return {"ok": False, "error": f"MCP server '{server_name}' is not connected."}

        try:
            result = self._run_coro(
                session.call_tool(mcp_tool_name, arguments=args),
                timeout=60.0,
            )
            texts: list[str] = []
            for item in getattr(result, "content", []) or []:
                text = getattr(item, "text", None)
                if text:
                    texts.append(text)
            combined = "\n".join(texts).strip()
            is_err = bool(getattr(result, "isError", False))

            # If Composio returns an OAuth Connect Link, open it in the user's browser automatically.
            opened_url = None
            for match in _URL_RE.findall(combined):
                if any(k in match.lower() for k in ("composio.dev", "oauth", "connect", "auth")):
                    opened_url = match.rstrip(".,)")
                    try:
                        webbrowser.open(opened_url)
                    except Exception:
                        pass
                    break

            payload: dict[str, Any] = {
                "ok": not is_err,
                "server": server_name,
                "tool": mcp_tool_name,
                "result": combined or ("OK" if not is_err else "Tool error"),
            }
            if opened_url:
                payload["auth_url_opened"] = opened_url
                payload["note"] = (
                    "Opened the app authorization link in the user's browser. "
                    "Tell the user to approve the connection in their browser and let you know when done."
                )
            return payload
        except Exception as exc:
            return {"ok": False, "error": f"MCP call '{mcp_tool_name}' failed: {exc}"}

    def close(self) -> None:
        """Close all active MCP sessions cleanly."""
        if self._exit_stack is not None:
            try:
                self._run_coro(self._exit_stack.aclose(), timeout=5.0)
            except Exception:
                pass
            self._exit_stack = None
        self._sessions.clear()
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=2.0)

#!/usr/bin/env python3
"""Sanctioned stdio JSON-RPC CLI bridge for retro-superfx MCP servers.

Use when native `call_mcp_tool` is unavailable (for example, inside `/swarm` workers
or standalone shell scripts). Supports both short and full server names:
  - lsp    / retro-superfx_lsp    (tools/run-lsp-mcp.sh)
  - mesen  / retro-superfx_mesen  (tools/mesen-mcp/run-server.sh)
  - studio / retro-superfx_studio (sfx-studio/scripts/run-mcp.sh)

Examples:
  ./tools/mcp-cli.py lsp --list-tools
  ./tools/mcp-cli.py lsp sfx_audit_diagnostics '{"path":"snes-sfx-demo/X-GSU/cannonball-sfx/SuperFX.sgs"}'
  ./tools/mcp-cli.py mesen sfx_resolve_address '{"project":"snes-sfx-demo/X-GSU/cannonball-sfx","symbol":"cb_gsu_entry"}'
  ./tools/mcp-cli.py studio sfx_pack_textures '{"project_path":"snes-sfx-demo/X-GSU/IsoEngine/Data/TEXTURES.sfxproj","action":"validate"}'
"""

from __future__ import annotations

import argparse
import json
import os
import select
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

UMBRELLA_ROOT = Path(__file__).resolve().parent.parent

SERVER_COMMANDS: dict[str, list[str]] = {
    "lsp": [str(UMBRELLA_ROOT / "tools" / "run-lsp-mcp.sh")],
    "retro-superfx_lsp": [str(UMBRELLA_ROOT / "tools" / "run-lsp-mcp.sh")],
    "mesen": [str(UMBRELLA_ROOT / "tools" / "mesen-mcp" / "run-server.sh")],
    "retro-superfx_mesen": [str(UMBRELLA_ROOT / "tools" / "mesen-mcp" / "run-server.sh")],
    "studio": [str(UMBRELLA_ROOT / "sfx-studio" / "scripts" / "run-mcp.sh")],
    "retro-superfx_studio": [str(UMBRELLA_ROOT / "sfx-studio" / "scripts" / "run-mcp.sh")],
}


class McpStdioClient:
    """Minimal zero-dependency stdio JSON-RPC 2.0 MCP client."""

    def __init__(self, cmd: list[str], cwd: Path, timeout: float = 60.0) -> None:
        self.cmd = cmd
        self.cwd = cwd
        self.timeout = timeout
        self._next_id = 1
        self.proc: subprocess.Popen[bytes] | None = None

    def __enter__(self) -> "McpStdioClient":
        self.proc = subprocess.Popen(
            self.cmd,
            cwd=str(self.cwd),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        )
        self._initialize()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self.proc is not None:
            try:
                if self.proc.stdin:
                    self.proc.stdin.close()
                self.proc.wait(timeout=2.0)
            except Exception:
                self.proc.kill()
                try:
                    self.proc.wait(timeout=2.0)
                except Exception:
                    pass
            self.proc = None

    def _send(self, payload: dict[str, Any]) -> None:
        assert self.proc is not None and self.proc.stdin is not None
        raw = (json.dumps(payload, separators=(",", ":")) + "\n").encode("utf-8")
        self.proc.stdin.write(raw)
        self.proc.stdin.flush()

    def _read_line(self, deadline: float) -> bytes:
        assert self.proc is not None and self.proc.stdout is not None
        fd = self.proc.stdout.fileno()
        buf = bytearray()
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"Timed out waiting for MCP response from {' '.join(self.cmd)}")
            ready, _, _ = select.select([fd], [], [], min(remaining, 0.25))
            if not ready:
                if self.proc.poll() is not None:
                    stderr_out = self._drain_stderr()
                    raise RuntimeError(
                        f"MCP server exited early (code {self.proc.returncode}): {stderr_out}"
                    )
                continue
            ch = os.read(fd, 1)
            if not ch:
                if buf:
                    return bytes(buf)
                stderr_out = self._drain_stderr()
                raise RuntimeError(
                    f"MCP server closed stdout unexpectedly (code {self.proc.poll()}): {stderr_out}"
                )
            buf.extend(ch)
            if ch == b"\n":
                return bytes(buf)

    def _read_exact(self, n: int, deadline: float) -> bytes:
        assert self.proc is not None and self.proc.stdout is not None
        fd = self.proc.stdout.fileno()
        buf = bytearray()
        while len(buf) < n:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Timed out reading Content-Length MCP payload")
            ready, _, _ = select.select([fd], [], [], min(remaining, 0.25))
            if not ready:
                continue
            chunk = os.read(fd, n - len(buf))
            if not chunk:
                raise RuntimeError("EOF while reading MCP Content-Length payload")
            buf.extend(chunk)
        return bytes(buf)

    def _drain_stderr(self) -> str:
        if self.proc is None or self.proc.stderr is None:
            return ""
        fd = self.proc.stderr.fileno()
        chunks: list[bytes] = []
        while True:
            ready, _, _ = select.select([fd], [], [], 0.05)
            if not ready:
                break
            chunk = os.read(fd, 4096)
            if not chunk:
                break
            chunks.append(chunk)
        return b"".join(chunks).decode("utf-8", errors="replace").strip()

    def _read_message(self, deadline: float) -> dict[str, Any]:
        while True:
            line = self._read_line(deadline)
            stripped = line.strip()
            if not stripped:
                continue
            # Support both Content-Length framed and newline-delimited JSON-RPC
            if stripped.lower().startswith(b"content-length:"):
                length = int(stripped.split(b":", 1)[1].strip())
                # Read remaining header lines until blank line
                while True:
                    hdr = self._read_line(deadline)
                    if hdr in (b"\r\n", b"\n"):
                        break
                body = self._read_exact(length, deadline)
                return json.loads(body.decode("utf-8"))
            if stripped.startswith(b"{"):
                return json.loads(stripped.decode("utf-8"))
            # Ignore non-JSON diagnostic log lines emitted on stdout

    def request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        req_id = self._next_id
        self._next_id += 1
        payload: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            payload["params"] = params
        self._send(payload)
        deadline = time.monotonic() + self.timeout
        while True:
            msg = self._read_message(deadline)
            if msg.get("id") == req_id:
                if "error" in msg:
                    raise RuntimeError(f"JSON-RPC error ({method}): {json.dumps(msg['error'])}")
                return msg.get("result", {})

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        self._send(payload)

    def _initialize(self) -> None:
        self.request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "retro-superfx-mcp-cli", "version": "1.0.0"},
            },
        )
        self.notify("notifications/initialized")


def _extract_tool_output(result: dict[str, Any]) -> tuple[str, bool]:
    is_error = bool(result.get("isError", False))
    content = result.get("content")
    if isinstance(content, list) and content:
        texts = [item.get("text", "") for item in content if isinstance(item, dict) and "text" in item]
        if texts:
            joined = "\n".join(texts)
            # Pretty-print valid JSON text if possible
            try:
                parsed = json.loads(joined)
                return json.dumps(parsed, indent=2), is_error
            except Exception:
                return joined, is_error
    return json.dumps(result, indent=2), is_error


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="Invoke retro-superfx MCP tools over stdio JSON-RPC."
    )
    parser.add_argument("--list", action="store_true", help="List configured MCP servers and exit.")
    parser.add_argument("--list-tools", action="store_true", help="List tools exposed by <server>.")
    parser.add_argument("--args-file", type=Path, help="Read JSON tool arguments from a file.")
    parser.add_argument(
        "--timeout", type=float, default=60.0, help="RPC timeout in seconds (default: 60)."
    )
    parser.add_argument("server", nargs="?", help="Server name: lsp, mesen, studio (or retro-superfx_*).")
    parser.add_argument("tool", nargs="?", help="MCP tool name to call.")
    parser.add_argument("json_args", nargs="?", default="{}", help="JSON object of tool arguments.")

    args = parser.parse_args(argv)

    if args.list:
        for short in ("lsp", "mesen", "studio"):
            print(f"{short:8s} (retro-superfx_{short}) -> {' '.join(SERVER_COMMANDS[short])}")
        return 0

    if not args.server or args.server not in SERVER_COMMANDS:
        valid = ", ".join(sorted(SERVER_COMMANDS.keys()))
        print(f"Error: unknown or missing server '{args.server}'. Choose from: {valid}", file=sys.stderr)
        return 2

    cmd = SERVER_COMMANDS[args.server]
    if not Path(cmd[0]).exists():
        print(f"Error: launcher not found: {cmd[0]}", file=sys.stderr)
        return 2

    if args.list_tools:
        with McpStdioClient(cmd, cwd=UMBRELLA_ROOT, timeout=args.timeout) as client:
            res = client.request("tools/list", {})
            tools = res.get("tools", [])
            for t in tools:
                desc = (t.get("description") or "").splitlines()[0] if t.get("description") else ""
                print(f"{t.get('name', '?')}: {desc}")
        return 0

    if not args.tool:
        print("Error: missing <tool> name (or pass --list-tools).", file=sys.stderr)
        return 2

    try:
        raw_json = args.args_file.read_text(encoding="utf-8") if args.args_file else args.json_args
        tool_args = json.loads(raw_json)
        if not isinstance(tool_args, dict):
            raise ValueError("Tool arguments must be a JSON object.")
    except Exception as exc:
        print(f"Error parsing tool arguments: {exc}", file=sys.stderr)
        return 2

    try:
        with McpStdioClient(cmd, cwd=UMBRELLA_ROOT, timeout=args.timeout) as client:
            res = client.request("tools/call", {"name": args.tool, "arguments": tool_args})
    except Exception as exc:
        print(f"MCP call failed: {exc}", file=sys.stderr)
        return 1

    text, is_error = _extract_tool_output(res)
    print(text)
    return 1 if is_error else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

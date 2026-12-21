"""Headless ad-hoc Lua probe runner for Mesen with automatic symbol injection and frame capture."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from mesen_mcp.artifacts import BuildArtifactIndex, ResolvedSymbol, find_artifact_by_stem
from mesen_mcp.mesen import find_mesen
from mesen_mcp.session import (
    MesenRunner,
    SubprocessMesenRunner,
    _coerce_stream_text,
    _escape_lua_string,
    _safe_unlink,
)
from mesen_mcp.utils import get_repo_root, resolve_test_dir


def _fail_result(
    message: str,
    *,
    rom_path: str = "",
    exit_code: int = -1,
    stdout: str = "",
    stderr: Optional[str] = None,
    injected_symbols: int = 0,
    captured_pngs: Optional[List[str]] = None,
) -> Dict[str, Any]:
    return {
        "status": "FAIL",
        "exit_code": exit_code,
        "stdout": stdout,
        "stderr": message if stderr is None else stderr,
        "error": message,
        "rom_path": rom_path,
        "injected_symbols": injected_symbols,
        "captured_pngs": list(captured_pngs or []),
    }


def _resolve_rom_and_artifact_dir(
    project: Optional[str],
    rom_path: Optional[str],
) -> Tuple[Path, Optional[Path]]:
    """Resolve the target .sfc ROM file and optional project directory for symbol lookup."""
    if not project and not rom_path:
        raise ValueError("Provide either 'project' or 'rom_path'.")

    project_dir: Optional[Path] = None
    if project:
        project_dir = resolve_test_dir(project)

    if rom_path:
        raw_rom = Path(rom_path).expanduser()
        if raw_rom.is_file():
            resolved_rom = raw_rom.resolve()
        else:
            repo_rel = (get_repo_root() / rom_path).expanduser()
            if repo_rel.is_file():
                resolved_rom = repo_rel.resolve()
            else:
                raise FileNotFoundError(f"ROM file not found: '{rom_path}'")
        artifact_dir = project_dir if project_dir is not None else resolved_rom.parent
        return resolved_rom, artifact_dir

    assert project_dir is not None
    found_rom, searched = find_artifact_by_stem(project_dir, ".sfc")
    if found_rom is None:
        searched_names = ", ".join(p.name for p in searched) if searched else "*.sfc"
        raise FileNotFoundError(
            f"No .sfc ROM file found in '{project_dir}' (searched: {searched_names})."
        )
    return found_rom.resolve(), project_dir


def _resolve_lua_source(
    lua_script: Optional[str],
    lua_script_path: Optional[str],
) -> str:
    """Resolve the user's Lua probe source from inline text or a file path."""
    if lua_script is not None and lua_script_path is not None:
        raise ValueError("Provide only one of 'lua_script' or 'lua_script_path', not both.")
    if lua_script is None and lua_script_path is None:
        raise ValueError("Provide either 'lua_script' or 'lua_script_path'.")

    if lua_script_path is not None:
        raw_path = Path(lua_script_path).expanduser()
        if raw_path.is_file():
            resolved = raw_path.resolve()
        else:
            repo_rel = (get_repo_root() / lua_script_path).expanduser()
            if repo_rel.is_file():
                resolved = repo_rel.resolve()
            else:
                raise FileNotFoundError(f"Lua script file not found: '{lua_script_path}'")
        text = resolved.read_text(encoding="utf-8", errors="replace")
    else:
        assert lua_script is not None
        text = lua_script

    if not text.strip():
        raise ValueError("Lua probe script must not be empty.")
    return text


def _collect_symbols_for_injection(
    artifact_dir: Optional[Path],
    symbols: Union[str, Sequence[str]],
) -> List[Tuple[str, int]]:
    """Resolve requested symbol names (or 'all') into sorted (name, 24-bit addr) pairs."""
    if artifact_dir is None:
        raise FileNotFoundError("Cannot resolve symbols without a project directory.")

    if isinstance(symbols, str):
        stripped = symbols.strip()
        if not stripped:
            return []
        mode_all = stripped.lower() == "all"
        requested: List[str] = [] if mode_all else [stripped]
    else:
        mode_all = False
        requested = [str(s) for s in symbols if str(s).strip()]
        if not requested:
            return []

    index = BuildArtifactIndex.from_dir(artifact_dir)
    if not index.has_artifacts:
        raise FileNotFoundError(
            f"No build artifacts (.dbg or .cpu.sym) found in '{artifact_dir}' for symbol injection."
        )

    if mode_all:
        chosen: Dict[str, ResolvedSymbol] = {}
        for sym in index.symbols:
            existing = chosen.get(sym.name)
            if existing is None or (existing.type != "lab" and sym.type == "lab"):
                chosen[sym.name] = sym
        return [(name, chosen[name].val & 0xFFFFFF) for name in sorted(chosen.keys())]

    resolved_pairs: List[Tuple[str, int]] = []
    seen: set[str] = set()
    for sym_name in requested:
        if sym_name in seen:
            continue
        matched = index.resolve_symbol(sym_name, allow_output_aliases=True)
        if matched is not None:
            seen.add(sym_name)
            resolved_pairs.append((sym_name, matched.val & 0xFFFFFF))
    return resolved_pairs


def _build_symbol_prelude(pairs: List[Tuple[str, int]], source_label: str) -> str:
    """Emit Lua SYM (16-bit masked) and SYM24 (24-bit) lookup tables."""
    lines16 = ["SYM = {"]
    lines24 = ["SYM24 = {"]
    for name, addr24 in pairs:
        escaped = _escape_lua_string(name)
        addr16 = addr24 & 0xFFFF
        lines16.append(f'    ["{escaped}"] = 0x{addr16:04X},')
        lines24.append(f'    ["{escaped}"] = 0x{addr24:06X},')
    lines16.append("}")
    lines24.append("}")
    escaped_label = source_label.replace("\n", " ").strip()
    return (
        f"-- Auto-injected symbols from {escaped_label} ({len(pairs)} entries)\n"
        + "\n".join(lines16)
        + "\n"
        + "\n".join(lines24)
        + "\n\n"
    )


def _normalize_capture_frames(capture_frames: Optional[Sequence[int]]) -> List[int]:
    if not capture_frames:
        return []
    frames: set[int] = set()
    for item in capture_frames:
        if isinstance(item, bool) or not isinstance(item, int):
            raise ValueError(f"capture_frames entries must be non-negative integers, got {item!r}.")
        if item < 0:
            raise ValueError(f"capture_frames entries must be non-negative integers, got {item}.")
        frames.add(item)
    return sorted(frames)


def _build_frame_capture_prelude(frames: List[int], output_dir: Path) -> Tuple[str, List[Path]]:
    """Emit a non-invasive Lua frame-capture hook saving requested frames to output_dir."""
    target_paths: List[Path] = []
    entries: List[str] = []
    for frame_num in frames:
        png_path = output_dir / f"frame_{frame_num:05d}.png"
        target_paths.append(png_path)
        escaped = _escape_lua_string(str(png_path))
        entries.append(f'    [{frame_num}] = "{escaped}",')

    targets_lua = "\n".join(entries)
    zero_hook = ""
    if 0 in frames:
        zero_hook = """
local _probe_captured_zero = false
emu.addEventCallback(function()
    if not _probe_captured_zero and _probe_frame_count == 0 then
        _probe_captured_zero = true
        _probe_save_frame(_probe_capture_targets[0])
    end
end, emu.eventType.startFrame)
"""

    lua = f"""-- Auto-injected frame capture hook
local _probe_frame_count = 0
local _probe_capture_targets = {{
{targets_lua}
}}
local function _probe_save_frame(path)
    local png = emu.takeScreenshot()
    local f = io.open(path, "wb")
    if f then
        f:write(png)
        f:close()
    end
end
{zero_hook}emu.addEventCallback(function()
    _probe_frame_count = _probe_frame_count + 1
    local target = _probe_capture_targets[_probe_frame_count]
    if target then
        _probe_save_frame(target)
    end
end, emu.eventType.endFrame)

"""
    return lua, target_paths


def run_lua_probe(
    project: Optional[str] = None,
    rom_path: Optional[str] = None,
    lua_script: Optional[str] = None,
    lua_script_path: Optional[str] = None,
    symbols: Optional[Union[str, List[str]]] = None,
    capture_frames: Optional[List[int]] = None,
    timeout_seconds: int = 20,
    mesen_path: Optional[str] = None,
    runner: Optional[MesenRunner] = None,
) -> Dict[str, Any]:
    """Run an ad-hoc Lua probe script against a ROM in headless Mesen."""
    try:
        timeout_int = int(timeout_seconds)
        if timeout_int < 1:
            raise ValueError(f"timeout_seconds must be >= 1, got {timeout_seconds}.")
    except (TypeError, ValueError) as exc:
        return _fail_result(str(exc))

    try:
        resolved_rom, artifact_dir = _resolve_rom_and_artifact_dir(project, rom_path)
    except (ValueError, FileNotFoundError) as exc:
        return _fail_result(str(exc), rom_path=rom_path or "")

    try:
        user_lua = _resolve_lua_source(lua_script, lua_script_path)
    except (ValueError, FileNotFoundError) as exc:
        return _fail_result(str(exc), rom_path=str(resolved_rom))

    try:
        frames = _normalize_capture_frames(capture_frames)
    except ValueError as exc:
        return _fail_result(str(exc), rom_path=str(resolved_rom))

    symbol_prelude = ""
    injected_symbols = 0
    if symbols is not None:
        try:
            pairs = _collect_symbols_for_injection(artifact_dir, symbols)
        except FileNotFoundError as exc:
            return _fail_result(str(exc), rom_path=str(resolved_rom))
        injected_symbols = len(pairs)
        source_label = artifact_dir.name if artifact_dir is not None else "artifacts"
        symbol_prelude = _build_symbol_prelude(pairs, source_label)

    frames_dir: Optional[Path] = None
    expected_pngs: List[Path] = []
    capture_prelude = ""
    if frames:
        frames_dir = Path(tempfile.mkdtemp(prefix="mesen_probe_frames_")).resolve()
        capture_prelude, expected_pngs = _build_frame_capture_prelude(frames, frames_dir)

    combined_lua = symbol_prelude + capture_prelude + user_lua

    active_runner: MesenRunner = runner or SubprocessMesenRunner()
    if isinstance(active_runner, SubprocessMesenRunner):
        try:
            mesen_bin = find_mesen(override_path=mesen_path)
        except FileNotFoundError as exc:
            if frames_dir is not None:
                shutil.rmtree(frames_dir, ignore_errors=True)
            return _fail_result(
                str(exc),
                rom_path=str(resolved_rom),
                injected_symbols=injected_symbols,
            )
    else:
        mesen_bin = Path(mesen_path or "mesen")

    fd_lua, raw_lua = tempfile.mkstemp(prefix="sfx_probe_", suffix=".lua")
    os.close(fd_lua)
    lua_temp_path = Path(raw_lua).resolve()

    exit_code = -1
    stdout_str = ""
    stderr_str = ""
    status = "FAIL"

    try:
        lua_temp_path.write_text(combined_lua, encoding="utf-8")
        started_at = time.monotonic()
        try:
            proc = active_runner.run(
                str(mesen_bin),
                [
                    "--testrunner",
                    f"--timeout={timeout_int}",
                    str(lua_temp_path),
                    str(resolved_rom),
                ],
                timeout=timeout_int + 5,
            )
            elapsed = time.monotonic() - started_at
            exit_code = proc.returncode
            stdout_str = _coerce_stream_text(proc.stdout)
            stderr_str = _coerce_stream_text(proc.stderr)
            if exit_code == 0:
                status = "PASS"
            elif exit_code in (-1, 255) and elapsed >= max(0.0, timeout_int - 0.25):
                status = "TIMEOUT"
                if not stderr_str:
                    stderr_str = f"Mesen testrunner timed out after {timeout_int} seconds."
            else:
                status = "FAIL"
        except subprocess.TimeoutExpired as te:
            status = "TIMEOUT"
            exit_code = -1
            stdout_str = _coerce_stream_text(
                te.stdout if te.stdout is not None else te.output
            )
            stderr_str = _coerce_stream_text(te.stderr)
            if not stderr_str:
                stderr_str = f"Probe execution timed out after {timeout_int} seconds."
        except Exception as exc:
            status = "FAIL"
            exit_code = -1
            stderr_str = str(exc)
    finally:
        _safe_unlink(lua_temp_path)

    captured_pngs = [
        str(p.resolve())
        for p in expected_pngs
        if p.is_file() and p.stat().st_size > 0
    ]
    if frames_dir is not None and not captured_pngs:
        shutil.rmtree(frames_dir, ignore_errors=True)

    return {
        "status": status,
        "exit_code": exit_code,
        "stdout": stdout_str,
        "stderr": stderr_str,
        "rom_path": str(resolved_rom),
        "injected_symbols": injected_symbols,
        "captured_pngs": captured_pngs,
    }

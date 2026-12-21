from pathlib import Path
import re
import subprocess
import pytest
from PIL import Image

from mesen_mcp import FakeMesenRunner, run_lua_probe


PROBE_FIXTURE_DBG = """\
version\tmajor=2,minor=0
file\tid=0,name="Test.sgs",size=200,mtime=0x6ACEE723,mod=0
seg\tid=0,name="GSUCODE",start=0x038000,size=0x0080,addrsize=absolute,type=ro
seg\tid=1,name="GSURAM",start=0x700000,size=0x0080,addrsize=absolute,type=rw
sym\tid=0,name="cb_gsu_entry",addrsize=absolute,scope=0,val=0x038000,seg=0,type=lab
sym\tid=1,name="cb_state_ptr",addrsize=absolute,scope=0,val=0x700124,seg=1,type=lab
sym\tid=2,name="local@lbl",addrsize=absolute,scope=0,val=0x038010,seg=0,type=lab
sym\tid=3,name="CB_CONST",addrsize=absolute,scope=0,val=0x000042,seg=0,type=equ
"""

PROBE_FIXTURE_CPU_SYM = """\
al 038000 .cb_gsu_entry
al 700124 .cb_state_ptr
al 80C02A .SFX_WRAM_memcpy
"""


def _make_probe_project(tmp_path: Path, *, with_cpu_sym: bool = False) -> Path:
    proj = tmp_path / "probe_proj"
    proj.mkdir()
    (proj / "Test.sfc").write_bytes(b"\x00" * 64)
    (proj / "Test.dbg").write_text(PROBE_FIXTURE_DBG, encoding="utf-8")
    if with_cpu_sym:
        (proj / "Test.cpu.sym").write_text(PROBE_FIXTURE_CPU_SYM, encoding="utf-8")
    return proj


def test_run_lua_probe_inline_script_pass(tmp_path: Path):
    proj = _make_probe_project(tmp_path)
    runner = FakeMesenRunner(stdout="HELLO PROBE\n", stderr="", returncode=0)

    res = run_lua_probe(
        project=str(proj),
        lua_script='print("HELLO PROBE")\nemu.stop(0)\n',
        timeout_seconds=12,
        runner=runner,
    )

    assert res["status"] == "PASS"
    assert res["exit_code"] == 0
    assert res["stdout"] == "HELLO PROBE\n"
    assert res["stderr"] == ""
    assert res["rom_path"] == str((proj / "Test.sfc").resolve())
    assert res["injected_symbols"] == 0
    assert res["captured_pngs"] == []
    assert "--testrunner" in runner.last_cmd
    assert "--timeout=12" in runner.last_cmd
    assert runner.last_lua_code is not None
    assert 'print("HELLO PROBE")' in runner.last_lua_code
    # Temp Lua script must be cleaned up
    lua_arg = next(a for a in runner.last_cmd if str(a).endswith(".lua"))
    assert not Path(lua_arg).exists()


def test_run_lua_probe_with_symbol_list_injection(tmp_path: Path):
    proj = _make_probe_project(tmp_path, with_cpu_sym=True)
    runner = FakeMesenRunner(stdout="ok\n", returncode=0)

    res = run_lua_probe(
        project=str(proj),
        lua_script='print(SYM["cb_gsu_entry"], SYM24["cb_gsu_entry"])\nemu.stop(0)\n',
        symbols=["cb_gsu_entry", "cb_state_ptr", "local@lbl", "NONEXISTENT_SYM"],
        runner=runner,
    )

    assert res["status"] == "PASS"
    assert res["injected_symbols"] == 3
    lua = runner.last_lua_code
    assert lua is not None
    assert '["cb_gsu_entry"] = 0x8000' in lua
    assert '["cb_gsu_entry"] = 0x038000' in lua
    assert '["cb_state_ptr"] = 0x0124' in lua
    assert '["cb_state_ptr"] = 0x700124' in lua
    assert '["local@lbl"] = 0x8010' in lua
    assert '["local@lbl"] = 0x038010' in lua
    assert "NONEXISTENT_SYM" not in lua
    assert lua.index("SYM = {") < lua.index('print(SYM["cb_gsu_entry"]')


def test_run_lua_probe_with_all_symbols_injection(tmp_path: Path):
    proj = _make_probe_project(tmp_path, with_cpu_sym=True)
    runner = FakeMesenRunner(stdout="ok\n", returncode=0)

    res = run_lua_probe(
        project=str(proj),
        lua_script="emu.stop(0)\n",
        symbols="all",
        runner=runner,
    )

    assert res["status"] == "PASS"
    assert res["injected_symbols"] >= 4
    lua = runner.last_lua_code
    assert lua is not None
    assert '["cb_gsu_entry"] = 0x8000' in lua
    assert '["cb_gsu_entry"] = 0x038000' in lua
    assert '["cb_state_ptr"] = 0x0124' in lua
    assert '["cb_state_ptr"] = 0x700124' in lua
    assert '["CB_CONST"] = 0x0042' in lua


def test_run_lua_probe_with_single_symbol_string(tmp_path: Path):
    proj = _make_probe_project(tmp_path)
    runner = FakeMesenRunner(stdout="ok\n", returncode=0)

    res = run_lua_probe(
        project=str(proj),
        lua_script="emu.stop(0)\n",
        symbols="cb_gsu_entry",
        runner=runner,
    )

    assert res["status"] == "PASS"
    assert res["injected_symbols"] == 1
    assert runner.last_lua_code is not None
    assert '["cb_gsu_entry"] = 0x038000' in runner.last_lua_code


def test_run_lua_probe_from_rom_path_and_lua_script_path(tmp_path: Path):
    proj = _make_probe_project(tmp_path)
    rom = proj / "Test.sfc"
    script_file = tmp_path / "probe.lua"
    script_file.write_text('print("FROM FILE")\nemu.stop(0)\n', encoding="utf-8")
    runner = FakeMesenRunner(stdout="FROM FILE\n", returncode=0)

    res = run_lua_probe(
        rom_path=str(rom),
        lua_script_path=str(script_file),
        symbols=["cb_state_ptr"],
        runner=runner,
    )

    assert res["status"] == "PASS"
    assert res["rom_path"] == str(rom.resolve())
    assert res["injected_symbols"] == 1
    assert runner.last_lua_code is not None
    assert 'print("FROM FILE")' in runner.last_lua_code
    assert '["cb_state_ptr"] = 0x700124' in runner.last_lua_code


def test_run_lua_probe_capture_frames(tmp_path: Path):
    proj = _make_probe_project(tmp_path)
    written_paths = []

    def fake_capture(_cmd, lua_code):
        assert lua_code is not None
        assert "_probe_save_frame" in lua_code
        matches = re.findall(r'\[\d+\] = "([^"]+)"', lua_code)
        assert len(matches) == 2
        for raw_path in matches:
            p = Path(raw_path.replace("\\\\", "\\"))
            p.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (16, 16), (10, 20, 30)).save(p, format="PNG")
            written_paths.append(str(p.resolve()))
        return None

    runner = FakeMesenRunner(stdout="captured\n", returncode=0, on_run=fake_capture)
    res = run_lua_probe(
        project=str(proj),
        lua_script="emu.stop(0)\n",
        capture_frames=[1, 60],
        runner=runner,
    )

    assert res["status"] == "PASS"
    assert res["captured_pngs"] == written_paths
    assert len(res["captured_pngs"]) == 2
    for p in res["captured_pngs"]:
        assert Path(p).is_file()
        assert Path(p).stat().st_size > 0
        Path(p).unlink()
    Path(res["captured_pngs"][0]).parent.rmdir()


def test_run_lua_probe_capture_frames_zero(tmp_path: Path):
    proj = _make_probe_project(tmp_path)
    runner = FakeMesenRunner(stdout="", returncode=0)

    res = run_lua_probe(
        project=str(proj),
        lua_script="emu.stop(0)\n",
        capture_frames=[0, 2],
        runner=runner,
    )

    assert res["status"] == "PASS"
    assert res["captured_pngs"] == []
    assert runner.last_lua_code is not None
    assert "emu.eventType.startFrame" in runner.last_lua_code
    assert "[0] =" in runner.last_lua_code
    assert "[2] =" in runner.last_lua_code


def test_run_lua_probe_nonzero_exit_returns_fail(tmp_path: Path):
    proj = _make_probe_project(tmp_path)
    runner = FakeMesenRunner(stdout="bad state\n", stderr="lua error", returncode=2)

    res = run_lua_probe(
        project=str(proj),
        lua_script="emu.stop(2)\n",
        runner=runner,
    )

    assert res["status"] == "FAIL"
    assert res["exit_code"] == 2
    assert res["stdout"] == "bad state\n"
    assert res["stderr"] == "lua error"


def test_run_lua_probe_timeout_returns_timeout(tmp_path: Path):
    proj = _make_probe_project(tmp_path)

    class TimeoutRunner(FakeMesenRunner):
        def run(self, mesen_bin, args, timeout):
            raise subprocess.TimeoutExpired(
                cmd=[mesen_bin] + args,
                timeout=timeout,
                output=b"partial out\n",
                stderr=b"timed out\n",
            )

    res = run_lua_probe(
        project=str(proj),
        lua_script="while true do end\n",
        timeout_seconds=3,
        runner=TimeoutRunner(),
    )

    assert res["status"] == "TIMEOUT"
    assert res["exit_code"] == -1
    assert "partial out" in res["stdout"]
    assert "timed out" in res["stderr"]
    assert res["rom_path"] == str((proj / "Test.sfc").resolve())


def test_run_lua_probe_mesen_native_timeout_exit_255(tmp_path: Path, monkeypatch):
    proj = _make_probe_project(tmp_path)
    ticks = iter([100.0, 102.0])
    monkeypatch.setattr("mesen_mcp.lua_probe.time.monotonic", lambda: next(ticks))
    runner = FakeMesenRunner(stdout="running\n", stderr="", returncode=255)

    res = run_lua_probe(
        project=str(proj),
        lua_script="emu.addEventCallback(function() end, emu.eventType.endFrame)\n",
        timeout_seconds=2,
        runner=runner,
    )

    assert res["status"] == "TIMEOUT"
    assert res["exit_code"] == 255
    assert "timed out" in res["stderr"]


def test_run_lua_probe_validation_errors(tmp_path: Path):
    proj = _make_probe_project(tmp_path)
    runner = FakeMesenRunner()

    # Neither project nor rom_path
    r1 = run_lua_probe(lua_script="emu.stop(0)\n", runner=runner)
    assert r1["status"] == "FAIL"
    assert "project" in r1["stderr"]

    # Neither lua_script nor lua_script_path
    r2 = run_lua_probe(project=str(proj), runner=runner)
    assert r2["status"] == "FAIL"
    assert "lua_script" in r2["stderr"]

    # Both lua_script and lua_script_path
    script_file = tmp_path / "x.lua"
    script_file.write_text("emu.stop(0)\n", encoding="utf-8")
    r3 = run_lua_probe(
        project=str(proj),
        lua_script="emu.stop(0)\n",
        lua_script_path=str(script_file),
        runner=runner,
    )
    assert r3["status"] == "FAIL"
    assert "only one" in r3["stderr"]

    # Missing script file
    r4 = run_lua_probe(
        project=str(proj),
        lua_script_path=str(tmp_path / "missing.lua"),
        runner=runner,
    )
    assert r4["status"] == "FAIL"

    # Negative frame number
    r5 = run_lua_probe(
        project=str(proj),
        lua_script="emu.stop(0)\n",
        capture_frames=[-1],
        runner=runner,
    )
    assert r5["status"] == "FAIL"
    assert "non-negative" in r5["stderr"]

    # Invalid timeout
    r6 = run_lua_probe(
        project=str(proj),
        lua_script="emu.stop(0)\n",
        timeout_seconds=0,
        runner=runner,
    )
    assert r6["status"] == "FAIL"

    # Missing ROM
    empty_dir = tmp_path / "empty_proj"
    empty_dir.mkdir()
    r7 = run_lua_probe(
        project=str(empty_dir),
        lua_script="emu.stop(0)\n",
        runner=runner,
    )
    assert r7["status"] == "FAIL"
    assert ".sfc" in r7["stderr"]

    # Empty symbols dir when symbols requested
    no_syms = tmp_path / "no_syms"
    no_syms.mkdir()
    (no_syms / "Test.sfc").write_bytes(b"\x00" * 64)
    r8 = run_lua_probe(
        project=str(no_syms),
        lua_script="emu.stop(0)\n",
        symbols=["foo"],
        runner=runner,
    )
    assert r8["status"] == "FAIL"
    assert "build artifacts" in r8["stderr"]

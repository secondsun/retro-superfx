---
name: sfx-test-runner
description: >-
  Run, verify, debug, and sync symbols for SuperFX unit tests and full-ROM probes via
  Mesen CE headless (run_sfx_test, assert_sfx_math, capture_sfx_render,
  profile_sfx_execution, run_lua_probe, sfx_resolve_address).
---

# SuperFX Headless Test Runner Skill

Build, execute, sync symbols for, and probe SuperFX unit tests (`snes-sfx-demo/X-GSU/tests/`) and full ROMs using Mesen CE in headless mode.

---

## 1. Primary Execution: `retro-superfx_mesen` MCP Server

Invoke `retro-superfx_mesen` tools directly via **`call_mcp_tool`** (`ServerName: "retro-superfx_mesen"`). No need to read `<appDataDir>/mcp/` schemas or `tools/mesen-mcp/` internals. Inside `/swarm` workers (where native `call_mcp_tool` is absent), invoke the same tools through `./tools/mcp-cli.py mesen <tool> '<json>'`.

### A. Run Unit Test (`run_sfx_test`)
Builds and runs one test, a batch (`test_names`), or `"all"` (automatically skips `@sfx-test status=wip` / `template` tests, including `buffer_rnc`, `decode_rnc`, `hufftable_rnc`). Syncs an *ephemeral* copy of `test.lua` at runtime.

```json
{
  "ServerName": "retro-superfx_mesen",
  "ToolName": "run_sfx_test",
  "Arguments": {
    "test_names": ["cb_road_proj", "cb_sprite_blit", "cb_sprite_ot", "cb_obj_proj", "cb_obj_mode"],
    "timeout_seconds": 15
  }
}
```

### B. Mathematical Assertions (`assert_sfx_math`)
Injects input values into GSURAM or registers, executes the routine, and asserts expected outputs:

```json
{
  "ServerName": "retro-superfx_mesen",
  "ToolName": "assert_sfx_math",
  "Arguments": {
    "test_name": "sqrt",
    "input_overrides": { "INPUT_VAL": 144 },
    "expected_outputs": { "OUTPUT_VAL": 12 },
    "epsilon": 0,
    "timeout_seconds": 15
  }
}
```

### C. Framebuffer Render Capture (`capture_sfx_render`)
Runs a SuperFX demo or scene (`IsoEngine`, `RamMapDemo`, `SpriteScale`) headlessly with optional `inputs` overrides (GSURAM `$70/$71`, WRAM `$7E`, or `r0`–`r15`) and returns `png_path`. Call **`read_file`** directly on `png_path` to inspect visually.

```json
{
  "ServerName": "retro-superfx_mesen",
  "ToolName": "capture_sfx_render",
  "Arguments": {
    "scene_test_name": "IsoEngine",
    "inputs": { "current_level_idx": 1, "pending_level_swap": 1 },
    "timeout_seconds": 15
  }
}
```

### D. Execution Profiling (`profile_sfx_execution`)
Profiles GSU cycle counts, function/label hotspots, instruction cache residency, and VBlank FPS:

```json
{
  "ServerName": "retro-superfx_mesen",
  "ToolName": "profile_sfx_execution",
  "Arguments": { "target_name": "IsoEngine", "warmup_runs": 1, "sample_runs": 2, "top_n": 10 }
}
```

### E. Full-ROM Custom Lua Probe (`run_lua_probe`)
Runs an inline Lua script or `.lua` file against any built ROM (`project` or `rom_path`). Automatically injects `SYM` (16-bit masked) and `SYM24` (24-bit) tables from `*.cpu.sym`/`*.dbg` when `symbols` is `"all"` or a list of names, optionally captures PNGs at `capture_frames`, and hard-enforces `timeout_seconds` (`--timeout=<N>`).

```json
{
  "ServerName": "retro-superfx_mesen",
  "ToolName": "run_lua_probe",
  "Arguments": {
    "project": "snes-sfx-demo/X-GSU/cannonball-sfx",
    "symbols": ["cb_road_render_frame", "CB_OUT"],
    "lua_script": "print(string.format('CB_OUT=%04X', SYM.CB_OUT)); emu.stop(0)",
    "capture_frames": [60],
    "timeout_seconds": 20
  }
}
```

### F. Symbol & Address Resolution (`sfx_resolve_address`)
Resolves symbol names to linker addresses, PC addresses to nearest enclosing labels with deltas, or memory layout ranges from `.dbg` and `.cpu.sym` (never `grep` `.cpu.sym`/`.dbg`):

```json
{
  "ServerName": "retro-superfx_mesen",
  "ToolName": "sfx_resolve_address",
  "Arguments": {
    "project": "snes-sfx-demo/X-GSU/tests/sprite_mask",
    "symbols": ["test_setup", "test_start", "test_stop", "TEST_CASE_IDX", "TEST_RESULT"]
  }
}
```
Also supports single `symbol` (+ optional `end_symbol` for cache span), `address` (`"80:9DA6"`), `range` (`"700000-701FFF"`), `prefix`, and `summary: true`.

---

## 2. Pre-Commit Symbol Synchronization (`sync_test_labels.py`)

`run_sfx_test` patches an *ephemeral* copy of `test.lua` at runtime and does **not** rewrite `test.lua` on disk. Before committing changes to any test whose GSURAM layout changed, sync addresses on disk so `tools/git-hooks/pre-commit` passes:

```bash
python3 .agents/skills/sfx-test-runner/scripts/sync_test_labels.py \
  snes-sfx-demo/X-GSU/tests/<test_name>/Test.cpu.sym \
  snes-sfx-demo/X-GSU/tests/<test_name>/test.lua
```

`sync_test_labels.py`:
1. Extracts lower 16-bit offsets (`address & 0xFFFF`) from `Test.cpu.sym` and updates `test.lua` in-place (`0x%04X`).
2. Checks word alignment on data buffer symbols and presence of required labels (`test_stop`, etc.).
3. Verifies `test.lua` invokes `emu.stop(...)` so Mesen never hangs.

---

## 3. Emergency Fallback CLI & Environment Rules

Only if `retro-superfx_mesen` MCP and `./tools/mcp-cli.py` are both unavailable:

```bash
./tools/run-sfx-test.sh <test_name|all> [timeout_seconds]
```

- Always pass `--testrunner` (all lowercase, no hyphen) and `--timeout=<sec>` to Mesen; `--test-runner` opens GUI mode.
- Always pass `NotificationTimeoutSeconds` on any background `run_command` that launches Mesen.
- Use `./tools/mesen-mcp/.venv/bin/python` whenever importing `PIL`/`Pillow` or `pytest`, and write inline Python as `python3 - <<'EOF'` heredocs.

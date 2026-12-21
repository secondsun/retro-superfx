---
name: create-gsu-test
description: >-
  Creates, configures, and executes automated SuperFX (GSU) unit tests using the
  tests/test_template framework. Use whenever authoring a new X-GSU function or macro
  in snes-sfx-demo/X-GSU/, or when asked to create, write, or run a test for SuperFX
  assembly code, GSU macros (e.g. rom_to_ram, stack macros), or math/rasterization/decompression
  routines.
---

# Creating GSU Unit Tests

This skill guides the creation of automated unit tests for SuperFX (GSU) assembly functions and macros using `tests/test_template` as the foundation, ca65/ld65/libSFX for compilation, and Mesen CE's headless Lua test runner for verification.

---

## Workflow Overview

1. **Scaffold Directory**: Copy `tests/test_template` to `tests/<test_name>/`.
2. **Configure Title**: Update `ROM_TITLE` in `libSFX.cfg` (exactly 21 characters).
3. **SNES Harness (`Test.s`)**: Define test input data in `.segment "GSUDATA"` (ROM Bank `$04`) if needed.
4. **GSU Harness (`Test.sgs`)**: Allocate buffers in `.segment "GSURAM"`, invoke the code under test in `GSUCODE`, let memory settle with NOPs, and halt at `test_stop:`.
5. **Audit Diagnostics & Invariants**: Invoke `retro-superfx_lsp:sfx_audit_diagnostics` to verify syntax, stack cleanup, 8 NOPs before stop, word alignment, and FX3 validity.
6. **Build**: Run `make clean all` in `tests/<test_name>/`.
7. **Extract Symbols & Check Word Alignment**: Resolve symbol addresses and verify word alignment using `call_mcp_tool` (`retro-superfx_mesen:sfx_resolve_address`) or `extract_syms.py --update-lua` (and note that `run_sfx_test` automatically syncs symbol offsets into `test.lua`). Never grep `.cpu.sym` or `.dbg` files directly.
8. **Write Lua Assertions (`test.lua`)**: Hook `test_stop` execution callback on GSU (`cpuType = 4`), inspect RAM, validate against expectations, and call `emu.stop(0)` or `emu.stop(1)`.
9. **Execute**: Run `retro-superfx_mesen:run_sfx_test` headlessly via `call_mcp_tool` (or fallback to `run_test.sh`).

---

## Step-by-Step Instructions

### Step 1: Scaffold Test Directory
Use the helper script [setup_test.py](./scripts/setup_test.py) to clone `test_template` and set up `libSFX.cfg`:

```bash
python3 .agents/skills/create-gsu-test/scripts/setup_test.py <test_name>
```

Alternatively, copy manually:
```bash
mkdir -p tests/<test_name>
cp tests/test_template/{Makefile,Map.cfg,libSFX.cfg,Test.s,Test.sgs,test.lua} tests/<test_name>/
```
If copying manually, edit `libSFX.cfg` to set `define "ROM_TITLE", "<NAME_PADDED_TO_21_CHARS>"`.

---

### Step 2: Configure SNES Assembly (`Test.s`)
If the test requires ROM data (e.g., testing `rom_to_ram` or decompression), place it in `.segment "GSUDATA"` and export the symbol:

```assembly
.segment "GSUDATA"
test_rom_data:
.export test_rom_data
    .byte $DE, $AD, $BE, $EF, $CA, $FE, $BA, $BE
```
*Note*: `GSUDATA` maps to ROM Bank `$04` starting at offset `$8000`.

---

### Step 3: Configure GSU Assembly (`Test.sgs`)
Modify `Test.sgs`:
1. **Include Dependencies**: Include necessary macro files at the top (e.g. `../../common/util.i`, `../../common/stack.i`).
2. **Allocate RAM Buffers**:
   ```assembly
   .segment "GSURAM"
   OUTPUT:
   .res 8
   ```
   Ensure buffers are **word-aligned** (even address). If symbol resolution reports an odd address, prepend `.res 1`.
3. **Invoke Routine**:
   In `test_start:`, call the macro or function under test.
4. **Memory Settling NOPs**:
   SuperFX RAM stores are pipelined/asynchronous. Insert 8 `nop`s before `test_stop:` so buffered writes commit to RAM before Lua intercepts execution.
5. **Halt / Loop Back**:
   Loop back to `test_setup:` (which supports multi-case suites and keeps `sfx_audit_diagnostics` free of `PIPELINE_SETTLING_8_NOP` errors) — or if using `stop`, keep all 8 settling `nop`s immediately before `stop`:
   ```assembly
   test_stop:
       nop
       bra test_setup
       nop
   ```

---

### Step 4: Audit Diagnostics & Assembly Invariants (`call_mcp_tool`)
Before building, validate that `Test.sgs` satisfies syntax constraints, block balancing (`function`/`endfunction`), stack cleanup (`Δ_SP == 0`), and hardware invariants by calling the **`call_mcp_tool`** tool (`sfx_audit_diagnostics` is lazy-loaded on `retro-superfx_lsp`, not a top-level tool name; no schema read required):

```json
{
  "ServerName": "retro-superfx_lsp",
  "ToolName": "sfx_audit_diagnostics",
  "Arguments": {
    "path": "snes-sfx-demo/X-GSU/tests/<test_name>/Test.sgs"
  }
}
```
This catches syntax errors, unclosed blocks, stack leaks on return, missing 8-NOP pipeline settling before `stop`, word alignment issues, hardware `MERGE` instructions (unsupported on FX3), and modal lifetime bugs before linking.

---

### Step 5: Build Test
Compile the test ROM:

```bash
make -C tests/<test_name> clean all
```
Ensure build succeeds with exit code 0.

---

### Step 6: Extract Symbols & Check Word Alignment

> [!IMPORTANT]
> **Never grep `.cpu.sym` or `.dbg` files; always use `sfx_resolve_address` or `extract_syms.py`.** Grepping linker outputs directly violates workspace tool economy policy and misses multi-bank or mapped offset calculations.

Resolve symbol addresses and check word alignment using **`call_mcp_tool`** with `sfx_resolve_address` on `retro-superfx_mesen`:

```json
{
  "ServerName": "retro-superfx_mesen",
  "ToolName": "sfx_resolve_address",
  "Arguments": {
    "project": "tests/<test_name>",
    "symbol": "OUTPUT"
  }
}
```

Or synchronize symbol addresses into `test.lua` using [extract_syms.py](./scripts/extract_syms.py):

```bash
python3 .agents/skills/create-gsu-test/scripts/extract_syms.py tests/<test_name>/Test.cpu.sym --update-lua tests/<test_name>/test.lua
```

Verify that all data buffers (`INPUT`, `OUTPUT`, `TEST_CASE_IDX`, `TEST_RESULT`) are reported as **word-aligned** (even 16-bit offset). Note that `retro-superfx_mesen:run_sfx_test` syncs an *ephemeral* copy of `test.lua` at runtime and does **not** rewrite the file on disk; always run `extract_syms.py --update-lua` or `.agents/skills/sfx-test-runner/scripts/sync_test_labels.py` before committing so the pre-commit symbol check passes.

---

### Step 7: Configure Lua Test Assertions (`test.lua`)
Edit `tests/<test_name>/test.lua`:
- Intercept `test_stop` (and `test_setup` for multi-case harnesses):
  ```lua
  emu.addMemoryCallback(onTestStop, emu.callbackType.exec, test_stop, test_stop, 4, emu.memType.gsuWorkRam)
  ```
  > [!IMPORTANT]
  > Always pass the 6th argument `emu.memType.gsuWorkRam` (with `cpuType = 4` for GSU) when the test executes from GSURAM (`PBR = $70`). Omitting `emu.memType.gsuWorkRam` causes Mesen CE to silently miss the callback and time out.
- Read memory using `emu.read(...)` (bytes) or `emu.readWord(...)` / `emu.read16(...)` (words).
- When loading external binary fixtures (`Data/*.bin`) inside `test.lua`, always resolve paths relative to `script_dir` (included in `test_template/test.lua` via `debug.getinfo(1, "S").source`) rather than relying on the process CWD or hardcoding `/Users/...` or `/home/...` paths.
- Log results using `print(...)` so they output to `stdout` in test runner mode.
- Call `emu.stop(0)` on PASS, `emu.stop(1)` on FAIL.

---

### Step 8: Run and Verify Test

#### Primary Method: retro-superfx_mesen MCP Server (`call_mcp_tool`)
Agents must strongly prefer executing tests headlessly by calling the **`call_mcp_tool`** tool (`run_sfx_test` and `assert_sfx_math` are lazy-loaded behind `call_mcp_tool`, not top-level tool declarations; no schema read required):

```json
{
  "ServerName": "retro-superfx_mesen",
  "ToolName": "run_sfx_test",
  "Arguments": {
    "test_name": "<test_name>",
    "timeout_seconds": 15
  }
}
```

For parameterized test vectors, call **`call_mcp_tool`** with:
```json
{
  "ServerName": "retro-superfx_mesen",
  "ToolName": "assert_sfx_math",
  "Arguments": {
    "test_name": "<test_name>",
    "input_overrides": { "INPUT_LABEL": 100 },
    "expected_outputs": { "OUTPUT_LABEL": 10 },
    "timeout_seconds": 15
  }
}
```

#### Emergency Fallback CLI Execution
Only if `call_mcp_tool` is unavailable, run using [run_test.sh](./scripts/run_test.sh) or directly with Mesen:

```bash
# Using helper script
./.agents/skills/create-gsu-test/scripts/run_test.sh tests/<test_name> 10

# Or directly with Mesen:
Mesen --testrunner --timeout=10 tests/<test_name>/test.lua tests/<test_name>/Test.sfc
```

> [!IMPORTANT]
> Always pass `--testrunner`. Do **NOT** include a hyphen (`--test-runner`), which causes Mesen to launch GUI mode instead of headless runner mode.

---

## Additional References & Examples

- [SuperFX 3 (FX3) Specifications](./references/fx3_specifications.md): Randy Linden's FX3 technical specifications, memory maps, simultaneous bus access, and MERGE macro workaround.
- [SuperFX Instruction Set Reference](./references/superfx_instruction_set.md): Complete GSU instruction manual, opcodes, machine cycles, flag behavior, and pipeline delay slots.
- [Mesen CE Lua API Guide](./references/mesen_lua_api.md): Complete API docs for callbacks, memory read/write, and CLI flags.
- [SuperFX Test Guide](./references/superfx_guide.md): Hardware register conventions, pipeline settling, and memory mapping.
- [rom_to_ram Complete Example](./examples/rom_to_ram_example.md): End-to-end code for the `rom_to_ram` unit test.

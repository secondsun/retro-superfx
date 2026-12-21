---
name: diagnosing-bugs
description: Diagnosis loop for hard bugs, visual glitches, and performance regressions. Use when the user says "diagnose"/"debug this", or reports something broken/throwing/failing/slow.
---

# Diagnosing Bugs

A discipline for hard bugs across SNES/65816, SuperFX (FX3/GSU), SPC700, and JVM/TS tooling. Skip phases only when explicitly justified.

When exploring the codebase, check relevant `GLOSSARY.md` files and ADRs in the area you're touching.

## Phase 1: Build a tight red-capable feedback loop

**This is the skill.** Everything else is mechanical. With a **tight** pass/fail signal (one that goes _red_ on _this_ bug), bisection, hypothesis-testing, and instrumentation all just consume it. Without one, staring at code proves nothing.

### SNES / FX3 / Mesen loop ladder (in order of preference)

1. **Isolated GSU unit test** via `retro-superfx_mesen:run_sfx_test` (or `assert_sfx_math` with injected inputs). Batch suites with `test_names: [...]` (e.g. `["cb_road_proj", "cb_sprite_blit", "cb_sprite_ot", "cb_obj_proj", "cb_obj_mode"]`).
2. **Full-ROM headless Lua probe** via `retro-superfx_mesen:run_lua_probe` (injects `SYM`/`SYM24` from `.cpu.sym`/`.dbg`, enforces `--timeout=<N>`, optionally saves PNGs at `capture_frames`). Use `./tools/mcp-cli.py mesen run_lua_probe '<json>'` inside `/swarm` workers.
3. **Visual framebuffer capture** via `retro-superfx_mesen:capture_sfx_render` (or `run_lua_probe` `capture_frames`) followed by `read_file` on the PNG path. For `cannonball-sfx`, also check `./tools/run_telemetry.sh --frames 340 --profile-stages --assert-budget`.
4. **C++ oracle differential check** (`cannonball-sfx`): run `snes-sfx-demo/X-GSU/cannonball-sfx/tools/diff_oracle.py` against the compiled `cb_oracle` (`tools/build_oracle.sh`) to pinpoint the exact frame/field where GSU/65816 math diverges from reference OutRun Rev B.
5. **Static audit** via `retro-superfx_lsp:sfx_audit_diagnostics` (catches `BRANCH_RANGE_RISK`, `MERGE`, missing 8-NOP settling, modal prefix clobbers, stack imbalance, and alignment errors before rebuilding).
6. **Perf baseline** via `retro-superfx_mesen:profile_sfx_execution` (GSU cycles, instruction-cache residency, VBlank FPS).
7. **JVM / tool bug**: targeted `./mvnw test -Dtest=<Class>` or `./tools/mesen-mcp/.venv/bin/pytest <path>`.
8. **Bisection harness** (`git bisect run`) or **property/fuzz loop** when a regression appeared between commits or only fires intermittently.
9. **HITL bash script** (`scripts/hitl-loop.template.sh`) only when human eyes/input on hardware are strictly required.

### Python helper rules

- Always write inline Python as `python3 - <<'EOF'` heredocs (avoid backslash-escaped `python3 -c '...'`).
- Use `./tools/mesen-mcp/.venv/bin/python` whenever importing `PIL`/`Pillow` or `pytest`.

### Tighten the loop

Once you have _a_ loop, **tighten** it:
- **Faster**: cache setup, skip unrelated init, pass `--timeout=<sec>` to Mesen (and `NotificationTimeoutSeconds` on background `run_command`), narrow to a single frame/test case.
- **Sharper**: assert on the exact pixel, RAM word, register, or diagnostic code (not just "didn't crash").
- **Deterministic**: seed inputs, inject state via `input_overrides` / `inputs` / `SYM` instead of rebuilding or driving real-time joypad delays.

For rare/intermittent bugs (e.g., frame-boundary IRQ jitter, cache/bus contention), raise the reproduction rate (loop input states, sweep H/V-IRQ phases, run 100+ frames or fuzz vectors).

### When you genuinely cannot build a loop

Stop and report what you tried. Ask the user for: (a) access to the missing ROM/asset/environment, (b) a captured artifact (frame PNG, `.cpu.sym`/`.sfc` dump, Mesen telemetry log, or exception stack trace), or (c) permission to add temporary instrumentation. Stop before hypothesising without a loop.

### Completion criterion: a tight red-capable command

Phase 1 is done when you can name **one command or MCP call** you have already executed that is:
- [ ] **Red-capable**: asserts the **user's exact symptom** (goes red on this bug, green once fixed).
- [ ] **Deterministic**: same verdict every run.
- [ ] **Fast**: seconds, not minutes.
- [ ] **Agent-runnable**: unattended (except HITL via `scripts/hitl-loop.template.sh`).

If you catch yourself reading code to build a theory before this command exists, **stop**. No red-capable command, no Phase 2.

## Phase 2: Reproduce + minimise

Run the loop and confirm it goes red on the **user's exact symptom** (not a nearby failure). Record the exact wrong RAM word, pixel coordinate, cycle delta, screenshot defect, or error line.

### Minimise

Shrink the repro to the **smallest scenario that still goes red**: drop unrelated frames, sprites, layers, input states, or helper calls one at a time, re-running after each cut. Done when every remaining element is load-bearing.

## Phase 3: Hypothesise

Generate **3–5 ranked, falsifiable hypotheses** before testing any of them. Each must state its prediction:

> Format: "If <X> is the cause, then <changing Y> will make the bug disappear / <changing Z> will make it worse."

Share the ranked list with the user when helpful (don't block if AFK).

## Phase 4: Instrument

Map each probe to one prediction from Phase 3. Change one variable at a time.

Tool preference:
1. **Breakpoint / memory callback probe** via `run_lua_probe` (inspect `emu.readWord`, `emu.getState()`, `SYM`/`SYM24` at the exact PC/frame) or `sfx_resolve_address` to map PCs to labels.
2. **Targeted `[DEBUG-a4f2]` print/log tags** at the seam separating hypotheses (easy to strip via one `grep`).
3. **Perf branch**: measure first with `profile_sfx_execution` or `run_telemetry.sh --profile-stages`, then bisect.

## Phase 5: Fix + regression test

Write the regression test **before the fix** at the real bug seam:
- GSU/65816 math or raster bug → failing `X-GSU/tests/<name>/` unit test (or `cb_oracle` differential vector).
- Scene/rendering/IRQ bug → failing `run_lua_probe` assertion or visual PNG gate.
- Tool/LSP bug → failing JUnit/pytest case.

If no seam exists, flag that architectural gap explicitly.

Run the red test, watch it fail, apply the fix, watch it pass, then re-run the Phase 1 loop against the original (un-minimised) scenario.

## Phase 6: Cleanup

- [ ] Original repro is green (re-run Phase 1 loop).
- [ ] Regression test passes.
- [ ] All `[DEBUG-...]` instrumentation removed (`grep` the prefix).
- [ ] Throwaway probes/prototypes deleted.
- [ ] Root cause (verified hypothesis) and hypothesis that turned out false are stated cleanly in the final report / commit summary.

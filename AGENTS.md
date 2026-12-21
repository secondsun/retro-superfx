# AGENTS.md — `retro-superfx` Umbrella Workspace Guide

Umbrella workspace coordinating 6 interconnected SNES / SuperFX (GSU / FX3) libraries, compiler passes, language tooling, asset studio, and homebrew demos.

## 1. Multi-Repository Topology

```
                                [java-language-server]
                             (LSP protocol models & RPC)
                                          │
                                          ├────────────────────────┐
                                          ▼                        ▼
                                    [retro-common] ──> [sfx-optimizer] ──> [retro-lsp]
                              (Lexer, parser, AST)     (Register allocator    (VS Code extension
                                          │             & compiler pass)      & server backend)
       [sfx-studio]                       │                        │
  (Asset & level studio,                  │                        ▼
   CLI & StudioMCP)                       │                        │
          │                               ▼                        ▼
          └───────────────────────> [snes-sfx-demo]
                                ├── libSFX (SDK, libSFX.make & cc65 tools)
                                ├── X-GSU  (Macro DSL, IsoEngine, IsoRPGDemo, cannonball-sfx)
                                └── SpriteScale / edge-table (Demos)
```

| Project | Role | Guide |
|---|---|---|
| `java-language-server` | Java 26 LSP protocol models & JSON-RPC (`dev.secondsun:languageserver`) | [`java-language-server/AGENTS.md`](java-language-server/AGENTS.md) |
| `retro-common` | Java 26 lexer, parser, `WorkspaceIndex`, 6502/65816/SuperFX ISA (`dev.secondsun:retro-common`) | [`retro-common/AGENTS.md`](retro-common/AGENTS.md) |
| `sfx-optimizer` | Kotlin/Java Chaitin-Briggs allocator, `R10` spill lowering, inliner, peephole (`dev.secondsun:sfx-optimizer`) | [`sfx-optimizer/AGENTS.md`](sfx-optimizer/AGENTS.md) · [Pipeline](docs/sfx-optimizer-pipeline-integration.md) |
| `retro-lsp` | Java 26 JLink LSP/MCP server + VS Code extension (`dev.secondsun:retro-lsp`) | [`retro-lsp/AGENTS.md`](retro-lsp/AGENTS.md) |
| `sfx-studio` | Umbrella-tracked Kotlin/Compose asset & level studio + `StudioMCP` | [`sfx-studio/AGENTS.md`](sfx-studio/AGENTS.md) |
| `snes-sfx-demo` | `libSFX` SDK, `X-GSU` DSL, `IsoEngine`/`IsoRPGDemo`/`cannonball-sfx`, Mesen tests | [`snes-sfx-demo/AGENTS.md`](snes-sfx-demo/AGENTS.md) |

---

## 2. Core Hardware, Language & Test Contracts

- **SuperFX (FX3 / GSU)**: Authoritative register roles, modal scope, `MERGE`-free workarounds, 8-NOP settling, `ldw`/`stw` alignment, immediate bounds, branch reach (`[-128..127]`), and 512B cache rules live in [`.agents/rules/sfx-assembly-rules.md`](.agents/rules/sfx-assembly-rules.md).
- **65816 & `libSFX`**: Short branch reach (`jmp`/`brl`), `RW_push`/`RW_pull` pairing, `RW_forced` on `VBL_set`/`IRQ_set` callbacks, and symbol hygiene live in [`docs/agents/snes-65816-libsfx.md`](docs/agents/snes-65816-libsfx.md).
- **JVM Toolchain (`./mvnw`, Spotless, Javadoc, `~/.m2`)**: Load [`docs/agents/jvm-toolchain.md`](docs/agents/jvm-toolchain.md) before editing Java/Kotlin subprojects.
- **Unit Test Gate**: New X-GSU `function`s require a passing Mesen CE test in `snes-sfx-demo/X-GSU/tests/<name>/` ([`create-gsu-test`](.agents/skills/create-gsu-test/SKILL.md)). Skip WIP RNC suites (`buffer_rnc`, `decode_rnc`, `hufftable_rnc`). Whenever touching `cannonball-sfx/src/gsu/` or `include/cb_abi.i`, run `run_sfx_test(test_names=["cb_road_proj","cb_sprite_blit","cb_sprite_ot","cb_obj_proj","cb_obj_mode"])`.

---

## 3. Mandatory Skill & Tool Routing

Invoke MCP tools directly via **`call_mcp_tool`** (all 3 servers are lazy-loaded; no need to read `<appDataDir>/mcp/` schemas). In `/swarm` workers (where native `call_mcp_tool` is absent), use **`./tools/mcp-cli.py <lsp|mesen|studio> <tool> '<json>'`**. Copy-paste JSON payloads and `./tools/*.sh` flags live in [`docs/agents/mcp-tools.md`](docs/agents/mcp-tools.md).

| Task / Trigger | First Action (Mandatory) |
|---|---|
| Bug report, visual glitch, broken behavior, or regression | Read [`.agents/skills/diagnosing-bugs/SKILL.md`](.agents/skills/diagnosing-bugs/SKILL.md) and build a tight red-capable reproducer before hypothesising. |
| Authoring/refactoring GSU `.i`/`.sgs` kernels | Read [`.agents/skills/sfx-macro-language/SKILL.md`](.agents/skills/sfx-macro-language/SKILL.md) first. |
| Mesen tests, `.cpu.sym`/`.dbg` addresses, profiling, renders, or Lua probes | Read [`.agents/skills/sfx-test-runner/SKILL.md`](.agents/skills/sfx-test-runner/SKILL.md) and call `retro-superfx_mesen` (`run_sfx_test`, `assert_sfx_math`, `capture_sfx_render`, `profile_sfx_execution`, `run_lua_probe`, `sfx_resolve_address`). Batch via `test_names` / `symbols`. |
| Symbol definition, doc comment, or file outline (`.s`/`.sgs`/`.i`/`.inc`) | Call `retro-superfx_lsp:sfx_lookup_symbol` (batch `symbols: [...]` with `contextLines`; pass `outline: true` before reading >250-line `.i`/`.s` files). |
| Symbol usages/references (`.s`/`.sgs`/`.i`/`.inc`) | Call `retro-superfx_lsp:sfx_find_references`. |
| Static syntax, FX3, `BRANCH_RANGE_RISK`, or stack-balance audit | Call `retro-superfx_lsp:sfx_audit_diagnostics` (or `sfx_expand_macro` / `sfx_analyze_registers`). |
| Texture atlases (`.sfxproj`) | Read [`.agents/skills/texture-atlas/SKILL.md`](.agents/skills/texture-atlas/SKILL.md), call `retro-superfx_studio:sfx_pack_textures`, verify via `capture_sfx_render`. |
| Isometric levels (`.sfxlevel`) | Read [`.agents/skills/iso-level/SKILL.md`](.agents/skills/iso-level/SKILL.md), call `retro-superfx_studio:sfx_manage_level`. |
| Inspecting captured `.png` screenshots | Call `read_file` directly on the `.png` path. |
| Regex/TODO scans, Lua/Python/cfg files, `.build/*.opt.sgs` | Use `grep`. |

> **Policy**: Prefer `retro-superfx_lsp` / `retro-superfx_mesen` (or `./tools/mcp-cli.py`) over `grep` on assembly definitions, usages, and `.cpu.sym`/`.dbg` files; fall back to `grep` only if unavailable or empty, and say so.

---

## 4. Execution Hygiene, Model Routing & References

- **Mesen Timeouts**: Always pass `--timeout=<sec>` to Mesen and `NotificationTimeoutSeconds` on any background `run_command` launching Mesen.
- **Model Routing (`invoke_subagent` / `/swarm`)**: Pin `Neon (High)`/`Neon (XHigh)` for 65816/GSU/SPC700 assembly authors and verifiers; reserve `Carbon (High)` for read-only codebase research/audits and `Hydrogen` for lightweight coordination only.
- **Context Hygiene**: Proactively recommend `/compact` or a fresh handoff thread with a state summary after completing a major milestone or multi-subagent wave.
- **Hooks & Evals**: Run `./tools/install-git-hooks.sh` once per clone. Run `./tools/run-evals.sh --changed` (or `--tier 0`) after editing `AGENTS.md`, `.agents/`, or `tools/`.
- **References**: [`.agents/rules/cross-repo-invariants.md`](.agents/rules/cross-repo-invariants.md) · [`CODING_STANDARDS.md`](CODING_STANDARDS.md) · [`docs/agents/mcp-tools.md`](docs/agents/mcp-tools.md) · [`docs/agents/domain.md`](docs/agents/domain.md) · [`docs/agents/issue-tracker.md`](docs/agents/issue-tracker.md) · [`docs/agents/triage-labels.md`](docs/agents/triage-labels.md).
- **Domain Skills**: `build-workspace`, `create-gsu-test`, `diagnosing-bugs`, `iso-level`, `lsp-feature-dev`, `rebase-submodules`, `sfx-macro-language`, `sfx-test-runner`, `texture-atlas`, `update-submodules`, `verify-pipeline`.

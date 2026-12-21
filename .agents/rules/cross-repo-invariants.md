# Cross-Repository Invariants

Workspace boundaries and maintenance rules across `retro-superfx`. For topology diagram see [`AGENTS.md`](../../AGENTS.md); for FX3 rules see [`sfx-assembly-rules.md`](sfx-assembly-rules.md); for Java/Kotlin toolchain rules (`./mvnw`, Spotless, Javadoc, `~/.m2`) see [`docs/agents/jvm-toolchain.md`](../../docs/agents/jvm-toolchain.md).

## 1. Multi-Repository Isolation & Acyclic Dependencies

- Five subprojects (`java-language-server`, `retro-common`, `sfx-optimizer`, `retro-lsp`, `snes-sfx-demo`) are standalone Git submodules; `sfx-studio` is umbrella-tracked. Commit each submodule separately from umbrella files.
- Keep dependencies strictly acyclic (`java-language-server` → `retro-common` → `sfx-optimizer` → `retro-lsp`; `sfx-studio` and `snes-sfx-demo` consume upstream outputs without reverse edges).
- `snes-sfx-demo/libSFX` bundles precompiled `cc65` binaries and drives ROM builds via `libSFX/libSFX.make` (with `sfx-optimizer` wired ahead of `ca65`).

## 2. Documentation & README Sync

- Update the affected project's `README.md` (and umbrella `README.md` if cross-cutting) whenever adding features, CLI flags, settings, or architectural changes.

## 3. MCP Server & Tool Lifecycle

When creating or modifying an MCP server (`retro-superfx_mesen`, `retro-superfx_lsp`, `retro-superfx_studio`) or adding a tool:
1. Update related `.agents/skills/` docs with the tool's JSON schema as the primary path over raw shell commands.
2. Update `AGENTS.md` and `docs/agents/mcp-tools.md`.
3. Verify schema registration under `~/.gemini/antigravity/mcp/<server_name>/` and `mcp_config.json`.
4. Run a smoke test (via pytest / `mcp-cli.py` / `run-evals.sh --tier 0`).
5. **Keep Live MCP Daemons Running**: Do not `kill` active `mesen_mcp.server`, `retro-lsp --mcp`, or `sfx-studio` stdio servers mid-session (the host does not auto-respawn them); verify changes via tests or `mcp-cli.py`.

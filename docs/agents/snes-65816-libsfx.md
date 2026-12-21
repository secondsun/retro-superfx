# 65816 & `libSFX` Assembly Rules

Disclosed reference for [`AGENTS.md`](../../AGENTS.md). Load when authoring or modifying SNES 65816 `.s`/`.i` code under `snes-sfx-demo/`.

## 1. 65816 Short Branch Reach (`[-128..127]`)

Relative branches (`bra`, `beq`, `bne`, `bmi`, `bpl`, `bcc`, `bcs`, `bvc`, `bvs`) encode a signed 8-bit displacement (`-128..+127` bytes).

- When a conditional body exceeds ~40 instructions (or contains macro expansions), emit an **inverted short branch over `jmp`** (or use `brl` for unconditional/long 16-bit relative branches) on the first try:
  ```assembly
  ; Instead of: beq far_skip (risks range overflow)
  bne @skip_far
  jmp far_skip
  @skip_far:
  ```
- Run `retro-superfx_lsp:sfx_audit_diagnostics` before `make` to catch `BRANCH_RANGE_RISK` warnings early.

## 2. `libSFX` `RW` Register-Width Stack Discipline

`libSFX/include/CPU.i` tracks `A` (`M`) and `X/Y` (`X`) widths lexically at assemble time:

- **1:1 Pairing**: Pair every `RW_push <mode>` with exactly one `RW_pull` (route early exits to a single tail label before `RW_pull`).
- **Valid `RW_forced` Modes**: `a8i16`, `a16i16`, `a8i8`, `a16i8`.
- **Interrupt Entry (`SFX_AUTO_READOUT_FIRST = YES`)**: `libSFX`'s `VBlankVector` enters `VBL_set` / `IRQ_set` callbacks in `a16i16` (`M=0`). Begin every `VBL_set` and `IRQ_set` callback with an explicit `RW_forced a8i16` (or the handler's true entry width).
- **Diagnostics**: Keep `RW_assert <mode>` at non-obvious branch joins when debugging mismatched `M`/`X` assembly errors.

## 3. Macro & Symbol Hygiene

- **Avoid single-letter symbol names** (`S`, `A`, `X`, `Y`, etc.) that collide with `libSFX` macros, register names, or `ca65` keywords.
- **24-bit far addressing**: Omit outer parentheses in far expressions (`lda f:CB_DESC_LONG + 2`, not `lda f:(CB_DESC_LONG + 2)`).

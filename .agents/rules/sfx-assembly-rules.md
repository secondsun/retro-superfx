# SuperFX (GSU / FX3) Assembly & Macro Rules

Authoritative register roles, instruction semantics, FX3 hardware constraints, and verification gates for SuperFX assembly across `retro-superfx`.

---

## 1. Register Roles

| Reg | Role |
|---|---|
| `R0` | Default accumulator, `Sreg`, and `Dreg`; resets after any non-prefix instruction |
| `R1`–`R3` | Parameters, pointers, scratch (`R3` standard return / output pointer) |
| `R4` | Low 16 bits of hardware `LMULT` product (never pass `R4` as dest in `condensed_lmult`) |
| `R6` | Multiplicand for hardware `LMULT` / `MULT` |
| `R7`–`R9` | General scratch |
| `R10` | Dedicated ascending word stack pointer (`stack.i`); never allocate as a variable |
| `R11` | Link register (`link #4`, `call`, `return`) |
| `R12` / `R13` | Hardware loop counter / loop target address (`loop`) |
| `R14` | ROM pointer with prefetch buffer (`romb`, `getb`, `getbh`, `getc`) |
| `R15` | Program Counter (`PC`); writing jumps immediately; never allocate as a variable |

---

## 2. Instruction Semantics & Branch Reach

1. **Modal Prefix Scope (`with`, `to`, `from`)**: Modifies `Sreg`/`Dreg` for the **single immediately following instruction only**, then resets both to `R0`.
   | Prefix | `Sreg` | `Dreg` | Note |
   |---|---|---|---|
   | `with Rn` | `Rn` | `Rn` | **Destructive** to `Rn`; use for in-place updates, never non-destructive comparisons |
   | `from Rn` | `Rn` | `R0` | Preserves `Rn`, writes result & flags to `R0` (clobbers live `R0` on `sub #0`/`add #0`) |
   | `to Rn` | `R0` | `Rn` | Reads `R0`, stores result in `Rn` |
   - Use `cmp` (or `from Rn; sub Rm` when `R0` is free) for non-destructive compares; use `with Rn; add #0` or `moves Rn, Rn` to test flags without clobbering `R0`.
2. **No Prefix Before `move` Pseudo-Ops**: `move`, `moves`, `moveb`, `movew` set their own modal prefix internally; placing `to`/`with`/`from` before them is wasted and flagged (`MODAL_PREFIX_OVERWRITTEN`).
3. **Branch Delay Slots**: Every branch (`bra`, `beq`, `bne`, `bmi`, `bge`, `blt`, etc.) has a 1-instruction delay slot — fill with `nop` unless intentionally scheduling an instruction into it.
4. **GSU Branch Reach (`[-128..127]` after macro/`R10` spill expansion)**: Relative branches encode a signed 8-bit displacement evaluated *after* macro and `sfx-optimizer` spill expansion. Whenever a target may sit past ~110 bytes (or across expanded macros/`for`/spill frames), jump via `iwt r15, #target; nop` instead of a short branch, and run `retro-superfx_lsp:sfx_audit_diagnostics` (`BRANCH_RANGE_RISK`) before `make`.

---

## 3. FX3 Hardware Constraints

1. **No Hardware `MERGE`**: FX3 lacks `MERGE`; emulate with `hib`/`lob`/`swap`/`or` (see `cb_lmult` in `cannonball-sfx/include/cb_abi.i` or `condensed_lmult` in `X-GSU/gsu_maths/gsu_vector.i`).
2. **Plot Cache Flush & 8-NOP Settling**: Flush dual 8-pixel plot caches with `rpix; rpix`, then execute **8 consecutive `nop`s** before `stop` or Lua RAM inspection so pipelined Work RAM writes commit.
3. **Alignment & Bus**: `ldw`/`stw` require even addresses and read/write `GSURAM` (`$700000`, masked to 8 KB `$1FFF`) only. Read ROM tables via `romb` + `r14` + `getb`/`getbh` (or copy into `GSURAM`).
4. **Operands & Immediate Bounds**:
   - Register forms of `and`, `bic`, `or`, `xor`, `mult`, `umult` encode `R1`–`R15` only (`$70` is `merge`).
   - Short immediates on ALU/mult ops are `#0`–`#15` (`sbc` has no immediate form); `link` is `#1`–`#4`. Load larger constants with `ibt` or `iwt`.
   - `ca65`'s `ibt` macro asserts `0..255`; mask negative literals as `ibt r0, #<(-128)` (or `#$80`).
5. **512-Byte Instruction Cache**: `cache` updates `CBR = R15 & $FFF0` and clears all 32×16B lines when `CBR` changes. Place `cache; move r13, r15` once before hot leaf loops (> 20 iterations, < 512 B) — never inside loops or helper subroutines. `call`/`jmp`/`bra` do **not** flush the cache.

---

## 4. Stack, Loop & Scene Verification Invariants

1. **`R10` Stack**: Ascending word stack — push `stw (r10); inc r10; inc r10`, pop `dec r10; dec r10; ldw (r10)`.
2. **Loop Preservation**: `for`/`forR` pushes `R12`/`R13` (`+4B`); `endfor` pops them via `restoreloop`. Balance stack pushes/pops inside every loop, and preserve `R12`/`R13` around callees that clobber them.
3. **Full Scene Capture Gate**: Optimizations or refactors affecting full scenes (`IsoEngine`, `SpriteScale`, `cannonball-sfx`) require visual PNG inspection (`capture_sfx_render` or `run_lua_probe` `capture_frames` + `read_file` on the PNG) confirming `non_black_pixels > 0` before completion. Isolated unit tests alone are insufficient.

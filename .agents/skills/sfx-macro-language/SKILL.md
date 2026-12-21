---
name: sfx-macro-language
description: >-
  Author, refactor, or compile SuperFX X-GSU ca65 macro DSL code (.i/.sgs) using
  sfx-optimizer (function/call/return, register allocation, R10 stack, loops, signed conditionals).
---

# SuperFX X-GSU Macro Language & `sfx-optimizer` Guide

Documents the high-level macro DSL in `snes-sfx-demo/X-GSU/common/` and its production compiler pass in `sfx-optimizer` (invoked automatically by `snes-sfx-demo/libSFX/libSFX.make`). For hardware register roles and FX3 invariants, see [`.agents/rules/sfx-assembly-rules.md`](../../../.agents/rules/sfx-assembly-rules.md).

Core headers:
- `snes-sfx-demo/X-GSU/common/function.i`: `function`, `call`, `return`, `endfunction`.
- `snes-sfx-demo/X-GSU/common/stack.i`: `R10` ascending word stack (`init_stack`, `gsu_stack_push`, `gsu_stack_pop`, `gsu_stack_peek`, `gsu_stack_alloc*`).
- `snes-sfx-demo/X-GSU/common/control.i`: Signed conditionals (`if_lt`, `if_gt`, `if_eq`, `if_lte`) and loops (`for`, `forR`, `endfor`).
- `snes-sfx-demo/X-GSU/common/structs.i` & `util.i`: Structs (`vector3`, `vector4`, `matrix4`, `camera`) and helpers.

---

## 1. Production `sfx-optimizer` Build Pipeline

`sfx-optimizer` runs ahead of `ca65` in `libSFX.make` for every `.sgs` unit:

```
Source .sgs / .i  ──>  sfx-optimizer (inline, hoist, 2-pass Chaitin-Briggs,
                       R10 spill lowering, peephole, .dbg line mapping)
                  ──>  .build/<name>.opt.sgs (+ .d depfile)
                  ──>  ca65 / ld65  ──>  ROM .sfc
```

Key `Makefile` integration (`libSFX.make`):
```makefile
sfx_opt       := java -jar $(UMBRELLA_ROOT)/sfx-optimizer/target/sfx-optimizer.jar
SFX_OPT_FLAGS ?= --Werror --stats
override SFX_OPT_FLAGS += -I ../ -I include -I gen
```
- `--Werror` promotes warnings (including register-spill warnings) to build errors.
- `--stats` prints per-function register counts, spills, inlines, and peephole savings.
- Repackage `sfx-optimizer.jar` after editing `sfx-optimizer/` via `./mvnw -q package -DskipTests`.
- Inspect generated assembly in `.build/*.opt.sgs` when debugging allocator spills or branch reach. Full architecture and benchmarks live in [`docs/sfx-optimizer-pipeline-integration.md`](../../../docs/sfx-optimizer-pipeline-integration.md).

---

## 2. Functions, Calls, Returns & Register Allocation

With `sfx-optimizer` active, functions declare symbolic parameters, return values, and local variables:

```assembly
function <name> [param1, param2, ...] [: <ret>]
    register local1, local2
    register pinned = r4          ; pre-colored hardware register constraint
    ...
    call <callee> arg1, arg2 : dst
    ...
    return [ret]
endfunction
```

- **Scoping**: Each `function ... endfunction` forms an isolated liveness/interference scope. Plain labels and constants are untouched.
- **Colors**: `sfx-optimizer` allocates declared `register`s and parameter/return names into `R1`–`R9`, `R11`–`R13` (never `R10` stack pointer or `R15` PC).
- **Spill Lowering**: When interference exceeds available colors, pass 2 reserves 2 address-capable scratch registers (`R1`–`R9`, `R11`), emits balanced `R10` spill slots adjusted for dynamic `deltaSp` (`for`/`forR` `+4B`, push/pop), and keeps address math before flag-setting instructions. Avoid spills on hot leaf loops — keep live ranges tight or split cold paths.
- **Calls & Parallel Moves**: `call <callee> <args> [: <dst>]` lowers argument/return shuffles via parallel-move resolution (3-instruction XOR swaps where safe).

### Canonical Example (`snes-sfx-demo/X-GSU/cannonball-sfx/src/gsu/cb_sprite_ot.i`)

```assembly
function cb_sprite_popcount32 mask_lo, mask_hi : bit_cnt
        ibt     bit_cnt, #0

        ibt     r12, #16
        cache
        move    r13, r15
        with    mask_lo
        lsr
        with    bit_cnt
        adc     #0
        loop
        nop

        ibt     r12, #16
        move    r13, r15
        with    mask_hi
        lsr
        with    bit_cnt
        adc     #0
        loop
        nop

        return  bit_cnt
endfunction
```

Caller side (from `cb_sprite_blit.i`):
```assembly
        call    _cb_ot_find_nonempty bkt_ptr, bkt_rem : node_ptr
```

---

## 3. Core Macro Reference

### `move` / `moves`
```assembly
move Dreg, Sreg              ; with Sreg; to Dreg
move Rn, #imm                ; ibt (8-bit) or iwt (16-bit)
moves Dreg, Sreg             ; with Dreg; from Sreg (sets flags)
```
Never precede `move`/`moves`/`moveb`/`movew` with `to`/`with`/`from` (`MODAL_PREFIX_OVERWRITTEN`).

### Stack (`R10` ascending word stack)
```assembly
init_stack                   ; r10 = gsu_stack_ram ($200 bytes in GSURAM)
gsu_stack_push r1            ; stw (r10); inc r10; inc r10
gsu_stack_pop r1             ; dec r10; dec r10; to r1; ldw (r10)
gsu_stack_peek r1            ; read top without modifying r10
gsu_stack_alloc_bytes 8      ; with r10; adds 8
gsu_stack_free_bytes 8       ; with r10; sub 8
gsu_stack_alloc vector3, r1  ; allocate struct on stack, pointer in r1
gsu_stack_free vector3, r1   ; free struct from stack
```

### Hardware Loops & Instruction Cache
```assembly
for 10                       ; backs up r12/r13 (+4B on R10), runs 10 iterations
    ...
endfor                       ; loop; nop; restoreloop

forR countRegister           ; dynamic loop count
    ...
endfor
```
Keep pushes/pops balanced inside `for ... endfor` so `restoreloop` pops intact `R13`/`R12`. For hot leaf loops (> 20 iterations, < 512 B), place `cache; move r13, r15` once before the loop body — never inside loops or helper subroutines.

### Signed Conditionals (`control.i`)
```assembly
if_lt r1, #10, bra skip_render
nop
```
Available forms: `if_lt`, `if_gt`, `if_eq`, `if_lte`. Remember macro and spill expansion can push relative branches past `[-128..127]` bytes — use `iwt r15, #target; nop` for long jumps and run `sfx_audit_diagnostics` before building.

---

## 4. `retro-superfx_lsp` Tools for X-GSU

Invoke via `call_mcp_tool` (or `./tools/mcp-cli.py lsp <tool> '<json>'` in `/swarm` workers):
- `sfx_audit_diagnostics` (`{"path": "..."}` or `{"code": "..."}`): block balance, `BRANCH_RANGE_RISK`, `MERGE`, 8-NOP settling, modal prefix clobbers, stack `Δ_SP == 0`, word alignment.
- `sfx_expand_macro` (`{"code": "..."}`): expand DSL macros to raw GSU ops.
- `sfx_analyze_registers` (`{"code": "..."}`): inspect live ranges, interference, and register pressure.
- `sfx_lookup_symbol` / `sfx_find_references`: definitions (supports batch `symbols: [...]`, `contextLines`, `outline: true`) and semantic usages.

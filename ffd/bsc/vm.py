"""Reference interpreter for the battle-script frame loop (``BattleScriptExec``).

This is an *executable specification*, not a game engine: it reproduces the
control flow, frame bookkeeping, flag/value semantics, comparisons,
arithmetic and weighted random choice of the original, and forwards every
battle-side effect to a :class:`BscHost`.  Its behaviour on the pure subset is
differentially tested against the original ARM64 routine (see
``tests/test_bsc.py`` and ``tools/bsc_oracle.py``).

Frame model (BattleClass+0x81c0 = stack top; frames of 0x2c bytes @+0x81cc)::

    bank, mode, priority, owner, selected, pc, cur_op, attacker, target,
    preset_target_mode(+0x24, -1), preset_target(+0x28, -1)

``BattleScriptExec`` runs only the TOP frame, and only if its priority is
>= BattleClass+0x8130 (the scheduler lowers +0x8130 to the minimum live
priority each pass).  Return value 1 = "script is waiting / an action was
queued"; 0 = nothing more to do this pass (frame ended, returned, or absent).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from .disasm import decode_instruction, Instruction

MASK32 = 0xFFFFFFFF


def s32(v: int) -> int:
    v &= MASK32
    return v - (1 << 32) if v & 0x80000000 else v


def c_div(a: int, b: int) -> int:
    """ARM64 ``sdiv`` (truncates toward zero; INT_MIN / -1 = INT_MIN)."""
    if b == 0:
        return 0
    q = abs(a) // abs(b)
    return s32(q if (a < 0) == (b < 0) else -q)


def calc(op: int, dst: int, src: int) -> int:
    """0x08 CALC — engine arithmetic on 32-bit ints (``BattleScriptExec`` case 8)."""
    if op == 1:
        return s32(src + dst)
    if op == 2:
        return s32(dst - src)
    if op == 3:
        return s32(src * dst)
    if op == 4:
        return c_div(dst, src) if src else 0
    if op == 5:
        return s32(dst - c_div(dst, src) * src) if src else 0
    if op == 6:
        return min(dst, src)
    if op == 7:
        return max(dst, src)
    if op == 8:
        return s32(abs(src))          # MATH_ABS(INT_MIN) wraps to INT_MIN
    if op == 0:
        return src                    # assignment
    return dst                        # >8: value written back unchanged (ARM-verified)


def compare(cmp: int, a: int, b: int) -> bool:
    return {0: a == b, 1: a != b, 2: a < b, 3: a <= b, 4: a > b, 5: a >= b}.get(cmp, False)


def weighted_choice(choices, rand) -> Optional[tuple]:
    """0x65 ACTION_RANDOM selection, bias included.

    ``r = Rand(sum(weights))`` (``GameClass::Rand`` = ``(rand() & 0x7fffffff) % n``,
    0 for n == 0); walk the entries subtracting each weight and pick the first
    entry where the remainder drops **below 1**.  So entry k is chosen for
    ``r <= cumsum[k]`` — the first entry gets one extra slot and the last one
    fewer.  If no entry qualifies the engine uses (type -1, id -1).
    """
    total = sum(w for w, _, _ in choices)
    r = rand(total)
    for w, t, i in choices:
        r -= w
        if r < 1:
            return (t, i)
    return (-1, -1)


@dataclass
class Frame:
    bank: int = 0
    mode: int = 100
    priority: int = 0
    owner: int = -1
    selected: int = -1
    pc: int = 0
    cur_op: int = 0xFF
    attacker: int = -1
    target: int = -1
    preset_mode: int = -1
    preset_target: int = -1


class BscHost:
    """Battle-side services. Override what a scenario needs."""

    def get_flag(self, frame: Frame, bank: int, key: int) -> bool: return False
    def set_flag(self, frame: Frame, bank: int, key: int, value: bool) -> None: pass
    def get_value(self, frame: Frame, bank: int, key: int) -> int:
        return key if bank == 0 else 0
    def set_value(self, frame: Frame, bank: int, key: int, value: int) -> None: pass
    def get_status(self, frame: Frame, field: int) -> int: return 0
    def clear_status(self, frame: Frame, field: int, mask: int) -> None: pass
    def search(self, frame: Frame, kind: int, ident: int) -> Optional[int]: return None
    def actor_active(self, index: int) -> bool: return True
    def var(self, key: int) -> int: return self.get_value(None, 3, key)
    def rand(self, n: int) -> int: return 0
    def hit_by(self, frame: Frame, kind: int, ident: int) -> bool: return False
    def learned(self, frame: Frame, kind: int, ident: int) -> bool: return False
    def set_action(self, frame: Frame, type_: int, ident: int) -> bool: return False
    def effect(self, frame: Frame, ins: Instruction) -> Optional[str]:
        """Any other instruction. Return 'yield' to suspend, else None."""
        return None


YIELD_OPS = {0x02, 0x0E, 0x11, 0x1A, 0x1C, 0x3C, 0x52, 0xF5, 0xF6}
RETURN_OPS = {0xF0, 0xF1, 0xF2, 0xFD}


@dataclass
class BscVM:
    buf: bytes
    host: BscHost
    frames: List[Frame] = field(default_factory=list)   # index = stack slot (0..31)
    top: int = -1
    min_priority: int = 0
    trace: List[Instruction] = field(default_factory=list)
    max_steps: int = 100000

    def push(self, frame: Frame) -> None:
        if self.top >= 0x1F:
            raise RuntimeError("battle-script stack full (32 frames)")
        self.top += 1
        if len(self.frames) <= self.top:
            self.frames.append(frame)
        else:
            self.frames[self.top] = frame

    def exec(self) -> int:
        """One ``BattleScriptExec`` call. Returns 1 (waiting) or 0."""
        if self.top < 0:
            return 0
        fr = self.frames[self.top]
        if fr.priority < self.min_priority:
            return 0
        pc = fr.pc
        if pc == 0:
            return 0
        steps = 0
        while True:
            steps += 1
            if steps > self.max_steps:
                raise RuntimeError("runaway battle script")
            ins = decode_instruction(self.buf, pc)
            self.trace.append(ins)
            fr.cur_op = ins.op
            nxt = ins.next_pc
            h = self.host
            n = ins.name
            if ins.flow == "end":
                if ins.op == 0x68:
                    h.effect(fr, ins)                     # SetCommand
                elif ins.op in (0xFE, 0xFF):
                    h.effect(fr, ins)                     # ATB re-init / death handling
                self.top -= 1
                return 0
            if ins.op in RETURN_OPS:
                h.effect(fr, ins)
                fr.pc = nxt
                return 0
            if ins.op == 0x01:
                pc = ins.target
                continue
            if ins.op == 0x09:
                cond = self._condition(fr, ins)
                pc = nxt if cond else ins.target
                continue
            if ins.op == 0x07:
                a = ins.args
                cur = h.get_flag(fr, a["bank"], a["key"])
                new = {0: True, 1: False, 2: not cur}.get(a["mode"], cur)
                h.set_flag(fr, a["bank"], a["key"], new)
            elif ins.op == 0x08:
                a = ins.args
                dst = s32(h.get_value(fr, a["dst_bank"], a["dst_key"]))
                src = s32(h.get_value(fr, a["src_bank"], a["src_key"]))
                h.set_value(fr, a["dst_bank"], a["dst_key"], calc(a["calc"], dst, src))
            elif ins.op == 0x0B:
                a = ins.args
                ident = h.var(a["id"]) if a["indirect"] else a["id"]
                idx = h.search(fr, a["kind"], ident)
                fr.selected = -1 if idx is None else idx
            elif ins.op == 0x1E:
                a = ins.args
                ident = h.var(a["id"]) if a["indirect"] else a["id"]
                idx = h.search(fr, a["kind"], ident)
                if idx is not None:
                    if a["which"]:
                        fr.target = idx
                    else:
                        fr.attacker = idx
            elif ins.op in (0x64, 0x65):
                if ins.op == 0x64:
                    t, i = ins.args["type"], ins.args["id"]
                else:
                    if ins.args["n"] == 0:
                        pc = nxt
                        continue
                    t, i = weighted_choice(ins.args["choices"], h.rand)
                if h.set_action(fr, t, i):
                    fr.pc = nxt
                    return 1
            else:
                r = h.effect(fr, ins)
                if ins.op in YIELD_OPS or r == "yield" or (ins.op == 0x35 and r == "yield"):
                    fr.pc = nxt
                    return 1
            pc = nxt
            if pc == 0:
                fr.pc = 0
                return 0

    def _condition(self, fr: Frame, ins: Instruction) -> bool:
        a, h = ins.args, self.host
        sub = a["sub"]
        if sub == 0:
            v = h.get_flag(fr, a["bank"], a["key"])
            if a["clear"]:
                h.set_flag(fr, a["bank"], a["key"], False)
            return bool(v) != bool(a["invert"])
        if sub == 1:
            x = s32(h.get_value(fr, a["a_bank"], a["a_key"]))
            y = s32(h.get_value(fr, a["b_bank"], a["b_key"]))
            return compare(a["cmp"], x, y)
        if sub == 2:
            st = h.get_status(fr, a["field"]) & MASK32
            m = a["mask"] & MASK32
            mode = a["mode"]
            if mode == 0:
                res = (m & ~st & MASK32) == 0
            elif mode == 1:
                res = (st & m) != 0
            elif mode == 2:
                res = (st & m) == 0
            else:
                res = False
            if a["clear"]:
                h.clear_status(fr, a["field"], m)
            return res
        if sub == 3:
            return h.hit_by(fr, a["kind"], a["id"])
        if sub == 4:
            ident = h.var(a["id"]) if a["indirect"] else a["id"]
            idx = h.search(fr, a["kind"], ident)
            return idx is not None and h.actor_active(idx)
        if sub == 5:
            return h.learned(fr, a["kind"], a["id"])
        return False

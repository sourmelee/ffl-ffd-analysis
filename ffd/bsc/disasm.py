"""Battle-script instruction decoder, reachability walker and text listing."""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from .container import BscFile, BscRecord, ENTRY_NAMES
from .opcodes import (
    OPCODES, IF_SUBOPS, IF_DEFAULT, ATTACK_HEADER, ATTACK_SUBOPS, ATTACK_DEFAULT,
    SEARCH_KINDS, SELECTORS, TARGET_MODES, VALUE_BANKS, FLAG_BANKS, STATUS_FIELDS,
    CMP_OPS, CALC_OPS, PARAMS, OTHER_VALUES, FLAG_NAMES, OpSpec,
)

_SIZES = {"u8": 1, "s16": 2, "s32": 4, "rel": 2}


@dataclass
class Instruction:
    pc: int
    op: int
    name: str
    length: int
    args: Dict[str, int]
    flow: str
    target: Optional[int] = None      # branch target (absolute) for jump/cond
    raw: bytes = b""

    @property
    def next_pc(self) -> int:
        return self.pc + self.length


def _read(buf: bytes, p: int, t: str) -> int:
    if t == "u8":
        return buf[p]
    if t in ("s16", "rel"):
        return struct.unpack_from(">h", buf, p)[0]
    if t == "s32":
        return struct.unpack_from(">i", buf, p)[0]
    raise ValueError(t)


def _decode_fields(buf: bytes, p: int, fields) -> Tuple[Dict[str, int], int, Optional[int]]:
    args, rel_pos = {}, None
    for name, t in fields:
        if t == "rel":
            rel_pos = p
        args[name] = _read(buf, p, t)
        p += _SIZES[t]
    return args, p, rel_pos


def decode_instruction(buf: bytes, pc: int) -> Instruction:
    """Decode one instruction exactly as ``BattleScriptExec`` consumes it."""
    op = buf[pc]
    if op == 0x09:
        sub = buf[pc + 1]
        spec = IF_SUBOPS.get(sub, IF_DEFAULT)
        args, end, rel_pos = _decode_fields(buf, pc + 2, spec.operands)
        args = {"sub": sub, **args}
        target = rel_pos + args["rel"]
        return Instruction(pc, op, spec.name, end - pc, args, "cond", target, buf[pc:end])
    if op == 0x65:
        n = buf[pc + 1]
        choices = []
        for k in range(n):
            q = pc + 2 + 4 * k
            choices.append((buf[q], buf[q + 1], struct.unpack_from(">h", buf, q + 2)[0]))
        end = pc + 2 + 4 * n
        return Instruction(pc, op, "ACTION_RANDOM", end - pc, {"n": n, "choices": choices},
                           "action", None, buf[pc:end])
    if op == 0x6E:
        hdr, p, _ = _decode_fields(buf, pc + 1, ATTACK_HEADER)
        spec = ATTACK_SUBOPS.get(hdr["sub"], ATTACK_DEFAULT)
        args, end, _ = _decode_fields(buf, p, spec.operands)
        return Instruction(pc, op, spec.name, end - pc, {**hdr, **args}, "next", None, buf[pc:end])
    spec = OPCODES.get(op)
    if spec is None:
        return Instruction(pc, op, f"END_{op:02X}", 1, {}, "end", None, buf[pc:pc + 1])
    args, end, rel_pos = _decode_fields(buf, pc + 1, spec.operands)
    target = rel_pos + args["rel"] if rel_pos is not None else None
    return Instruction(pc, op, spec.name, end - pc, args, spec.flow, target, buf[pc:end])


def iter_reachable(buf: bytes, entries: Iterable[int], lo: int = 0,
                   hi: Optional[int] = None) -> Dict[int, Instruction]:
    """Recursive-descent walk from ``entries``; returns pc -> Instruction.

    Stops a path at END-class instructions and at JMP. Branch targets outside
    ``[lo, hi)`` are recorded (as the ``target``) but not followed — in retail
    data they only occur as jumps to the byte right after the record, which is
    the next record's first header byte (0x00/0xFF) and therefore also END.
    """
    hi = len(buf) if hi is None else hi
    out: Dict[int, Instruction] = {}
    work = list(entries)
    while work:
        pc = work.pop()
        while lo <= pc < hi and pc not in out:
            ins = decode_instruction(buf, pc)
            out[pc] = ins
            if ins.target is not None:
                work.append(ins.target)
            if ins.flow in ("end", "jump"):
                break
            pc = ins.next_pc
    return out


def disassemble_script(bsc: BscFile, bank: int, script_id: int):
    """Return (record, entries{name: pc}, instructions{pc: Instruction})."""
    rec = bsc.record(bank, script_id)
    if rec is None:
        return None, {}, {}
    entries = rec.entries()
    ins = iter_reachable(bsc.data, entries.values(), rec.offset + 8, rec.end)
    return rec, entries, ins


# ---------------------------------------------------------------- rendering ---

Namer = Callable[[str, int], Optional[str]]


def _val(bank: int, key: int) -> str:
    if bank == 0:
        return str(key)
    if bank == 2:
        return f"param[{PARAMS.get(key, key)}]"
    if bank == 4:
        item = key >> 16
        field_ = key & 0xFFFF
        who = "cur_item" if item == 0x1000 else f"item{item}"
        return f"{who}.{'count' if field_ == 0 else 'f38' if field_ == 1 else field_}"
    if bank == 5:
        return f"rand({key >> 16}..{key & 0xFFFF})"
    if bank == 6:
        return f"other[{OTHER_VALUES.get(key, key)}]"
    return f"{VALUE_BANKS.get(bank, f'bank{bank}')}[{key}]"


def _s8(v: int) -> int:
    return v - 256 if v >= 128 else v


def _flag(bank: int, key: int) -> str:
    if bank in (1, 5):
        k = key & 0xFFFF
        if (bank, k) in FLAG_NAMES:
            return FLAG_NAMES[(bank, k)]
        return f"{FLAG_BANKS[bank]}[0x{k:04x}]"
    return f"{FLAG_BANKS.get(bank, f'fbank{bank}')}[{key}]"


def _search(kind: int, ind: int, ident: int) -> str:
    idtxt = f"var[{ident}]" if ind else str(ident)
    return f"{SEARCH_KINDS.get(kind, f'kind{kind}')}({idtxt})"


def render(ins: Instruction, namer: Optional[Namer] = None) -> str:
    a, n = ins.args, ins.name
    nm = namer or (lambda kind, i: None)

    def named(kind, i):
        s = nm(kind, i)
        return f"{i}<{s}>" if s else str(i)

    if n == "JMP":
        return f"JMP {ins.target:#x}"
    if n == "IF_FLAG":
        neg = "!" if a["invert"] else ""
        clr = " (clear)" if a["clear"] else ""
        return f"IF {neg}{_flag(a['bank'], a['key'])}{clr} ELSE {ins.target:#x}"
    if n == "IF_CMP":
        return (f"IF {_val(a['a_bank'], a['a_key'])} {CMP_OPS.get(a['cmp'], '?false?')} "
                f"{_val(a['b_bank'], a['b_key'])} ELSE {ins.target:#x}")
    if n == "IF_STATUS":
        mode = {0: "all", 1: "any", 2: "none"}.get(a["mode"], "false")
        return (f"IF {STATUS_FIELDS.get(a['field'], a['field'])} {mode}(0x{a['mask'] & 0xffffffff:x})"
                f"{' (clear)' if a['clear'] else ''} ELSE {ins.target:#x}")
    if n == "IF_HIT_BY":
        kind = {0: "command", 1: "effect", 2: "item_effect"}.get(a["kind"], a["kind"])
        what = {0: "ability", 1: "magic", 2: "magic"}.get(a["kind"])
        idtxt = named(what, a["id"]) if what else a["id"]
        return f"IF hit_by.{kind} == {idtxt} ELSE {ins.target:#x}"
    if n == "IF_EXISTS":
        return f"IF exists {_search(a['kind'], a['indirect'], a['id'])} ELSE {ins.target:#x}"
    if n == "IF_LEARNED":
        return f"IF learned {'magic' if a['kind'] else 'ability'} {a['id']} ELSE {ins.target:#x}"
    if n == "IF_FALSE":
        return f"IF false(sub {a['sub']}) ELSE {ins.target:#x}"
    if n == "CALC":
        dst = _val(a["dst_bank"], a["dst_key"])
        src = _val(a["src_bank"], a["src_key"])
        c = a["calc"]
        if c == 8:
            return f"{dst} = abs({src})"
        return f"{dst} {CALC_OPS.get(c, '=')} {src}"
    if n == "FLAG":
        return f"{_flag(a['bank'], a['key'])} = {({0: 'on', 1: 'off', 2: 'toggle'}).get(a['mode'], 'keep')}"
    if n == "TARGET":
        return f"TARGET {TARGET_MODES.get(a['mode'], a['mode'])}"
    if n in ("SELECT",):
        return f"SELECT {_search(a['kind'], a['indirect'], a['id'])}"
    if n == "SET_ROLE":
        role = "target" if a["which"] else "attacker"
        return f"SET_ROLE {role} = {_search(a['kind'], a['indirect'], a['id'])}"
    if n == "ACTION":
        t = a["type"]
        kind = {0: "ability", 1: "magic", 2: "item", 3: "none"}.get(t, f"type{t}")
        return f"ACTION {kind} {named(kind, a['id'])}"
    if n == "ACTION_RANDOM":
        parts = []
        for w, t, i in a["choices"]:
            kind = {0: "ability", 1: "magic", 2: "item", 3: "none"}.get(t, f"type{t}")
            parts.append(f"{w}:{kind} {named(kind, i)}")
        return "ACTION_RANDOM { " + ", ".join(parts) + " }"
    if n in ("MSG", "BOTTOM_MSG"):
        txt = nm("msg", a["msg"])
        txt = f' "{txt}"' if txt else ""
        return f"{n} {a['msg']}{txt}" + (" hold" if a.get("hold") else "")
    if n.startswith("ATK_"):
        pw = f"var[{a['power']}]" if a["indirect"] == 1 else f"{a['power']}%"
        extra = {k: v for k, v in a.items() if k not in ("sub", "indirect", "power")}
        if n == "ATK_FORMULA":
            if a['stat'] not in (0, 1):
                return f"{n} stat={a['stat']} (no effect)"
            return (f"{n} {'heal' if a['flag'] else 'damage'} {'MP' if a['stat'] else 'HP'} = "
                    f"{_val(a['src_bank'], a['src_key'])} * {pw} "
                    f"spread[{_s8(a['spread_lo'])}%..{_s8(a['spread_hi'])}%]"
                    f"{' per-target' if a['p3'] else ''}")
        if n == "ATK_CAST":
            extra["magic"] = named("magic", a["magic"])
        if n in ("ATK_MAGIC", "ATK_MAGIC_MND"):
            if a.get("ind2") == 1:
                extra["base"] = f"var[{a['base']}]"
            extra.pop("ind2", None)
        return f"{n} power={pw} " + " ".join(f"{k}={v}" for k, v in extra.items())
    if n in ("SHOW", "HIDE", "PAL_RESET", "EVENT_START_ON", "EVENT_START_REVIVE",
             "EVENT_START_OFF"):
        return f"{n} {SELECTORS.get(a['who'], 'all_actors')}"
    if n == "STATUS_BITS":
        return (f"{STATUS_FIELDS.get(a['field'], a['field'])} "
                f"{'|=' if a['mode'] == 0 else '&= ~' if a['mode'] == 1 else '?'} 0x{a['mask'] & 0xffffffff:x}")
    if n == "POWER":
        return f"POWER {'var[' + str(a['percent']) + ']' if a['indirect'] == 1 else str(a['percent']) + '%'}"
    if n == "JOIN_PARTY":
        return f"JOIN_PARTY {named('chara', a['chara'])}"
    if n == "ENEMY_MODEL":
        return f"ENEMY_MODEL mon{a['model']}_{a['variant']} flag={a['flag']}"
    if not a:
        return n
    return n + " " + " ".join(f"{k}={v}" for k, v in a.items())


def _ranges(ids):
    out, run = [], []
    for i in sorted(ids):
        if run and i == run[-1] + 1:
            run.append(i)
        else:
            if run:
                out.append(f"{run[0]}-{run[-1]}" if len(run) > 1 else str(run[0]))
            run = [i]
    if run:
        out.append(f"{run[0]}-{run[-1]}" if len(run) > 1 else str(run[0]))
    return ", ".join(out)


def format_script(bsc: BscFile, bank: int, script_id: int,
                  namer: Optional[Namer] = None, show_bytes: bool = True) -> str:
    rec, entries, ins = disassemble_script(bsc, bank, script_id)
    if rec is None:
        return f"; bank {bank} script {script_id}: <empty slot>"
    owner = "" if rec.script_id == script_id else f" -> record of script {rec.script_id}"
    lines = [f"; bank {bank} script {script_id}{owner} @ {rec.offset:#x}..{rec.end:#x}"
             + (f"  (empty slots aliasing it: {_ranges(rec.shared_ids)})" if rec.shared_ids else "")]
    hooks = ", ".join(f"{ENTRY_NAMES[m]}={'-' if h < 0 else hex(rec.offset + 2 * m + h)}"
                      for m, h in enumerate(rec.hooks))
    lines.append(f"; hooks: {hooks}; main={rec.offset + 8:#x}")
    labels = {pc: name for name, pc in entries.items()}
    targets = {i.target for i in ins.values() if i.target is not None}
    for pc in sorted(ins):
        if pc in labels:
            lines.append(f"{labels[pc]}:")
        elif pc in targets:
            lines.append(f"L_{pc:x}:")
        i = ins[pc]
        b = i.raw.hex() if show_bytes else ""
        lines.append(f"  {pc:06x}  {b:<30} {render(i, namer)}")
    unreached = rec.end - (rec.offset + 8) - sum(i.length for i in ins.values())
    if unreached:
        lines.append(f"; {unreached} byte(s) not reached from any entry")
    return "\n".join(lines)

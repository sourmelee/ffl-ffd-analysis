"""Field-level operand layouts for Android event commands (machine-readable spec).

:data:`~ffd.events.opcodes.EVENT_SCRIPT_OPCODES` names every opcode and gives
an *advisory* ``fmt``; this module is the authoritative, byte-exact
description consumed by editors (FFArchitect) and runtimes (FFSeraph).

Each Android event command is one length-prefixed packet (opcode byte plus
operands), so a layout is chosen by **opcode, packet length and optional
mode-byte conditions** (:class:`Variant`). Every byte after the opcode must
belong to exactly one field, or to bit fields that together name the whole
byte (:func:`check_variant`). Field roles:

* ``value``    an operand value (editable within ``minimum``/``maximum``/``choices``);
* ``mode``     a byte that selects the layout or meaning of other bytes;
* ``indirect`` a flag byte: non-zero makes the field it ``controls`` a
               work-variable index (bank 2) instead of a literal;
* ``block``    a block index inside the same event (control flow);
* ``unread``   a byte the native handler never reads (padding).

Evidence follows the project labels: ``corpus`` (every retail packet of the
variant has this length and decodes; all bytes named), ``decompile`` (the
``FieldClass::MoveScript`` handler was read), ``arm`` (the handler was run
under emulation). Coverage work for FFArchitect, started 2026-12-08: tier A
holds the operand-less commands.
"""
from __future__ import annotations

from dataclasses import dataclass, field

ROLES = ("value", "mode", "indirect", "block", "unread")
EVIDENCE = ("corpus", "decompile", "arm")


@dataclass(frozen=True)
class OperandField:
    name: str
    offset: int                     # byte offset in the packet (opcode = 0)
    size: int                       # 1, 2 or 4 bytes, big-endian
    role: str = "value"
    signed: bool = False
    minimum: int | None = None
    maximum: int | None = None
    choices: tuple = ()             # ((value, label), ...)
    bit_mask: int = 0               # non-zero: a one-byte bit field
    reference: str = ""             # e.g. "message", "map_name", "bgm", "item", "block"
    controls: str = ""              # role "indirect": name of the field it switches

    def read(self, packet: bytes) -> int:
        raw = packet[self.offset:self.offset + self.size]
        value = int.from_bytes(raw, "big", signed=self.signed)
        if self.bit_mask:
            return (value & self.bit_mask) >> ((self.bit_mask & -self.bit_mask).bit_length() - 1)
        return value


@dataclass(frozen=True)
class Variant:
    length: int
    fields: tuple = ()
    when: tuple = ()                # ((offset, value), ...) that must all hold
    evidence: tuple = ("corpus",)
    citation: str = ""
    note: str = ""

    def matches(self, packet: bytes) -> bool:
        return len(packet) == self.length and all(packet[o] == v for o, v in self.when)


@dataclass(frozen=True)
class OpcodeLayout:
    opcode: int
    name: str
    variants: tuple = field(default_factory=tuple)


def _no_operands(opcode, name, citation, note=""):
    return OpcodeLayout(opcode, name, (Variant(1, (), (), ("corpus", "decompile"), citation, note),))


# ---- Tier A: commands with no operand bytes (every retail packet is 1 byte) ----
LAYOUTS: dict[int, OpcodeLayout] = {layout.opcode: layout for layout in (
    _no_operands(0x57, "ScriptEnd", "MoveScript case 0x57; FFSeraph field_runtime case 0x57",
                 "Ends the event script."),
    _no_operands(0x69, "WaitEntityAction", "MoveScript case 0x69 (ctx mode 0x12, events.md)",
                 "Waits until the event's actor action ends; the advisory fmt 'B' was wrong: "
                 "no operand is read and all 6,366 retail packets are 1 byte."),
    _no_operands(0x31, "ResetMessageMode", "MoveScript case 0x31"),
    _no_operands(0x38, "PlaySEDefault", "MoveScript case 0x38; FFSeraph requests SE 0"),
    _no_operands(0x37, "StopBGM", "MoveScript case 0x37"),
    _no_operands(0x42, "ChangeViewMode", "MoveScript case 0x42"),
    _no_operands(0xAA, "OpenSpecialMenu", "MoveScript case 0xaa"),
    _no_operands(0x54, "WaitBattle", "MoveScript case 0x54"),
    _no_operands(0x51, "OpenItemBag", "MoveScript case 0x51; FFOracle modes.py 0x30005 StartSaveScene"),
    _no_operands(0x6F, "MergePartyData", "MoveScript case 0x6f"),
)}


def check_variant(variant: Variant) -> None:
    """Raise ValueError unless every operand byte is named exactly once."""
    if variant.length < 1:
        raise ValueError("Packet length must include the opcode")
    owners: dict[int, list] = {}
    for f in variant.fields:
        if f.role not in ROLES:
            raise ValueError(f"{f.name}: unknown role {f.role}")
        if f.size not in (1, 2, 4) or f.offset < 1 or f.offset + f.size > variant.length:
            raise ValueError(f"{f.name}: outside the packet")
        if f.bit_mask and f.size != 1:
            raise ValueError(f"{f.name}: bit fields are one byte")
        for i in range(f.offset, f.offset + f.size):
            owners.setdefault(i, []).append(f)
    for i in range(1, variant.length):
        fields = owners.get(i, [])
        if not fields:
            raise ValueError(f"byte {i} is not named")
        if len(fields) > 1:
            masks = [f.bit_mask for f in fields]
            if 0 in masks or any(a & b for j, a in enumerate(masks) for b in masks[j + 1:]):
                raise ValueError(f"byte {i} is claimed by overlapping fields")
            if sum(masks) != 0xFF:
                raise ValueError(f"byte {i}: bit fields leave bits unnamed")
    for f in variant.fields:
        if f.role == "indirect" and f.controls not in {g.name for g in variant.fields}:
            raise ValueError(f"{f.name}: controls an unknown field")
    for offset, _value in variant.when:
        if not 1 <= offset < variant.length:
            raise ValueError("Condition outside the packet")
    if not set(variant.evidence) <= set(EVIDENCE):
        raise ValueError("Unknown evidence label")


def layout_for(packet: bytes) -> Variant | None:
    """The variant describing ``packet`` byte for byte, or None."""
    if not packet:
        return None
    layout = LAYOUTS.get(packet[0])
    if layout is None:
        return None
    return next((v for v in layout.variants if v.matches(packet)), None)


def described(packet: bytes) -> bool:
    return layout_for(packet) is not None

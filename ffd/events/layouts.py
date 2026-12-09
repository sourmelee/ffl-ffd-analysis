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
* ``indirect`` a flag: when set, the field it ``controls`` is a bank-2
               work-variable index (FieldClass+0xe9ac + 4·n) instead of a
               literal. A bit field is set when its bit is 1; a whole byte
               is set when it is non-zero;
* ``count``    the number of repeated items that follow (:class:`Repeat`);
* ``block``    a block index inside the same event (control flow);
* ``unread``   a byte the native handler never loads (padding);
* ``ignored``  a byte the handler loads but that changes nothing (``tools/layout_oracle.py``).

Evidence follows the project labels: ``corpus`` (every retail packet of the
variant has this length and decodes; all bytes named), ``decompile`` (the
``FieldClass::MoveScript`` handler was read), ``arm`` (the handler was run
under emulation). Byte roles of every variant are checked under emulation by
``tools/layout_oracle.py`` (2026-12-08: 98/98 variants on 1.1.9 and 1.2.0):
``unread`` bytes are never loaded, ``unread``/``ignored`` bytes and bits change
nothing, and every other named field is loaded. Every retail event packet of
both releases matches a variant (FFArchitect's retail suite).
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

ROLES = ("value", "mode", "indirect", "block", "unread", "ignored", "count")
#: Bank-2 work variables an indirect operand can name (events.md "Variables").
INDIRECT_VARIABLES = 32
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
class Repeat:
    """Items after a fixed head: ``packet[count_offset]`` items of ``size`` bytes.

    Item field offsets are relative to the item start. ``maximum`` is the
    largest count the native handler stores safely (editing bound only).
    """
    count_offset: int
    size: int
    fields: tuple
    maximum: int | None = None


@dataclass(frozen=True)
class Optional:
    """Bytes after the head, present in bit order when their bit of ``selector`` is set.

    ``fields`` = ((bit, OperandField at offset 0), ...) in ascending bit order.
    """
    selector: int                    # packet offset of the presence byte
    fields: tuple


@dataclass(frozen=True)
class Variant:
    length: int                     # whole packet, or the head before repeated items
    fields: tuple = ()
    when: tuple = ()                # ((offset, value), ...) that must all hold
    evidence: tuple = ("corpus",)
    citation: str = ""
    note: str = ""
    repeat: Repeat | None = None
    optional: Optional | None = None

    def _present(self, packet: bytes):
        return [f for bit, f in self.optional.fields if packet[self.optional.selector] >> bit & 1]

    def matches(self, packet: bytes) -> bool:
        if self.optional is not None:
            if len(packet) <= self.optional.selector:
                return False
            size = self.length + sum(f.size for f in self._present(packet))
        elif self.repeat is None:
            size = self.length
        else:
            if len(packet) <= self.repeat.count_offset:
                return False
            size = self.length + packet[self.repeat.count_offset] * self.repeat.size
        return len(packet) == size and all(packet[o] == v for o, v in self.when)

    def fields_for(self, packet: bytes) -> tuple:
        """Head fields plus repeated or optional item fields at absolute offsets."""
        if self.optional is not None:
            items, at = [], self.length
            for f in self._present(packet):
                items.append(replace(f, offset=at))
                at += f.size
            return self.fields + tuple(items)
        if self.repeat is None:
            return self.fields
        items = []
        for i in range(packet[self.repeat.count_offset]):
            start = self.length + i * self.repeat.size
            items.extend(replace(f, name=f"{f.name} {i + 1}", offset=start + f.offset)
                         for f in self.repeat.fields)
        return self.fields + tuple(items)


@dataclass(frozen=True)
class OpcodeLayout:
    opcode: int
    name: str
    variants: tuple = field(default_factory=tuple)


def _no_operands(opcode, name, citation, note=""):
    return OpcodeLayout(opcode, name, (Variant(1, (), (), ("corpus", "decompile"), citation, note),))


def _indirect_bits(offset, names):
    """A mask byte whose bit i makes operand ``names[i]`` a bank-2 variable; other bits unread."""
    fields = [OperandField(f"{name} indirect", offset, 1, "indirect", bit_mask=1 << i, controls=name)
              for i, name in enumerate(names)]
    rest = 0xFF & ~((1 << len(names)) - 1)
    if rest:
        fields.append(OperandField("Unused indirect bits", offset, 1, "unread", bit_mask=rest))
    return tuple(fields)


_CALC = ((0, "Set"), (1, "Add"), (2, "Subtract"), (3, "Multiply"), (4, "Divide"), (5, "Modulo"),
         (6, "And"), (7, "Or"), (8, "Xor"))


#: FieldClass::s_PalatteModes (1.1.9 and 1.2.0) with Mobile's colour names (§9, MEDIUM).
PALETTE_MODES = ((0, "Original colours (-1)"), (1, "Greyscale (0)"), (2, "Tint (1)"),
                 (3, "Grey tint (2)"), (4, "Sepia (3)"), (5, "Negative (4)"), (6, "Solid colour (7)"))


def _effect_side(prefix, mode_offset, x_offset, actor):
    mode = OperandField(f"{prefix} mode", mode_offset, 1,
                        choices=((0, "Actor"), (1, "Map tile"), (2, "Screen"), (3, "Map pixel")))
    if actor:
        return (mode, OperandField(f"{prefix} actor", x_offset, 2, signed=True, reference="event"),
                OperandField(f"Unused {prefix.lower()} Y", x_offset + 2, 2, "ignored"))
    return (mode, OperandField(f"{prefix} X", x_offset, 2, signed=True),
            OperandField(f"{prefix} Y", x_offset + 2, 2, signed=True))


def _effect_variant(source_actor, target_actor):
    when = (((6, 0),) if source_actor else ()) + (((11, 0),) if target_actor else ())
    return Variant(17, (
        OperandField("Bank", 1, 1), OperandField("Entry", 2, 1), OperandField("Observe ID", 3, 1),
        OperandField("Draw order", 4, 1), OperandField("Variant", 5, 1),
        *_effect_side("Source", 6, 7, source_actor), *_effect_side("Target", 11, 12, target_actor),
        OperandField("Wait", 16, 1, bit_mask=0x01),
        OperandField("Release automatically", 16, 1, bit_mask=0x02),
        OperandField("Placement flags", 16, 1, "mode", bit_mask=0x0C),
        OperandField("Flag bits 4-7", 16, 1, bit_mask=0xF0)),
        when=when, evidence=("corpus", "decompile", "arm"),
        citation="MoveScript case 0x25 → AddEffect; flags = 0x10 << (source mode & 7)·4 | 0x20 << (target "
                 "mode & 7)·4 | byte 16 (effects.md §2.2, ARM)",
        note="A mode byte of 0 makes that side an actor (its X word is the event id, its Y word is read "
             "and ignored); otherwise both coordinates are offsets from the 640 × 384 design screen. "
             "Mode labels: 1 tile (flags 0x100/0x200), 2 screen (flags bit 12/13: no camera), other "
             "map pixels (MEDIUM for values ≥ 3). Placement bits 2-3 both clear make AddEffect drop "
             "every flag but 1 (wait). Wait only applies when AddEffect returns a record.")


_ARM = ("corpus", "decompile", "arm")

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
    _no_operands(0xAA, "OpenWorldMap", "MoveScript case 0xaa (mode 0x30007 → MenuInit(0x10), the World Map)"),
    _no_operands(0x54, "EndField", "MoveScript case 0x54 (mode 0x100000 → ModeEnd → SetWipe(1): TitleScene)"),
    _no_operands(0x51, "OpenItemBag", "MoveScript case 0x51; FFOracle modes.py 0x30005 StartSaveScene"),
    _no_operands(0x6F, "MergePartyData", "MoveScript case 0x6f"),
    # ---- Tier B: opcodes whose indirect forms FFArchitect refused (2026-12-08) ----
    OpcodeLayout(0x04, "SetReferenceFlag", (Variant(8, (
        OperandField("Bank indirect", 1, 1, "indirect", bit_mask=0x01, controls="Bank"),
        OperandField("Flag indirect", 1, 1, "indirect", bit_mask=0x02, controls="Flag"),
        OperandField("Control indirect", 1, 1, "indirect", bit_mask=0x04, controls="Control"),
        OperandField("Unused mask bits", 1, 1, "unread", bit_mask=0xF8),
        OperandField("Bank", 2, 2, signed=True, minimum=0, maximum=5, reference="flag_bank"),
        OperandField("Flag", 4, 2, signed=True, minimum=0, reference="flag"),
        OperandField("Control", 6, 2, signed=True,
                     choices=((0, "Clear"), (1, "Set"), (2, "Toggle")))),
        evidence=("corpus", "decompile", "arm"),
        citation="MoveScript case 4 → ReadScriptVariableParamsOfShort(p, 1, 3) → SetReferenceFlag; "
                 "ARM tools/field_oracle.py family vmop (every distinct retail op)",
        note="Other control values print a debug line and write nothing. Mask bits 3–7 are never "
             "tested (decompile)."),)),
    OpcodeLayout(0x07, "AddMoney", (Variant(6, (
        OperandField("Amount indirect", 1, 1, "indirect", controls="Amount"),
        OperandField("Amount", 2, 4, signed=True)),
        evidence=("corpus", "decompile", "arm"),
        citation="MoveScript case 7 (GetBuffToLong; a non-zero byte 1 reads bank 2) → GameClass::AddMoney; "
                 "ARM tools/field_oracle.py family op (every distinct retail op)"),)),
    OpcodeLayout(0x08, "AddItem", (Variant(6, (
        OperandField("Item indirect", 1, 1, "indirect", bit_mask=0x01, controls="Item"),
        OperandField("Count indirect", 1, 1, "indirect", bit_mask=0x02, controls="Count"),
        OperandField("Unused mask bits", 1, 1, "unread", bit_mask=0xFC),
        OperandField("Item", 2, 2, signed=True, reference="item"),
        OperandField("Count", 4, 2, signed=True)),
        evidence=("corpus", "decompile", "arm"),
        citation="MoveScript case 8 → ReadScriptVariableParamsOfShort(p, 1, 2) → GameClass::AddItem; "
                 "ARM tools/field_oracle.py family op (every distinct retail op)",
        note="Mask bits 2–7 are never tested (decompile)."),)),
    OpcodeLayout(0x35, "PlayBGM", (Variant(4, (
        OperandField("BGM indirect", 1, 1, "indirect", controls="BGM"),
        OperandField("BGM", 2, 2, signed=True, reference="bgm")),
        evidence=("corpus", "decompile", "arm"),
        citation="MoveScript case 0x35 (GetBuffToWord, sign-extended) → ReserveBGM when id < 100; "
                 "ARM tools/field_oracle.py family flow (every distinct retail op)",
        note="IDs of 100 or more do nothing."),)),
    OpcodeLayout(0x36, "PlaySE", (Variant(4, (
        OperandField("SE indirect", 1, 1, "indirect", controls="SE"),
        OperandField("SE", 2, 2, signed=True, reference="se")),
        evidence=("corpus", "decompile", "arm"),
        citation="MoveScript case 0x36 → SoundCtrlClass::ReserveSE; ARM tools/field_oracle.py family flow"),)),
    OpcodeLayout(0x75, "PlayJingle", (Variant(4, (
        OperandField("Jingle indirect", 1, 1, "indirect", controls="Jingle"),
        OperandField("Jingle", 2, 2, signed=True, reference="jingle")),
        evidence=("corpus", "decompile", "arm"),
        citation="MoveScript case 0x75 → SoundCtrlClass::ReserveJINGLE; ARM tools/field_oracle.py family flow"),)),
    OpcodeLayout(0x66, "CallEvent", (Variant(7, (
        OperandField("Byte 1", 1, 1, "unread"),
        OperandField("Event indirect", 2, 1, "indirect", bit_mask=0x01, controls="Event"),
        OperandField("Block indirect", 2, 1, "indirect", bit_mask=0x02, controls="Block"),
        OperandField("Unused mask bits", 2, 1, "unread", bit_mask=0xFC),
        OperandField("Event", 3, 2, signed=True, reference="event"),
        OperandField("Block", 5, 2, signed=True, minimum=0, reference="called_event_block")),
        evidence=("corpus", "decompile", "arm"),
        citation="MoveScript case 0x66 → ReadScriptVariableParamsOfShort(p, 2, 2), EventIDToIndex; "
                 "ARM tools/field_oracle.py family flow (every distinct retail op)",
        note="Byte 1 is 0 or 1 in retail (1.2.0: 2,008 / 7,418) and MoveScript never loads it "
             "(ARM tools/layout_oracle.py on 1.1.9 and 1.2.0; MoveEventScript reads only the opcode). Block "
             "indexes the called event's script, not this one."),)),
    OpcodeLayout(0x68, "StartEntityAction", (Variant(5, (
        OperandField("Actor", 1, 1, reference="event"),
        OperandField("Mode", 2, 1),
        OperandField("Start flags", 3, 1, bit_mask=0x03),
        OperandField("Actor indirect", 3, 1, "indirect", bit_mask=0x04, controls="Actor"),
        OperandField("Unused flag bits", 3, 1, "unread", bit_mask=0xF8),
        OperandField("Command count", 4, 1, "count", maximum=32)),
        evidence=("corpus", "decompile"),
        citation="MoveScript case 0x68 → GetCharaOfEventID, GetCharaCommands, "
                 "SetCharaEventActionStart(chara, frame, mode, (flags & 3) << 12, count)",
        note="Commands go to the actor's 32-entry buffer; the native copy is not bounded, so "
             "counts above 32 overrun it (retail maximum 32). Count 0 still starts the action. "
             "An unknown actor does nothing.",
        repeat=Repeat(4, 1, (OperandField("Command", 0, 1, reference="actor_command"),), maximum=32)),)),
    # ---- Tier D: actor commands (decompile + retail census, 2026-12-08) ----
    OpcodeLayout(0x20, "TeleportNPC", (Variant(9, (
        OperandField("Set layer", 1, 1, "mode", bit_mask=0x01),
        OperandField("Set X", 1, 1, "mode", bit_mask=0x02),
        OperandField("Set Y", 1, 1, "mode", bit_mask=0x04),
        OperandField("Set facing", 1, 1, "mode", bit_mask=0x08),
        OperandField("Set height", 1, 1, "mode", bit_mask=0x10),
        OperandField("Unused set bits", 1, 1, "unread", bit_mask=0xE0),
        OperandField("Actor indirect", 2, 1, "indirect", bit_mask=0x01, controls="Actor"),
        OperandField("Layer indirect", 2, 1, "indirect", bit_mask=0x02, controls="Layer"),
        OperandField("X indirect", 2, 1, "indirect", bit_mask=0x04, controls="X"),
        OperandField("Y indirect", 2, 1, "indirect", bit_mask=0x08, controls="Y"),
        OperandField("Facing indirect", 2, 1, "indirect", bit_mask=0x10, controls="Facing"),
        OperandField("Height indirect", 2, 1, "indirect", bit_mask=0x20, controls="Height"),
        OperandField("Unused indirect bits", 2, 1, "unread", bit_mask=0xC0),
        OperandField("Actor", 3, 1, reference="event"),
        OperandField("Layer", 4, 1),
        OperandField("X", 5, 1),
        OperandField("Y", 6, 1),
        OperandField("Facing", 7, 1, maximum=3),
        OperandField("Height", 8, 1)),
        evidence=("corpus", "decompile"),
        citation="MoveScript case 0x20 → GetCharaOfEventID, SetCharaPosition(chara, layer, x, y, facing)",
        note="A clear set bit keeps the actor's current value. X and Y are clamped to the map. "
             "Height only reaches the script work area: SetCharaPosition takes four values and "
             "resets the height to 0. An unknown actor is not checked (null dereference)."),)),
    OpcodeLayout(0x5A, "ChangeNPCSprite", (Variant(9, (
        OperandField("Source", 1, 1, "mode", choices=((0, "Operands"), (1, "Character record"),
                                                     (2, "Party slot"), (3, "Another actor"))),
        OperandField("Apply image word 0", 2, 1, "mode", bit_mask=0x01),
        OperandField("Apply image ID", 2, 1, "mode", bit_mask=0x02),
        OperandField("Apply image variant", 2, 1, "mode", bit_mask=0x04),
        OperandField("Apply animation type", 2, 1, "mode", bit_mask=0x08),
        OperandField("Unused apply bits", 2, 1, "unread", bit_mask=0xF0),
        OperandField("Actor indirect", 3, 1, "indirect", bit_mask=0x01, controls="Actor"),
        OperandField("Source value indirect", 3, 1, "indirect", bit_mask=0x02, controls="Source value"),
        OperandField("Image ID indirect", 3, 1, "indirect", bit_mask=0x04, controls="Image ID"),
        OperandField("Image variant indirect", 3, 1, "indirect", bit_mask=0x08, controls="Image variant"),
        OperandField("Animation type indirect", 3, 1, "indirect", bit_mask=0x10, controls="Animation type"),
        OperandField("Unused indirect bits", 3, 1, "unread", bit_mask=0xE0),
        OperandField("Actor", 4, 1, reference="event"),
        OperandField("Source value", 5, 1),
        OperandField("Image ID", 6, 1),
        OperandField("Image variant", 7, 1),
        OperandField("Animation type", 8, 1)),
        evidence=("corpus", "decompile"),
        citation="MoveScript case 0x5a → LoadCharaImage, SetCharaCommand(0x90), CharaAnimeTypeToTop/ToDir",
        note="Source value: mode 0 image word 0 (chara +0xac); mode 1 a character id (GameClass "
             "member record image bytes); mode 2 a party slot; mode 3 another actor's event id. "
             "Image ID, variant and animation type are used in mode 0 only; other modes take them "
             "from the source. Other source modes give zeros. A clear apply bit keeps the "
             "actor's current value. Actors (and the mode-3 source) are not null-checked."),)),
    OpcodeLayout(0x7A, "SetCharaFlags", (Variant(7, (
        OperandField("Actor indirect", 1, 1, "indirect", bit_mask=0x01, controls="Actor"),
        OperandField("Unused indirect bits", 1, 1, "unread", bit_mask=0xFE),
        OperandField("Actor", 2, 1, reference="event"),
        OperandField("Flag values 5-10", 3, 1, bit_mask=0x3F),
        OperandField("Unused descriptor bits", 3, 1, "unread", bit_mask=0xC0),
        OperandField("Flag select 8-10", 4, 1, "mode", bit_mask=0x07),
        OperandField("Flag values 0-4", 4, 1, bit_mask=0xF8),
        OperandField("Flag select 0-7", 5, 1, "mode"),
        OperandField("Fields present", 6, 1, "mode")),
        evidence=("corpus", "decompile"),
        citation="MoveScript case 0x7a (chara_param_change): descriptor = GetBuffToLong(p, 3); "
                 "SetCharaFlags per selected flag; optional bytes in bit order",
        note="Descriptor (big-endian u32 at bytes 3-6): bits 0-7 which optional bytes follow, bits "
             "8-18 which chara flags (1 << i, i = 0..10) change, bits 19-29 their new values. Bit "
             "16 is also passed to SetCharaLookDir. Field names after the look direction follow "
             "FFSeraph's labels (MEDIUM). An unknown actor prints a message and changes nothing.",
        optional=Optional(6, (
            (0, OperandField("Pattern", 0, 1)), (1, OperandField("Speed", 0, 1)),
            (2, OperandField("Frequency", 0, 1)), (3, OperandField("Look direction", 0, 1)),
            (4, OperandField("Animation speed", 0, 1)), (5, OperandField("Draw bias", 0, 1)),
            (6, OperandField("Animation type", 0, 1)), (7, OperandField("Alpha", 0, 1))))),)),
    # ---- Tier D: map and screen commands (decompile + retail census, 2026-12-08) ----
    OpcodeLayout(0x02, "ShowMapName", (
        Variant(4, (OperandField("Set name", 1, 1, "mode"),
                    OperandField("Unused name ID", 2, 2, "unread")), when=((1, 0),),
                evidence=("corpus", "decompile", "arm"),
                citation="MoveScript case 2: byte 1 = 0 skips the ID; ARM tools/field_oracle.py family dialog",
                note="Shows the current map name (FC byte 0x5b1 = 1). Every retail use (583 in 1.2.0)."),
        Variant(4, (OperandField("Set name", 1, 1, "mode"),
                    OperandField("Name ID", 2, 2, signed=True, reference="map_name")),
                evidence=("decompile", "arm"),
                citation="MoveScript case 2: byte 1 ≠ 0 → FC+0x5b4 = id (saved), then shows it; "
                         "ARM tools/field_oracle.py family dialog"),)),
    OpcodeLayout(0x2F, "FillMapRect", (Variant(13, (
        OperandField("Width", 1, 1),
        OperandField("Height", 2, 1),
        OperandField("Byte 3", 3, 1, "unread"),
        OperandField("Layer indirect", 4, 1, "indirect", bit_mask=0x01, controls="Layer"),
        OperandField("X indirect", 4, 1, "indirect", bit_mask=0x02, controls="X"),
        OperandField("Y indirect", 4, 1, "indirect", bit_mask=0x04, controls="Y"),
        OperandField("Value indirect", 4, 1, "indirect", bit_mask=0x08, controls="Value"),
        OperandField("Unused indirect bits", 4, 1, "unread", bit_mask=0xF0),
        OperandField("Layer", 5, 2, signed=True, minimum=0, maximum=5),
        OperandField("X", 7, 2, signed=True, minimum=0),
        OperandField("Y", 9, 2, signed=True, minimum=0),
        OperandField("Value", 11, 2, signed=True)),
        evidence=("corpus", "decompile"),
        citation="MoveScript case 0x2f → ReadScriptVariableParamsOfShort(p, 4, 4); "
                 "IsLayerEnable / IsLayerAttributeEnable",
        note="Layers 0–2 get the tile word, 3+ the attribute byte of layer (n mod 3); disabled layers "
             "are skipped. The rectangle is not bounds-checked: cells past the map edge write "
             "outside the layer (row stride = map width); a negative layer indexes out of bounds. "
             "Byte 3 is 0 or 1 in retail (1,783 / 834) but never read."),)),
    OpcodeLayout(0x27, "SetPaletteChange", (Variant(12, (
        OperandField("Mode", 1, 1, "mode", maximum=6, choices=PALETTE_MODES),
        OperandField("Red", 2, 1), OperandField("Green", 3, 1), OperandField("Blue", 4, 1),
        OperandField("Frames", 5, 2, signed=True),
        OperandField("Legs", 7, 1),
        OperandField("Kind", 8, 1, choices=((0, "Selected graphics"), (1, "One actor"))),
        OperandField("Selection", 9, 1),
        OperandField("Wait", 10, 1),
        OperandField("From current", 11, 1)),
        evidence=("corpus", "decompile", "arm"),
        citation="MoveScript case 0x27 → SetPaletteChange(s_PalatteModes[mode], RGB, frames, legs, kind, "
                 "selection, from_current ≠ 0); waits (kind 0xd) when legs ≠ 0 and wait ≠ 0; ARM "
                 "tools/layout_oracle.py (byte 11 reaches the bool parameter on 1.1.9 and 1.2.0)",
        note="Mode indexes FieldClass::s_PalatteModes = (−1, 0, 1, 2, 3, 4, 7) (both libraries; "
             "larger modes read past it). Colour names follow Mobile's modes (§9, MEDIUM). Legs 0 "
             "ping-pongs forever (Mobile §9)."),)),
    OpcodeLayout(0x43, "SetOblique", (Variant(5, (
        OperandField("Angle", 1, 1),
        OperandField("Frames", 2, 2, signed=True),
        OperandField("Wait", 4, 1)),
        evidence=("corpus", "decompile"),
        citation="MoveScript case 0x43 → SetOblique(angle, frames); waits (kind 0x13) when wait ≠ 0 "
                 "and IsObliqueActive"),)),
    OpcodeLayout(0x64, "SetMapFlags", (Variant(5, (
        OperandField("Unused selector bits", 1, 1, "unread", bit_mask=0xFC),
        OperandField("Select 0x1000, 0x2000", 1, 1, "mode", bit_mask=0x03),
        OperandField("Select 4, 0x10, 0x40, 0x20, 0x800, 0x100, 0x200, 0x80", 2, 1, "mode"),
        OperandField("Unused value bits 14-15, 10", 3, 1, "unread", bit_mask=0xC4),
        OperandField("Values 0x100, 0x200, 0x800, 0x1000, 0x2000", 3, 1, bit_mask=0x3B),
        OperandField("Values 4, 0x10, 0x20, 0x40, 0x80", 4, 1, bit_mask=0xF4),
        OperandField("Unused value bits 0, 1, 3", 4, 1, "unread", bit_mask=0x0B)),
        evidence=("corpus", "decompile", "arm"),
        citation="MoveScript case 100: selector bit i picks flag {4, 0x10, 0x40, 0x20, 0x800, 0x100, "
                 "0x200, 0x80, 0x1000, 0x2000}[i] of FC+0xdc28; ARM FFSeraph map_camera_arm_254 "
                 "(contract_ffseraph_event_vm.md)",
        note="Value bits are the flags themselves, not the selector bits. 0x100 is the camera clamp "
             "(FC+0xdc30); 4, 0x10, 0x20 and 0x40 also rewrite layer records."),)),
    # ---- Tier D: dialog, menu, flow and state commands with ARM models (2026-12-08) ----
    OpcodeLayout(0x16, "OpenFormation", (Variant(2, (OperandField("Byte 1", 1, 1, "unread"),),
        evidence=_ARM, citation="MoveScript case 0x16 (wait kind 0x14, mode 0x30001 → MenuInit(7), Formation); "
                                "ARM field_oracle dialog",
        note="Retail sets byte 1 to 1 (34 of 34) but the handler never reads it."),)),
    OpcodeLayout(0x26, "RemoveEffect", (Variant(2, (OperandField("Observe ID", 1, 1, reference="effect"),),
        evidence=("corpus", "decompile"), citation="MoveScript case 0x26 → GetEffectInfoOfObserveID, RemoveEffect",
        note="An unknown observe ID does nothing."),)),
    OpcodeLayout(0x30, "SetSkipMode", (
        Variant(3, (OperandField("Skip", 1, 1), OperandField("Byte 2", 2, 1, "unread")), evidence=_ARM,
                citation="MoveScript case 0x30: FC byte 0x5b0 = byte 1 ≠ 0; ARM field_oracle dialog",
                note="Every retail packet is 3 bytes (94 in 1.2.0); byte 2 is never read."),
        Variant(2, (OperandField("Skip", 1, 1),), evidence=("decompile", "arm"),
                citation="MoveScript case 0x30"),)),
    OpcodeLayout(0x39, "SetMapData8", (Variant(2, (OperandField("Value", 1, 1),), evidence=("decompile", "arm"),
        citation="MoveScript case 0x39: FC+0xae8 = byte (GetMapData(8)); ARM field_oracle flow"),
        Variant(3, (OperandField("Value", 1, 1), OperandField("Byte 2", 2, 1, "unread")), evidence=("decompile",),
                citation="MoveScript case 0x39"),)),
    OpcodeLayout(0x3A, "SetMapData1", (Variant(3, (OperandField("Value", 1, 1), OperandField("Byte 2", 2, 1, "unread")),
        evidence=_ARM, citation="MoveScript case 0x3a: FC+0xad0 = byte (GetMapData(1)); ARM field_oracle flow",
        note="Every retail packet is 3 bytes (121 in 1.2.0); byte 2 is never read."),
        Variant(2, (OperandField("Value", 1, 1),), evidence=("decompile", "arm"), citation="MoveScript case 0x3a"),)),
    OpcodeLayout(0x5E, "DungeonReset", (Variant(10, (
        OperandField("Word 1 indirect", 1, 1, "indirect", bit_mask=0x01, controls="Value A"),
        OperandField("Word 2 indirect", 1, 1, "indirect", bit_mask=0x02, controls="Value D"),
        OperandField("Word 3 indirect", 1, 1, "indirect", bit_mask=0x04, controls="Value B"),
        OperandField("Word 4 indirect", 1, 1, "indirect", bit_mask=0x08, controls="Value C"),
        OperandField("Unused indirect bits", 1, 1, "unread", bit_mask=0xF0),
        OperandField("Value A", 2, 2, signed=True), OperandField("Value D", 4, 2, signed=True),
        OperandField("Value B", 6, 2, signed=True), OperandField("Value C", 8, 2, signed=True)),
        evidence=_ARM, citation="MoveScript case 0x5e → GameClass::DegeonReset(a, b, c, d) = GameClass+0x25348.."
                                "+0x25354 (saved at record 0x3ad4); ARM field_oracle vmop"),)),
    OpcodeLayout(0x6C, "NameInput", (Variant(7, (
        OperandField("Parameter A", 1, 2, signed=True), OperandField("Parameter B", 3, 2, signed=True),
        OperandField("Parameter C", 5, 1), OperandField("Parameter D", 6, 1)),
        evidence=_ARM, citation="MoveScript case 0x6c → SetMenuNameInput(a, b, c, d); wait kind 0x14, "
                                "mode 0x30003; ARM field_oracle dialog"),)),
    OpcodeLayout(0x6E, "SetFogColor", (Variant(5, (
        OperandField("High byte", 1, 1), OperandField("Red", 2, 1), OperandField("Green", 3, 1),
        OperandField("Blue", 4, 1)),
        evidence=_ARM, citation="MoveScript case 0x6e: FC+0xf9d0 = the u32 (Set3DFog colour); ARM field_oracle vmop",
        note="The whole word is stored; retail high bytes are 0xff."),)),
    OpcodeLayout(0x70, "SetAppFlags", (Variant(5, (
        OperandField("Values", 1, 2, signed=True), OperandField("Mask", 3, 2, signed=True)),
        evidence=_ARM, citation="MoveScript case 0x70: GameClass+0x3447c bits 0..10 take the value bit where "
                                "the mask bit is set; ARM field_oracle vmop"),)),
    OpcodeLayout(0x74, "SetEncountEffect", (Variant(4, (
        OperandField("Effect", 1, 1, maximum=3), OperandField("Ignored word", 2, 2, "ignored")),
        evidence=_ARM, citation="MoveScript case 0x74 → SetEncountEffect(effect); the word is read and "
                                "discarded; ARM field_oracle pdata"),)),
    OpcodeLayout(0x76, "ShowHelpDialog", (Variant(4, (
        OperandField("Flag", 1, 1), OperandField("Parameter A", 2, 1), OperandField("Parameter B", 3, 1)),
        evidence=_ARM, citation="MoveScript case 0x76 → MenuClass::SetHelpDialog(a, b, flag ≠ 0); "
                                "wait kind 0x14, mode 0x30004; ARM field_oracle dialog"),)),
    OpcodeLayout(0x77, "OpenTextBox", (Variant(2, (OperandField("Mode", 1, 1),),
        evidence=_ARM, citation="MoveScript case 0x77: wait kind 0x16 (mode 0x20100), or 0x17 (0x60000) "
                                "when byte 1 ≠ 0; ARM field_oracle dialog"),)),
    OpcodeLayout(0x78, "WaitMessage", (Variant(2, (OperandField("Mode", 1, 1),),
        evidence=_ARM, citation="MoveScript case 0x78: while a message is active, wait kind 8 (0x20100) or "
                                "0x17 (0x60001) when byte 1 ≠ 0; ARM field_oracle dialog"),)),
    OpcodeLayout(0xA0, "AddButton", (Variant(15, (
        OperandField("Button ID", 1, 1), OperandField("Message bank", 2, 1),
        OperandField("Message", 3, 2, signed=True, reference="message"),
        OperandField("X", 5, 2, signed=True), OperandField("Y", 7, 2, signed=True),
        OperandField("Width", 9, 2, signed=True), OperandField("Height", 11, 2, signed=True),
        OperandField("Flag A", 13, 1), OperandField("Flag B", 14, 1)),
        evidence=_ARM, citation="MoveScript case 0xa0 → AddScriptButton(id, GetMessageData(bank, msg), x, y, "
                                "w, h, a ≠ 0, b ≠ 0); ARM field_oracle dialog"),)),
    OpcodeLayout(0xA1, "RemoveButton", (Variant(2, (OperandField("Button ID", 1, 1),),
        evidence=_ARM, citation="MoveScript case 0xa1 → RemoveScriptButton(id); ARM field_oracle dialog"),)),
    OpcodeLayout(0x28, "UpdatePaletteChange", (Variant(3, (
        OperandField("Kind", 1, 1, choices=((0, "Selected graphics"), (1, "One actor"))),
        OperandField("Selection", 2, 1)),
        evidence=("corpus", "decompile"),
        citation="MoveScript case 0x28 → UpdatePaletteChange(0, kind, selection) (0x29 passes 1)",
        note="Pauses running palette changes and resumes paused ones (Mobile §9)."),)),
    OpcodeLayout(0x2E, "SetTileAnim", (Variant(6, (
        OperandField("Animation", 1, 1),
        OperandField("X step", 2, 1, signed=True), OperandField("X step fraction", 3, 1),
        OperandField("Y step", 4, 1, signed=True), OperandField("Y step fraction", 5, 1)),
        evidence=("corpus", "decompile"),
        citation="MoveScript case 0x2e: record FC+0xdba8 + 0x30·animation, +0x10 = (s8 x) << 12 | "
                 "x_fraction << 4, +0x14 likewise for y",
        note="The animation index is not bounds-checked."),)),
    OpcodeLayout(0x61, "SetConnect", (Variant(3, (
        OperandField("Value A", 1, 1), OperandField("Value B", 2, 1)),
        evidence=("corpus", "decompile"),
        citation="MoveScript case 0x61: FC+0xfca0 = a, +0xfca4 = b, SetConnect(b, a); wait kind 10, mode 0x50000"),)),
    OpcodeLayout(0x72, "SetMapZoom", (Variant(5, (
        OperandField("Zoom", 1, 1), OperandField("Frames", 2, 2, signed=True), OperandField("Wait", 4, 1)),
        evidence=("corpus", "decompile"),
        citation="MoveScript case 0x72 → SetMapZoom(zoom·16 + 0x800, frames); waits (kind 0x15) when "
                 "wait ≠ 0 and IsMapZoomActive"),)),
    OpcodeLayout(0x79, "SetNPCName", (Variant(4, (
        OperandField("Character", 1, 1, reference="character"),
        OperandField("Message", 2, 2, signed=True, reference="message")),
        evidence=("corpus", "decompile"),
        citation="MoveScript case 0x79: strcpy of GetMessageData(message) into GameClass member record "
                 "+0x1a180 + 0x4c4·character (0x30 bytes)",
        note="The character index is not checked: values past the 24 records write outside them."),)),
    # ---- Tier D: effect, caption, screen filter, shake and shop (2026-12-08) ----
    OpcodeLayout(0x25, "AddEffect", tuple(_effect_variant(m1_actor, m2_actor) for m1_actor, m2_actor in
                                          ((True, True), (True, False), (False, True), (False, False)))),
    OpcodeLayout(0x01, "ScriptSentence", (Variant(25, (
        OperandField("Message", 1, 2, signed=True, reference="message"),
        OperandField("Frames in", 3, 2, signed=True), OperandField("Frames shown", 5, 2, signed=True),
        OperandField("Mode", 7, 1), OperandField("Alignment", 8, 1), OperandField("Spacing", 9, 1),
        OperandField("X", 10, 2, signed=True), OperandField("Y", 12, 2, signed=True),
        OperandField("Width", 14, 2, signed=True), OperandField("Height", 16, 2, signed=True),
        OperandField("Wait", 18, 1),
        OperandField("Colour A red", 19, 1), OperandField("Colour A green", 20, 1), OperandField("Colour A blue", 21, 1),
        OperandField("Colour B red", 22, 1), OperandField("Colour B green", 23, 1), OperandField("Colour B blue", 24, 1)),
        evidence=_ARM, citation="FieldClass::ScriptSentence (text_layout.md §5); ARM tools/text_oracle.py family "
                                "script, field_oracle dialog",
        note="Frames shown 0: a key ends the caption. Mode 2 divides the fade-out frames by the line "
             "count. All 16 slots busy: nothing is shown and the op does not wait."),)),
    OpcodeLayout(0x96, "SetScreenFilter", (Variant(22, (
        OperandField("Kind", 1, 1, choices=((0, "Off"), (1, "Side curtains"), (2, "Vignette"))),
        OperandField("Red", 2, 1), OperandField("Green", 3, 1), OperandField("Blue", 4, 1),
        OperandField("Alpha", 5, 1),
        OperandField("Strength", 6, 4),
        OperandField("Stored byte 10", 10, 1), OperandField("Stored byte 11", 11, 1),
        OperandField("Stored word 12", 12, 2, signed=True), OperandField("Stored long 14", 14, 4),
        OperandField("Stored float 18", 18, 4)),
        evidence=_ARM, citation="MoveScript case 0x96 → FC+0xdb88..; DrawScreenFilter (maps.md, Over the screen); "
                                "ARM field_oracle flow",
        note="Strength is a big-endian IEEE float (> 1: a second pass). The last five values land in "
             "FC+0xdb94..0xdba3 and are never read (MoveScreenFilter is empty)."),)),
    OpcodeLayout(0x2C, "ScreenShake", (Variant(14, (
        OperandField("State", 1, 1, choices=((0, "Rising"), (1, "Steady"), (2, "Decaying"))),
        OperandField("Wave", 2, 1, choices=((0, "Triangle"), (1, "Sine"), (2, "Parabola"), (3, "Random"))),
        OperandField("Duration", 3, 2, signed=True),
        OperandField("Amplitude X", 5, 1), OperandField("Period X", 6, 2, signed=True),
        OperandField("Amplitude Y", 8, 1), OperandField("Period Y", 9, 2, signed=True),
        OperandField("Wait", 11, 1),
        OperandField("Shake word 8", 12, 1),
        OperandField("Actor count", 13, 1, "count")),
        evidence=("corpus", "decompile", "arm"),
        citation="FieldClass::ScriptShake (FC+0xda70 record) and MoveShake (events.md, Fade, flash and "
                 "shake, ARM); waits (kind 0xe) when the wait byte ≠ 0 and the duration ≠ 0",
        note="Byte 12 is stored at shake record +8 (FC+0xda78, ARM), which nothing documented reads. Each "
             "listed actor that exists gets its bit set in FC+0xdaa4.. (the actors the shake moves).",
        repeat=Repeat(13, 1, (OperandField("Actor", 0, 1, reference="event"),))),)),
    OpcodeLayout(0x4F, "OpenShop", (Variant(138, (
        OperandField("Type", 1, 1, "mode", choices=((0, "Items"), (1, "Magic"))),
        OperandField("Title", 2, 2, signed=True, reference="message"),
        OperandField("Discarded word", 4, 2, "ignored"),
        OperandField("Stored word", 6, 2, signed=True), OperandField("Stored byte", 8, 1),
        OperandField("Count", 9, 1, maximum=64))
        + tuple(OperandField(f"Slot {k + 1}", 10 + 2 * k, 2, signed=True, reference="shop_entry")
                for k in range(64)),
        evidence=("corpus", "decompile", "arm"),
        citation="FieldClass::ScriptShop (formats/shops.md); ARM tools/shop_oracle.py",
        note="Slots at or past the count are cleared. The stored word and byte are kept at "
             "GameClass+0x19ed0 / +0x19ed4 and never read; retail stores 0/47/31/29/21 and 1."),)),
    # ---- Step E: opcodes FFArchitect already edited (from the ARM models; 2026-12-08) ----
    OpcodeLayout(0x00, "SetMessage", (Variant(8, (
        OperandField("Message", 1, 2, signed=True, reference="message"),
        OperandField("Box style", 3, 1),
        OperandField("Argument", 4, 2, signed=True),
        OperandField("Window bits", 6, 1, bit_mask=0x03),
        OperandField("Option bit 2", 6, 1, bit_mask=0x04),
        OperandField("Option bit 3 (inverted)", 6, 1, bit_mask=0x08),
        OperandField("Story message (inverted)", 6, 1, bit_mask=0x10),
        OperandField("Window bit 2", 6, 1, bit_mask=0x20),
        OperandField("Wait", 6, 1, bit_mask=0x40),
        OperandField("Unused flag bit", 6, 1, "unread", bit_mask=0x80),
        OperandField("Position", 7, 1)),
        evidence=_ARM, citation="MoveScript case 0 → SetMessage(~b6>>4 & 1, msg, ~b6>>3 & 1, arg, b3>>1, "
                                "1<<(b7/3) | 0x10<<(b7%3), (b6>>3 & 4) | (b6 & 3), b3 == 0, b6>>2 & 1); "
                                "b6 bit 6 → wait kind 8; ARM field_oracle dialog"),)),
    OpcodeLayout(0x03, "SetReferenceVariable", (Variant(17, (
        OperandField("Reference target", 1, 1),
        *_indirect_bits(2, ("Bank", "Index", "Operation", "P2", "K", "I")),
        OperandField("Bank", 3, 2, signed=True), OperandField("Index", 5, 2, signed=True),
        OperandField("Operation", 7, 2, signed=True, choices=_CALC),
        OperandField("P2", 9, 2, signed=True), OperandField("K", 11, 2, signed=True),
        OperandField("I", 13, 4, signed=True)),
        evidence=_ARM, citation="MoveScript case 3 → SetReferenceVariable(bank, idx, calc, target, p2, k, i); "
                                "ARM field_oracle vmop / calc"),)),
    OpcodeLayout(0x06, "ScriptTimer", (Variant(9, (
        OperandField("Mode", 1, 1, choices=((0, "Set and start"), (1, "Stop"), (2, "Resume"))),
        OperandField("Shown", 2, 1), OperandField("Count down", 3, 1),
        *_indirect_bits(4, ("Minutes", "Seconds")),
        OperandField("Minutes", 5, 2, signed=True), OperandField("Seconds", 7, 2, signed=True)),
        evidence=("decompile", "arm"), citation="MoveScript case 6 (events.md, Script timer); ARM field_oracle vmop",
        note="No retail use."),)),
    OpcodeLayout(0x09, "EquipItem", (Variant(8, (
        OperandField("Force", 1, 1), OperandField("Slot", 2, 1, maximum=4),
        *_indirect_bits(3, ("Member", "Item")),
        OperandField("Member", 4, 2, signed=True, reference="character"),
        OperandField("Item", 6, 2, signed=True, reference="item")),
        evidence=_ARM, citation="MoveScript case 9 (events.md, Equipping); ARM field_oracle prog"),)),
    OpcodeLayout(0x0B, "ChangeJob", (Variant(6, (
        *_indirect_bits(1, ("Member", "Job")),
        OperandField("Member", 2, 2, signed=True, reference="character"),
        OperandField("Job", 4, 2, signed=True, reference="job")),
        evidence=_ARM, citation="MoveScript case 0xb: member < 24 and IsLearnJob(job) → ChangeJob; ARM field_oracle prog"),)),
    OpcodeLayout(0x0D, "LearnForgetAbility", (Variant(4, (
        OperandField("Member", 1, 1, reference="character"), OperandField("Ability", 2, 1, reference="ability"),
        OperandField("Learn", 3, 1, bit_mask=0x01), OperandField("Bag table", 3, 1, "mode", bit_mask=0x02),
        OperandField("Unused flag bits", 3, 1, "unread", bit_mask=0xFC)),
        evidence=_ARM, citation="MoveScript case 0xd (progression_ops.py); ARM field_oracle prog"),)),
    OpcodeLayout(0x0E, "LearnForgetMagic", (Variant(5, (
        OperandField("Member", 1, 1, reference="character"),
        OperandField("Magic", 2, 2, signed=True, reference="magic"),
        OperandField("Learn", 4, 1, bit_mask=0x01), OperandField("Bag table", 4, 1, "mode", bit_mask=0x02),
        OperandField("Unused flag bits", 4, 1, "unread", bit_mask=0xFC)),
        evidence=_ARM, citation="MoveScript case 0xe (progression_ops.py); ARM field_oracle prog"),)),
    *(OpcodeLayout(code, name, (Variant(5, (
        OperandField("Every party slot", 1, 1, "mode", bit_mask=0x01),
        OperandField("Absolute", 1, 1, bit_mask=0x02),
        OperandField("Character indirect", 1, 1, "indirect", bit_mask=0x04, controls="Character"),
        OperandField("Value indirect", 1, 1, "indirect", bit_mask=0x08, controls="Value"),
        OperandField("Unused flag bits", 1, 1, "unread", bit_mask=0xF0),
        OperandField("Character", 2, 1, reference="character"), OperandField("Value", 3, 2, signed=True)),
        evidence=_ARM, citation=f"MoveScript case {code:#x} (party_ops.py); ARM field_oracle op"),))
      for code, name in ((0x10, "SetMemberHP"), (0x11, "SetMemberMP"))),
    OpcodeLayout(0x12, "SetMemberCondition", (Variant(5, (
        OperandField("Every party slot", 1, 1, "mode", bit_mask=0x01),
        OperandField("Character indirect", 1, 1, "indirect", bit_mask=0x02, controls="Character"),
        OperandField("Set", 1, 1, bit_mask=0x04), OperandField("Repair", 1, 1, bit_mask=0x08),
        OperandField("Unused flag bits", 1, 1, "unread", bit_mask=0xF0),
        OperandField("Character", 2, 1, reference="character"),
        OperandField("Status mask", 3, 2, signed=True)),
        evidence=_ARM, citation="MoveScript case 0x12 (party_ops.py); ARM field_oracle op",
        note="The mask is sign-extended: 0x8000.. also sets or clears status bits 16-31."),)),
    OpcodeLayout(0x13, "FullHeal", (Variant(2, (
        OperandField("Character", 1, 1, signed=True, minimum=-1, reference="character"),),
        evidence=_ARM, citation="MoveScript case 0x13 (party_ops.py); ARM field_oracle op",
        note="-1 heals every party slot."),)),
    OpcodeLayout(0x14, "SetPartyFormation", (Variant(2, (OperandField("Count", 1, 1, "count"),),
        evidence=_ARM, citation="MoveScript case 0x14; ARM field_oracle party",
        note="Ids above 23 print a debug line.",
        repeat=Repeat(1, 1, (OperandField("Character", 0, 1, reference="character"),))),)),
    OpcodeLayout(0x17, "SetPartyLineup", (Variant(11, tuple(
        f for i in range(5) for f in (OperandField(f"Slot {i} character", 1 + 2 * i, 1, signed=True,
                                                   minimum=-1, reference="character"),
                                      OperandField(f"Slot {i} value", 2 + 2 * i, 1))),
        evidence=_ARM, citation="MoveScript case 0x17 → SetPartyMember(0..4); ARM field_oracle party"),)),
    OpcodeLayout(0x18, "AddRemovePartyMember", (Variant(7, (
        OperandField("Use value", 1, 1, bit_mask=0x01), OperandField("Use slot", 1, 1, bit_mask=0x02),
        OperandField("Replace occupied slot", 1, 1, bit_mask=0x04),
        OperandField("Unused flag bits", 1, 1, "unread", bit_mask=0xF8),
        *_indirect_bits(2, ("Character", "Join", "Value", "Slot")),
        OperandField("Character", 3, 1, reference="character"), OperandField("Join", 4, 1),
        OperandField("Value", 5, 1), OperandField("Slot", 6, 1, maximum=7)),
        evidence=_ARM, citation="MoveScript case 0x18; ARM field_oracle party"),)),
    OpcodeLayout(0x1B, "CameraFollow", (Variant(3, (
        OperandField("Actor indirect", 1, 1, "indirect", bit_mask=0x01, controls="Actor"),
        OperandField("Unused indirect bits", 1, 1, "unread", bit_mask=0xFE),
        OperandField("Actor", 2, 1, reference="event")),
        evidence=("corpus", "decompile"), citation="MoveScript case 0x1b → SetLookChara (unknown actor: nothing)"),)),
    OpcodeLayout(0x1F, "SetCharaSpeed", (Variant(3, (
        OperandField("Actor", 1, 1, reference="event"), OperandField("Speed", 2, 1)),
        evidence=("corpus", "decompile"),
        citation="MoveScript case 0x1f: 255 resets (−1); below 128 clamped to field_constant 0x32..0x34−1; "
                 "128..254 stored as is; unknown actor: a debug print"),)),
    OpcodeLayout(0x21, "SetNPCVisible", (Variant(3, (
        OperandField("Actor", 1, 1, reference="event"), OperandField("Visible", 2, 1)),
        evidence=("corpus", "decompile"), citation="MoveScript case 0x21 → SetCharaFlags(chara, 0x400, byte ≠ 0)"),)),
    OpcodeLayout(0x24, "SetNPCPassable", (Variant(3, (
        OperandField("Actor", 1, 1, reference="event"), OperandField("Collision", 2, 1)),
        evidence=("corpus", "decompile"), citation="MoveScript case 0x24 → SetCharaFlags(chara, 0x40, byte ≠ 0)"),)),
    *(OpcodeLayout(code, name, (Variant(4, (
        OperandField("Actor", 1, 1, reference="event"), OperandField("Offset", 2, 2, signed=True)),
        evidence=("corpus", "decompile"),
        citation=f"MoveScript case {code:#x}: chara +{0x34 if code == 0x22 else 0x38:#x} = offset"),))
      for code, name in ((0x22, "SetNPCOffsetX"), (0x23, "SetNPCOffsetY"))),
    OpcodeLayout(0x2A, "SetFade", (Variant(10, (
        OperandField("Direction", 1, 1, choices=((0, "Fade out"), (1, "Fade in"))), OperandField("Type", 2, 1),
        OperandField("Red", 3, 1), OperandField("Green", 4, 1), OperandField("Blue", 5, 1),
        OperandField("Alpha", 6, 1), OperandField("Frames", 7, 2, signed=True), OperandField("Wait", 9, 1)),
        evidence=_ARM, citation="MoveScript case 0x2a → SetFade(a, b, RGBA, frames); ARM field_oracle flow"),)),
    OpcodeLayout(0x2B, "SetBGColor", (Variant(5, (
        OperandField("Red", 1, 1), OperandField("Green", 2, 1), OperandField("Blue", 3, 1),
        OperandField("Frames", 4, 1, signed=True)),
        evidence=_ARM, citation="MoveScript case 0x2b: FC+0x38 colour, +0x3c = 2·frames; ARM field_oracle flow"),)),
    OpcodeLayout(0x32, "WaitFrames", (Variant(3, (OperandField("Frames", 1, 2, signed=True),),
        evidence=_ARM, citation="MoveScript case 0x32 (wait kind 1); ARM field_oracle flow"),)),
    OpcodeLayout(0x34, "BGMFade", (Variant(5, (
        OperandField("Kind", 1, 1), OperandField("Wait", 2, 1), OperandField("Frames", 3, 2, signed=True)),
        evidence=_ARM, citation="MoveScript case 0x34 → BGMFadeSet(kind, frames); ARM field_oracle flow"),)),
    OpcodeLayout(0x3B, "YesNoDialog", (Variant(6, (
        OperandField("Message", 1, 2, signed=True, reference="message"),
        OperandField("Message flag", 3, 1, bit_mask=0x01), OperandField("Diverge flag", 3, 1, bit_mask=0x02),
        OperandField("Message flag 2", 3, 1, bit_mask=0x04), OperandField("Diverge flag 2", 3, 1, bit_mask=0x08),
        OperandField("Unused flag bits", 3, 1, "unread", bit_mask=0xF0),
        OperandField("No block", 4, 2, "block", signed=True)),
        evidence=_ARM, citation="MoveScript case 0x3b (events.md, Dialog and menu ops); ARM field_oracle dialog"),)),
    OpcodeLayout(0x3C, "MultiChoiceDialog", (Variant(3, (
        OperandField("Message flag", 1, 1, bit_mask=0x01), OperandField("Diverge flag", 1, 1, bit_mask=0x02),
        OperandField("Unused flag bits", 1, 1, "unread", bit_mask=0xFC),
        OperandField("Choice count", 2, 1, "count")),
        evidence=_ARM, citation="MoveScript case 0x3c; ARM field_oracle dialog",
        repeat=Repeat(2, 4, (OperandField("Value", 0, 2, signed=True),
                             OperandField("Block", 2, 2, "block", signed=True)))),)),
    OpcodeLayout(0x3D, "ScriptIf", (Variant(26, (
        *_indirect_bits(1, ("Left P2", "Left K", "Left I", "Right P2", "Right K", "Right I", "Operator")),
        OperandField("Left work byte", 2, 1), OperandField("Left target", 3, 1),
        OperandField("Left P2", 4, 2, signed=True), OperandField("Left K", 6, 2, signed=True),
        OperandField("Left I", 8, 4, signed=True),
        OperandField("Right work byte", 12, 1), OperandField("Right target", 13, 1),
        OperandField("Right P2", 14, 2, signed=True), OperandField("Right K", 16, 2, signed=True),
        OperandField("Right I", 18, 4, signed=True),
        OperandField("Operator", 22, 2, signed=True), OperandField("Block", 24, 2, "block", signed=True)),
        evidence=_ARM, citation="FieldClass::ScriptIf (vm_vars.script_if); ARM field_oracle if",
        note="The work bytes only reach the script work area. The op jumps when the condition fails "
             "and on an invalid operator."),)),
    *(OpcodeLayout(code, name, (Variant(12, (
        *_indirect_bits(1, ("Map", "Layer", "X", "Y", "Facing")),
        OperandField("Map", 2, 2, signed=True, reference="map"), OperandField("Layer", 4, 2, signed=True),
        OperandField("X", 6, 2, signed=True), OperandField("Y", 8, 2, signed=True),
        OperandField("Facing", 10, 2, signed=True, maximum=3)),
        evidence=_ARM, citation=f"MoveScript case {code:#x}; ARM event_oracle sched (scheduler_ops.py)"),))
      for code, name in ((0x41, "MapChange"), (0x55, "MovePlayer"))),
    OpcodeLayout(0x50, "StartBattle", tuple(Variant(length, tuple(
        f for i, label in enumerate(("Formation", "Background", "Background variant", "Initiative", "BGM",
                                     "Keep-BGM comparison", "Battle flags"))
        for f in (OperandField(f"{label} indirect", 1 + 3 * i, 1, "indirect", controls=label),
                  OperandField(label, 2 + 3 * i, 2, signed=True)))
        + ((OperandField("Trailing byte", 22, 1, "unread"),) if length == 23 else ()),
        evidence=("corpus", "decompile", "arm") if length == 23 else ("decompile", "arm"),
        citation="FieldClass::ScriptEncount; ARM tools/handover_oracle.py encount / trailing")
        for length in (23, 22))),
    OpcodeLayout(0x67, "WaitKey", (Variant(5, (
        OperandField("Bank", 1, 1), OperandField("Index", 2, 2), OperandField("Key mask", 4, 1)),
        evidence=_ARM, citation="MoveScript case 0x67: wait kind 2, value bank << 24 | index << 8 | mask; "
                                "ARM field_oracle flow, event_oracle sched"),)),
    OpcodeLayout(0x6B, "BulkSetVars", (Variant(3, (
        OperandField("Bank", 1, 1, signed=True), OperandField("Pair count", 2, 1, "count")),
        evidence=_ARM, citation="MoveScript case 0x6b → SetVariable per pair; ARM field_oracle vmop",
        repeat=Repeat(2, 6, (OperandField("Index", 0, 2, signed=True), OperandField("Value", 2, 4, signed=True)))),)),
    OpcodeLayout(0x6D, "LearnForgetJob", (Variant(4, (
        OperandField("Byte 1", 1, 1, "ignored"), OperandField("Job", 2, 1, reference="job"),
        OperandField("Learn", 3, 1, bit_mask=0x01), OperandField("Unused flag bits", 3, 1, "unread", bit_mask=0xFE)),
        evidence=_ARM, citation="MoveScript case 0x6d (progression_ops.py); ARM field_oracle prog"),)),
    OpcodeLayout(0x71, "SetPartyConfig", (Variant(4, (
        OperandField("Set party side", 1, 1, "mode", bit_mask=0x01),
        OperandField("Set item bag", 1, 1, "mode", bit_mask=0x02),
        OperandField("Unused flag bits", 1, 1, "unread", bit_mask=0xFC),
        OperandField("Party side", 2, 1), OperandField("Item bag", 3, 1)),
        evidence=_ARM, citation="MoveScript case 0x71 → SetUsePartyNumber / SetUseItemBagNo; ARM field_oracle side"),)),
    OpcodeLayout(0x73, "AddJP", (Variant(4, (
        OperandField("Every member", 1, 1, "mode", bit_mask=0x01),
        OperandField("Member indirect", 1, 1, "indirect", bit_mask=0x04, controls="Member"),
        OperandField("Amount indirect", 1, 1, "indirect", bit_mask=0x08, controls="Amount"),
        OperandField("Unused flag bits", 1, 1, "unread", bit_mask=0xF2),
        OperandField("Member", 2, 1, reference="character"), OperandField("Amount", 3, 1)),
        evidence=_ARM, citation="MoveScript case 0x73 (progression_ops.py); ARM field_oracle prog"),)),
    *(OpcodeLayout(code, name, (Variant(5, (
        OperandField(every, 1, 1, "mode", bit_mask=0x01), OperandField("Absolute", 1, 1, bit_mask=0x02),
        OperandField(f"{target} indirect", 1, 1, "indirect", bit_mask=0x04, controls=target),
        OperandField(f"{value} indirect", 1, 1, "indirect", bit_mask=0x08, controls=value),
        OperandField("Unused flag bits", 1, 1, "unread", bit_mask=0xF0),
        OperandField(target, 2, 1), OperandField(value, 3, 2, signed=True)),
        evidence=_ARM, citation=citation),))
      for code, name, every, target, value, citation in (
          (0x7B, "SetPartyMemory", "Every counter", "Counter", "Value",
           "MoveScript case 0x7b (party_data_ops.py); ARM field_oracle pdata"),
          (0x7C, "SetMemberLevel", "Every party slot", "Member", "Level",
           "MoveScript case 0x7c (progression_ops.py); ARM field_oracle prog"))),
    # ---- Tier C: local branches (FFArchitect edits them with validation) ----
    OpcodeLayout(0x3F, "Jump", (Variant(3, (
        OperandField("Block", 1, 2, "block", signed=True, minimum=0),),
        evidence=("corpus", "decompile", "arm"),
        citation="MoveScript case 0x3f: frame words 4..6 = (1, block, 0); MoveEventScript sets the line; "
                 "ARM tools/field_oracle.py family vmop (every distinct retail op)",
        note="A block at or past the event's block count ends the script (retail: 128 of 5,728 in "
             "1.2.0 jump to exactly the count); a negative block indexes the command table out of "
             "bounds. A Jump to its own block never yields (the scheduler runs commands until a wait)."),)),
    OpcodeLayout(0x40, "RandomJump", (Variant(2, (
        OperandField("Choice count", 1, 1, "count"),),
        evidence=("corpus", "decompile", "arm"),
        citation="MoveScript case 0x40: block = entry GameClass::Rand(n); ARM tools/field_oracle.py family vmop",
        note="n = 0 still reads entry 0, past the packet (no retail use; retail n is 2–8).",
        repeat=Repeat(1, 2, (OperandField("Block", 0, 2, "block", signed=True, minimum=0),))),)),
)}


def _check_bytes(fields, first, end):
    owners: dict[int, list] = {}
    for f in fields:
        if f.role not in ROLES:
            raise ValueError(f"{f.name}: unknown role {f.role}")
        if f.size not in (1, 2, 4) or f.offset < first or f.offset + f.size > end:
            raise ValueError(f"{f.name}: outside the packet")
        if f.bit_mask and f.size != 1:
            raise ValueError(f"{f.name}: bit fields are one byte")
        for i in range(f.offset, f.offset + f.size):
            owners.setdefault(i, []).append(f)
    for i in range(first, end):
        fields = owners.get(i, [])
        if not fields:
            raise ValueError(f"byte {i} is not named")
        if len(fields) > 1:
            masks = [f.bit_mask for f in fields]
            if 0 in masks or any(a & b for j, a in enumerate(masks) for b in masks[j + 1:]):
                raise ValueError(f"byte {i} is claimed by overlapping fields")
            if sum(masks) != 0xFF:
                raise ValueError(f"byte {i}: bit fields leave bits unnamed")
        elif fields[0].bit_mask and fields[0].bit_mask != 0xFF:
            raise ValueError(f"byte {i}: bit fields leave bits unnamed")


def check_variant(variant: Variant) -> None:
    """Raise ValueError unless every operand byte is named exactly once."""
    if variant.length < 1:
        raise ValueError("Packet length must include the opcode")
    _check_bytes(variant.fields, 1, variant.length)
    if variant.repeat is not None:
        r = variant.repeat
        counters = [f for f in variant.fields if f.offset == r.count_offset]
        if len(counters) != 1 or counters[0].role != "count" or counters[0].size != 1:
            raise ValueError("Repeat count must be a one-byte count field in the head")
        if r.size < 1:
            raise ValueError("Repeated items need at least one byte")
        _check_bytes(r.fields, 0, r.size)
    elif any(f.role == "count" for f in variant.fields):
        raise ValueError("Count field without repeated items")
    if variant.optional is not None:
        if variant.repeat is not None:
            raise ValueError("A variant has repeated or optional items, not both")
        if not 1 <= variant.optional.selector < variant.length:
            raise ValueError("Optional selector outside the head")
        bits = [bit for bit, _ in variant.optional.fields]
        if bits != sorted(set(bits)) or not all(0 <= b < 8 for b in bits):
            raise ValueError("Optional bits must be distinct, ascending and within one byte")
        for _, f in variant.optional.fields:
            _check_bytes((f,), 0, f.size)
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

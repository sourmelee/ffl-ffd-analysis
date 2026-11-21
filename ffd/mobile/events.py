"""FFL Mobile field event VM — the opcode table of the jar's dispatcher.

Source: ``i.b([B[I)V`` (decompile ``class_10.method_482``) in the jar build.
Each NPC command is one byte array (see :mod:`ffd.mobile.maps`): byte 0 is the
opcode, operands follow.  Multi-byte values are big-endian.  The interpreter
state ``var1`` (int[14]) holds the program counter and the wait request
(``[11]`` = 1, ``[12]`` = wait kind, ``[13]`` = parameter).

Operand conventions (the helpers the dispatcher calls):

* ``M(n,u8)`` / ``M(n,s16)`` — ``method_483`` / ``method_484``: a mask byte,
  then n values; value k is a **bank-2 variable index** when mask bit k is set
  (``method_406`` -> ``method_394(2, v)``), else the literal.
* ``ind`` flag + value — the same rule for a single value (``method_406``).
* variable banks (``method_394``): 0..4 field banks, 5 = (gil, play time).

Correction to FFOracle's shared table (``ffd.events.opcodes``): its Mobile
notes cited ``class_16.method_785``, which is the *battle-script* VM; the
field event VM is ``class_10.method_482``.  Operand lengths below are the
jar's reads, confirmed by every command of the five bootable chapters
(:data:`RETAIL_LENGTHS`, ``tools/mobile_oracle.py maps``).

Confidence: HIGH for the operand layout and dispatch (jar decompile + retail
lengths); MEDIUM for the names of effects that reach presentation code.
"""

from __future__ import annotations

from typing import Dict, List, Optional

#: opcode -> (name, operand layout, operand length (None = variable; equals every retail use), wait kind, notes).
#: "Android table" notes quote ``ffd.events.opcodes`` (fmt strings; ARM-verified only where that table says so).
MOBILE_EVENT_OPCODES: Dict[int, tuple] = {
    0x00: ("SetMessage", "msg s16, line u8, arg u8, flags u8, pos u8", 6, 8,
           "method_310(~f>>4&1, msg, ~f>>3&1, arg, line>>1, 1<<(pos/3)|0x10<<(pos%3), f&3|(f>>3&4), line==0, f>>2&1); "
           "flags bit6 -> wait 8, mode 0x20100.  Android widens arg to s16 (7 operand bytes)"),
    0x01: ("ScriptSentence", "sentence record", 20, 9, "method_322; waits (kind 9) when the sentence's [16] bit0 is set"),
    0x02: ("ShowMapName", "set u8, name s16", 3, None, "set != 0 -> map name = string(name); shown flag on"),
    0x03: ("SetReferenceVariable", "target u8, mask u8, bank s16, idx s16, op s16, p2 s16, k s16, i s32", 16, None,
           "var[bank][idx] = var[bank][idx] OP GetReference(target, p2, k, i) (method_405 / method_407; op 0 set, "
           "1 +, 2 -, 3 *, 4 /, ...); mask bit k: value k is a bank-2 variable index"),
    0x04: ("SetReferenceFlag", "M(3,s16): bank, flag, control", 7, None, "control 0 clear, 1 set, 2 toggle (method_404)"),
    0x06: ("ScriptTimer", "mode u8, shown u8, down u8, M(2,s16): minutes, seconds", 8, None,
           "timer = min*900 + sec*15 ticks; mode 0 set+start, 1 stop, 2 resume (field_277 bits)"),
    0x07: ("AddMoney", "ind u8, amount s32", 5, None, "j.method_893(amount) (gil, clamped there)"),
    0x08: ("AddItem", "M(2,s16): item, count", 5, None, "j.method_888(item, count)"),
    0x09: ("EquipItem", "force u8, slot u8, M(2,s16): member, item", 7, None,
           "item 0 -> UnEquip else Equip (class_5.method_156/157); with force the op writes the slot; two-handed "
           "items clear the other hand"),
    0x0b: ("ChangeJob", "M(2,s16): member, job", 5, None, "member < 20 and job unlocked (method_993) -> method_904"),
    0x0c: ("SetMemberAbilitySlots", "member u8, 5 x u8", 6, None,
           "member < 20: field_236[0..4] = bytes, field_185 &= 0x80 [Mobile only; no retail use]"),
    0x0d: ("LearnForgetAbility", "member u8, ability u8, flags u8", 3, None,
           "flags bit1 the side table (method_1005/1006) else the member (1009/1010); bit0 learn/forget"),
    0x0e: ("LearnForgetMagic", "member u8, magic s16, flags u8", 4, None,
           "flags bit1 the side table (method_997/998) else the member (1001/1002); bit0 learn/forget"),
    0x10: ("SetMemberHP", "flags u8, chara u8, value s16", 4, None,
           "flags bit0 all 5 slots, bit1 absolute, bit2 chara from bank 2, bit3 value from bank 2 (method_488)"),
    0x11: ("SetMemberMP", "flags u8, chara u8, value s16", 4, None, "as 0x10 (method_489)"),
    0x12: ("SetMemberCondition", "flags u8, chara u8, mask s16", 4, None,
           "flags bit0 all, bit1 chara from bank 2, bit2 set else clear, bit3 repair HP (method_491)"),
    0x13: ("FullHeal", "chara s8 (-1 all)", 1, None, "method_490 then HP 9999 / MP 999 (clamped to max)"),
    0x14: ("SetPartyFormation", "n u8, n x chara u8", None, None, "entry bits (j.field_1005) cleared, then set per id"),
    0x15: ("SetPartyEntry", "chara u8, on u8", 2, None, "one entry bit (j.field_1005) on (1) / off [Mobile only; no retail use]"),
    0x16: ("OpenPartyMenu", "mode u8", 1, 20, "when the entry list has candidates: class_5.method_125(mode); mode 0x30001"),
    0x17: ("SetPartyLineup", "5 x (chara s8, value u8)", 10, None, "slots emptied (method_287) then filled (method_288)"),
    0x18: ("AddRemovePartyMember", "flags u8, M(4,u8): chara, on, value, slot", 6, None,
           "flags bit0 given value else chara default, bit1 given slot, bit2 take it even if occupied"),
    0x1a: ("SetCharaAppearance", "M(3,s16): member, gfx, palette", 7, None,
           "member field_188/186; refresh when it is the leader"),
    0x1b: ("CameraFollow", "M(1,u8): npc", 2, None, "method_379(npc)"),
    0x1f: ("SetCharaSpeed", "npc u8, speed u8", 2, None, "clamped to the header range field_437[49] .. [51]-1"),
    0x20: ("TeleportNPC", "keep u8, M(6,u8): npc, dir, x, y, z, anim", 8, None,
           "keep bit k: keep the NPC's current value k; x/y clamped to the map"),
    0x21: ("SetNPCVisible", "npc u8, on u8", 2, None, "NPC flag 0x400"),
    0x22: ("SetNPCOffsetX", "npc u8, dx s8", 2, None, "NPC [13] = dx.  Android table: dx s16"),
    0x23: ("SetNPCOffsetY", "npc u8, dy s8", 2, None, "NPC [14] = dy.  Android table: dy s16"),
    0x24: ("SetNPCPassable", "npc u8, on u8", 2, None, "NPC flag 0x40"),
    0x25: ("AddEffect", "id u8, kind u8, b3 u8, b4 u8, b5 u8, srcmode u8, src u8, srcpos s16, dstmode u8, dst u8, "
                        "dstpos s16, flags u8", 14, 15,
           "method_327..330 by (srcmode, dstmode); waits (kind 15) when the effect reports [2] bit0"),
    0x26: ("RemoveEffect", "id u8", 1, None, ""),
    0x27: ("SetPaletteChange", "target u8, rgb 3 x u8, b5 u8, frames u8, b7 u8, b8 u8, wait u8, b10 u8", 10, 13,
           "method_383; waits (kind 13) when wait != 0 and frames != 0"),
    0x28: ("UpdatePaletteChange", "a u8, b u8", 2, None, "method_384(0, a, b)"),
    0x29: ("StopPaletteChange", "a u8, b u8", 2, None, "method_384(1, a, b)"),
    0x2a: ("SetFade", "a u8, b u8, rgba 4 x u8, frames u8, wait u8", 8, 3,
           "method_318(a, b, 0xAARRGGBB, frames).  Android: frames s16 (9 operand bytes)"),
    0x2b: ("SetBGColor", "rgb 3 x u8, frames s8", 4, 12, "field_280[7] = 0xffRRGGBB, [8] = 2 x frames; always waits"),
    0x2c: ("ScreenShake", "10 x u8 header + per-step bytes", None, 14, "method_316; waits (kind 14) when byte 8 != 0"),
    0x2e: ("SetTileAnim", "layer u8, ax s8, ay u8, bx s8, by u8", 5, None, "field_345[layer+8/10] = (s8<<12)|(u8<<4)"),
    0x2f: ("FillMapRect", "w u8, h u8, (unused u8), M(4,s16): layer, x, y, value", 12, None,
           "layer 0/1 tiles (if present), 2/3 attribute nibbles; then refresh.  Android table: 8 bytes"),
    0x30: ("SetSkipMode", "on u8 (+1 unused byte)", 2, None, "field_290 = on"),
    0x31: ("ResetMessageMode", "", 0, None, "skip mode and map-name flag off, method_298"),
    0x32: ("WaitFrames", "frames u8", 1, 1, "Android: frames s16"),
    0x34: ("BGMFade", "kind u8, wait u8, frames u8", 3, 11, "class_1.method_30(kind, frames); kind 0 also method_34.  Android: frames s16"),
    0x35: ("PlayBGM", "ind u8, id s16", 3, None, "id < 50 -> play and remember as the map BGM (Android: < 100)"),
    0x36: ("PlaySE", "ind u8, id s16", 3, None, "class_1.method_37(id)"),
    0x37: ("StopBGM", "", 0, None, "map BGM = 0, play 0"),
    0x38: ("PlaySEDefault", "", 0, None, "class_1.method_37(0)"),
    0x39: ("SetMapData8", "v u8", 1, None, "field_301 = v"),
    0x3a: ("SetMapData1", "v u8 (+1 unused byte)", 2, None, "field_298 = v"),
    0x3b: ("YesNoDialog", "msg s16, flags u8, no s16", 5, 4, "message select: yes -> next command, no -> command `no`; mode 0x20101"),
    0x3c: ("MultiChoiceDialog", "flags u8, n u8, n x (value s16, target s16)", None, 5,
           "cancel -> next command; mode 0x20101"),
    0x3d: ("ScriptIf", "mask u8, 2 x (bank u8, kind u8, s16, s16, s32), op/target", 25, None,
           "method_403: jumps when the comparison fails"),
    0x3e: ("ItemSelectDialog", "msg s16, target s16, kind u8", 5, 6,
           "bag has items (method_868 > 0) -> item selection, mode 0x20102; else jump to target [Mobile]"),
    0x3f: ("Jump", "target s16", 2, None, "method_469"),
    0x40: ("RandomJump", "n u8, n x target s16", None, None, "target[Rand(n)]"),
    0x41: ("MapChange", "M(5,s16): map, x, y, dir, mode", 11, None, "method_188"),
    0x42: ("ChangeViewMode", "", 0, None, "field_304 toggles (method_503)"),
    0x43: ("SetOblique", "a u8, b u8, wait u8", 3, 19, "method_505(a, b); waits (19) when wait and still moving.  Android: 4 bytes"),
    0x4f: ("OpenShop", "type u8, title s16, 5 unused bytes, n u8, 16 x id s16", 41, 20, "shop: j.field_925..928; mode 0x30002"),
    0x50: ("StartBattle", "battle record", 22, 7, "method_281; mode 0x40000.  Android table: 21 bytes"),
    0x51: ("OpenItemBag", "", 0, 20, "mode 0x30005"),
    0x52: ("ReadString", "pstr", None, None, "j.method_1111(string) [online build: network request]"),
    0x53: ("SetConnectCertify", "...", None, 10, "method_433; mode 0x50000 [network]"),
    0x54: ("WaitBattle", "", 0, None, "mode 0x100000"),
    0x55: ("MovePlayer", "M(5,s16): map, x, y, dir, mode", 11, 20, "field_350 = map; method_221; mode 0x30006.  Android table: 4 bytes"),
    0x57: ("ScriptEnd", "", 0, None, "method_471"),
    0x5a: ("ChangeNPCSprite", "source u8, keep u8, M(5,u8): npc, a, b, c, d", 8, None,
           "source 0 literal, 1 member (j.a[]), 2 party slot, 3 another NPC; keep bits select which parts change"),
    0x5c: ("SetMemberFlag", "member u8, on u8", 2, None, "member field_185 bit7 [Mobile only; no retail use]"),
    0x5e: ("DungeonReset", "M(4,s16): a, b, c, d", 9, None, "j.method_865(a, c, d, b)"),
    0x61: ("SetConnect", "a u8, b u8", 2, 10, "method_434(b + 2, a); mode 0x50000 [network]"),
    0x64: ("SetMapFlags", "mask s16, values s16", 4, None,
           "bits k of mask update map flag (4,16,64,32,2048,256,512,128,4096,8192)[k] from values. Android also reads two words (ARM)."),
    0x66: ("CallEvent", "pad u8, M(2,s16): npc event id, entry", 6, None, "method_475(npc index, entry)"),
    0x67: ("WaitKey", "frames s32", 4, 2, ""),
    0x68: ("StartEntityAction", "npc u8, action u8, flags u8, n u8, n x u8", None, None,
           "flags bit2 npc from bank 2, bit0 0x1000, bit1 0x2000 (method_227)"),
    0x69: ("WaitEntityAction", "", 0, 18, "while method_437(this NPC).  Android table: 1 byte"),
    0x6b: ("BulkSetVars", "bank u8, n u8, n x (index s16, value s32)", None, None, "method_395(bank, index, value)"),
    0x6c: ("NameInput", "title s16, default s16, member u8 (+1 unused byte)", 6, 20, "class_5.method_127; mode 0x30003"),
    0x6d: ("LearnForgetJob", "member u8, job u8, flags u8", 3, None, "bit0 learn (method_994) / forget (995)"),
    0x6e: ("SetFogColor", "rgb s32", 4, None, "field_419"),
    0x6f: ("MergePartyData", "", 0, None, "j.method_897: side 1 gil and bag merged into side 0, side 0 selected"),
    0x70: ("SetAppFlags", "values s16, mask s16", 4, None, "class_5.field_96 bits 0..10"),
    0x71: ("SetPartyConfig", "flags u8, a u8, side u8", 3, None, "bit0 j.method_890(a) + refresh; bit1 j.method_882(side) (bag side)"),
    0x72: ("SetMapZoom", "a u8, b u8, wait u8", 3, 21, "method_507(2048 + (a<<11)/128, b).  Android table: 4 bytes"),
    0x73: ("AddJP", "flags u8, member u8, value u8", 3, None,
           "member field_196 += value, clamped 0..255 when field_191 bit0; flags bit0 all 20, bit2/3 from bank 2"),
    0x74: ("SetEncountEffect", "a u8, b u8", 2, None, "method_425.  Android table: 3 bytes"),
    0x75: ("PlayJingle", "ind u8, id s16", 3, None, "class_1.method_40(id)"),
    0x76: ("ShowHelpDialog", "flag u8, group u8, page u8", 3, 20, "class_5.method_103; mode 0x30004"),
    0x77: ("OpenTextBox", "kind u8", 1, None, "wait 23 / mode 0x60000 when kind != 0, else wait 22 / 0x20100"),
    0x78: ("WaitMessage", "kind u8", 1, None, "while a message is open: wait 23 / 0x60001 or 8 / 0x20100"),
    0x79: ("SetNPCName", "member u8, name s16", 3, None, "member field_171 = string(name).  Android table: 2 bytes"),
    0x7a: ("SetCharaFlags", "M(1,u8): npc, word s32, then one byte per set bit of word & 0xff", None, None,
           "flag bits (word>>8 & 0x7ff) set to (word>>19); bytes -> NPC [15,12,16,(speed),11,10,39,27]"),
    0x7b: ("SetPartyMemory", "flags u8, slot u8, value s16", 4, None, "method_492"),
    0x7c: ("SetMemberLevel", "flags u8, slot u8, value s16", 4, None, "method_493"),
}

#: opcodes the dispatcher accepts but ignores (``case N: ... default: break``)
MOBILE_NOOP_OPCODES = frozenset({0x05, 0x0a, 0x0f, 0x19, 0x1c, 0x1d, 0x1e, 0x2d, 0x33, 0x44, 0x45, 0x46, 0x47,
                                 0x48, 0x49, 0x4a, 0x4b, 0x4c, 0x4d, 0x4e, 0x56, 0x58, 0x59, 0x5b, 0x5d, 0x5f,
                                 0x60, 0x62, 0x63, 0x65, 0x6a})

#: wait kinds (``var1[12]``) set by the ops above
WAIT_KINDS = {1: "frames", 2: "key / frames (s32)", 3: "fade", 4: "yes/no", 5: "choice", 6: "item select",
              7: "battle", 8: "message", 9: "sentence", 10: "network", 11: "BGM fade", 12: "BG colour",
              13: "palette change", 14: "shake", 15: "effect", 18: "entity action", 19: "oblique",
              20: "menu", 21: "zoom", 22: "text box", 23: "text box (kind 1)"}


def describe(op: int) -> dict:
    """Name, layout and notes of opcode ``op`` (``{'name': 'Unknown'}`` outside the table)."""
    if op in MOBILE_EVENT_OPCODES:
        n, lay, ln, w, notes = MOBILE_EVENT_OPCODES[op]
        return {"name": n, "operands": lay, "length": ln, "wait": w, "notes": notes}
    if op in MOBILE_NOOP_OPCODES:
        return {"name": f"Nop{op:02X}", "operands": "", "length": None, "wait": None, "notes": "ignored by the jar"}
    return {"name": f"Op{op:02X}", "operands": "", "length": None, "wait": None,
            "notes": "outside the dispatcher (Android-only or unused)"}


def disassemble(commands: List[bytes]) -> List[str]:
    """One line per command: ``index  name  operand hex``."""
    out = []
    for i, c in enumerate(commands):
        if not c:
            out.append(f"{i:4d}  (empty)")
            continue
        d = describe(c[0])
        out.append(f"{i:4d}  {d['name']:<22s} {c[1:].hex(' ')}")
    return out


def retail_lengths(maps: Dict[int, dict]) -> Dict[int, Dict[int, int]]:
    """opcode -> {operand length: count} over parsed maps (:func:`ffd.mobile.maps.all_maps`)."""
    out: Dict[int, Dict[int, int]] = {}
    for m in maps.values():
        for n in m["npcs"]:
            for c in n["commands"]:
                if c:
                    d = out.setdefault(c[0], {})
                    d[len(c) - 1] = d.get(len(c) - 1, 0) + 1
    return out


def check_layouts(maps: Dict[int, dict]) -> List[str]:
    """Problems: retail commands whose length differs from the table's fixed length,
    or opcodes the dispatcher does not implement."""
    bad = []
    for op, lens in sorted(retail_lengths(maps).items()):
        if op not in MOBILE_EVENT_OPCODES:
            bad.append(f"op {op:#04x} used {sum(lens.values())}x but {'a no-op' if op in MOBILE_NOOP_OPCODES else 'absent'}")
            continue
        ln = MOBILE_EVENT_OPCODES[op][2]
        if ln is not None and set(lens) != {ln}:
            bad.append(f"op {op:#04x} lengths {lens} != {ln}")
    return bad


def opcode_name(op: int) -> Optional[str]:
    return MOBILE_EVENT_OPCODES.get(op, (None,))[0]

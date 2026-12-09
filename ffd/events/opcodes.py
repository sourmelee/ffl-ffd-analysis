"""Event-script opcode database + per-block disassembler.

Key: opcode byte. Value: dict with mnemonic, description, operand
format, platform.

``fmt`` string operand grammar (one char per slot, starting at args[0])::

    'B' u8 / 'b' i8  / 'W' u16-BE / 'w' i16-BE / 'L' u32-BE / 'l' i32-BE
    '*' remaining bytes (raw)
    '.' single byte (alias of B) used for filler/unused slots

Sources:

* Android: ``Decomp/Functions/libjniproxy_c.c`` ``FieldClass::MoveScript``
  switch (line 125488), ``GetBuffToWord/GetBuffToLong = big-endian``.
* Mobile: the jar's field event dispatcher ``i.b([B[I)V`` (decompile
  ``class_10.method_482``) over the same per-NPC length-prefixed blocks.  The
  Mobile-specific table — operand layouts as the jar reads them, verified
  against every retail command — is :data:`ffd.mobile.events.MOBILE_EVENT_OPCODES`;
  the ``[Mobile]`` / ``[Android]`` tags below predate it (CONTRACT CORRECTION
  2026-10: ``class_16.method_785`` is the battle-script VM, not the event VM;
  op 0x05 is a no-op on Mobile; 0x07 / 0x08 exist on both platforms).

Both platforms store each event command as one length-prefixed packet,
so the operand length is exactly ``(block_len - 1)``. The ``fmt``
string is advisory (for pretty-printing), not the source of truth for
length.
"""

from __future__ import annotations


EVENT_SCRIPT_OPCODES = {
    0x00: {"name": "SetMessage",          "fmt": "wBwBB",  "desc": "[msg s16, b3, arg s16, b6, b7]: FieldClass::SetMessage(~b6>>4&1, msg, ~b6>>3&1, arg, b3>>1, 1<<(b7/3)|0x10<<(b7%3), (b6>>3&4)|(b6&3), b3==0, b6>>2&1); b6 bit6 → wait kind 8 (ARM, events.md \"Dialog and menu ops\")"},
    0x01: {"name": "ScriptSentence",      "fmt": "*",      "desc": "FieldClass::ScriptSentence(op); waits (kind 9) when the sentence it returns has +0x44 bit0 (ARM)"},
    0x02: {"name": "ShowMapName",         "fmt": "Bw",     "desc": "[set, id s16]: set≠0 → map-name id FC+0x5b4 = id (saved at record 0x2af9); FC byte 0x5b1 (show the map name) = 1 (ARM)"},
    0x03: {"name": "SetReferenceVariable","fmt": "BBwwwwwl","desc": "var[bank][idx] = var CALC GetReference(target,p2,k,i): b1=ref target, b2=indirection mask (bits 0..5 → bank-2 var), w3=bank, w5=idx, w7=calc op (0=set,1..8=+,-,*,/,%,&,|,^), w9=p2, w11=k, l13=i (ARM, events.md \"VM data ops\")"},
    0x04: {"name": "SetReferenceFlag",    "fmt": "Bwww",   "desc": "Flag write: mask@1 (bits 0..2 → bank-2 var), then s16 bank, flag, control (0=clear,1=set,2=toggle, other: a debug print); banks 0-4 field, 5 global (ARM)"},
    0x05: {"name": "SetLightingMode",     "fmt": "B*",     "desc": "Map lighting toggle [Mobile]"},
    0x06: {"name": "ScriptTimer",         "fmt": "BBBBww", "desc": "Script timer: mode (0 set+start, 1 stop, 2 resume), shown, down, mask, minutes, seconds → FC+4 = min*900+sec*15 ticks, flags in FieldClass byte 0 (ARM; no retail use)"},
    0x07: {"name": "AddMoney",            "fmt": "BL",     "desc": "Add/subtract money (BE long) [Android]"},
    0x08: {"name": "AddItem",             "fmt": "BWW",    "desc": "Add/remove item: mask (bit0 item, bit1 count from bank-2 vars), item s16, count s16 (6 bytes; ARM, ffd/field/party_ops.py) [Android]"},
    0x09: {"name": "EquipItem",           "fmt": "BBBww",  "desc": "[force, slot, mask, member s16, item s16]: item 0 → MenuClass::UnEquip(slot, m), else Equip(item, slot, m); when the menu call returns 0 and force is set the op writes the slot itself (AddItem(item, -1)); two-handed items clear the other hand (ARM, events.md \"Progression ops\")"},
    0x0b: {"name": "ChangeJob",           "fmt": "Bww",    "desc": "[mask, member s16, job s16]: GameClass::ChangeJob when member < 24 and the job is learned, else a debug print (ARM)"},
    0x0d: {"name": "LearnForgetAbility",  "fmt": "BBB",    "desc": "[member, ability, flags]: bit1 the bag's ability table (then SetJobStatus for every member) else member +0x9c (then InitMemberAbilitySlot + SetJobStatus); bit0 learn/forget; ability >= 128: nothing (ARM)"},
    0x0e: {"name": "LearnForgetMagic",    "fmt": "BwB",    "desc": "[member, magic s16, flags]: bit1 the bag's magic table else member +0x5c; bit0 learn/forget; magic >= 256: nothing (ARM)"},
    0x10: {"name": "SetMemberHP",         "fmt": "BBW",    "desc": "Member HP: flags (bit0 all slots, bit1 absolute, bit2 chara from bank 2, bit3 value from bank 2), chara id, value s16 (5 bytes; ARM)"},
    0x11: {"name": "SetMemberMP",         "fmt": "BBW",    "desc": "Member MP: same layout as 0x10; not for Stone / KO (5 bytes; ARM)"},
    0x12: {"name": "SetMemberCondition",  "fmt": "BBW",    "desc": "Member status: flags (bit0 all, bit1 chara from bank 2, bit2 set else clear, bit3 repair HP), chara id, mask s16 sign-extended (5 bytes; ARM)"},
    0x13: {"name": "FullHeal",            "fmt": "b",      "desc": "Full heal: chara id (-1 = all): status &= 0xffffdf02, HP = min(9999, max), MP = min(999, max) (ARM)"},
    0x14: {"name": "SetPartyFormation",   "fmt": "B*",     "desc": "Entry list: count n, then n character ids (> 23: ignored with a print) -> GameClass+0x2172c bits (ARM)"},
    0x16: {"name": "OpenFormation",       "fmt": "B",      "desc": "One byte, never read (retail 1). Wait kind 0x14, next mode 0x30001 → MenuInit(7): the menu opens on Formation; leaving it shows the main menu (ARM; screen DEC)"},
    0x17: {"name": "SetPartyLineup",      "fmt": "BBBBBBBBBB","desc": "Whole lineup: slots 0..7 emptied, then 5 x (chara s8 or -1, party value) into slots 0..4; then PartyMemberAway (ARM; was described as 8 pairs + 2 trailers)"},
    0x18: {"name": "AddRemovePartyMember","fmt": "BBBBBB", "desc": "Join/leave: flags (bit0 given party value, bit1 given slot, bit2 take it even if occupied), indirect mask, chara, on (0 = leave), value, slot; then PartyMemberAway (ARM)"},
    0x1a: {"name": "SetCharaAppearance",  "fmt": "BBBB*",  "desc": "Mask byte 1, words member / animation / image at 2/4/6: member +0xb9 and +0xb6, then InitControlMember when the member is in control (DEC; no retail use)"},
    0x1b: {"name": "CameraFollow",        "fmt": "BB",     "desc": "Camera follows NPC by event_id"},
    0x1f: {"name": "SetCharaSpeed",       "fmt": "BB",     "desc": "Set NPC walk speed (0xFF = reset)"},
    0x20: {"name": "TeleportNPC",         "fmt": "BBBBBBBB",  "desc": "Set actor position: set mask (bits 0-4 layer, x, y, facing, height; clear = keep), indirect mask (bits 0-5), actor, layer, x, y, facing, height; SetCharaPosition ignores the height (8 operand bytes; layouts.py)"},
    0x21: {"name": "SetNPCVisible",       "fmt": "Bb",     "desc": "Show/hide NPC by event_id (flag 0x400)"},
    0x22: {"name": "SetNPCOffsetX",       "fmt": "BW",     "desc": "NPC pixel X-offset (BE word)"},
    0x23: {"name": "SetNPCOffsetY",       "fmt": "BW",     "desc": "NPC pixel Y-offset (BE word)"},
    0x24: {"name": "SetNPCPassable",      "fmt": "Bb",     "desc": "NPC collision on/off (flag 0x40)"},
    0x25: {"name": "AddEffect",           "fmt": "BBBBBBwwBwwB", "desc": "Show an effect: bank, entry, observe id, draw order, variant, source mode + x/y words, target mode + x/y words, flag byte (mode 0: the x word is an actor event id and the y word is ignored; effects.md §2.2, layouts.py)"},
    0x26: {"name": "RemoveEffect",        "fmt": "B",      "desc": "Remove VFX by observe_id"},
    0x27: {"name": "SetPaletteChange",    "fmt": "BBBBwBBBBB","desc": "Palette change: mode (s_PalatteModes index), r, g, b, frames s16, legs, kind, selection, wait, from-current (layouts.py)"},
    0x28: {"name": "UpdatePaletteChange", "fmt": "BB",     "desc": "Update palette change (mode 0)"},
    0x29: {"name": "StopPaletteChange",   "fmt": "BB",     "desc": "UpdatePaletteChange(1, kind, selection): selects the slots only; ChangeOriginalPalette is empty on Android (DEC; no retail use)"},
    0x2a: {"name": "SetFade",             "fmt": "BBBBBBwB", "desc": "[a, b, r, g, b, a, frames s16, wait]: FieldClass::SetFade(a, b, 0xRRGGBBAA, frames); wait≠0 → script wait kind 3 (ARM, events.md \"Flow, wait and audio ops\")"},
    0x2b: {"name": "SetBGColor",          "fmt": "BBBb",   "desc": "[r, g, b, frames s8]: FC+0x38 = 0xRRGGBBff, FC+0x3c = 2·frames; always waits (kind 0xc) (ARM)"},
    0x2c: {"name": "ScreenShake",         "fmt": "*",      "desc": "FieldClass::ScriptShake(op); waits (kind 0xe) when it leaves FC+0xdaa0 = 1 (ARM)"},
    0x2e: {"name": "SetTileAnim",         "fmt": "BBBBB",  "desc": "Set tile animation keyframe"},
    0x2f: {"name": "FillMapRect",         "fmt": "BBBBwwww","desc": "Fill a map rectangle: width, height, byte 3 (never read), indirect mask, layer, x, y, value (s16; not clipped to the map; layouts.py)"},
    0x30: {"name": "SetSkipMode",         "fmt": "B",      "desc": "FC byte 0x5b0 (message skip mode) = byte≠0 (ARM); retail packets are 3 bytes, the last never read"},
    0x31: {"name": "ResetMessageMode",    "fmt": "",       "desc": "FC bytes 0x5b0 / 0x5b1 (skip mode, map name shown) = 0; SetMessageNextMode(0) (ARM)"},
    0x32: {"name": "WaitFrames",          "fmt": "w",      "desc": "Wait (kind 1) s16 frames: resumes that many field frames later, <= 0 the next frame (ARM, scheduler)"},
    0x34: {"name": "BGMFade",             "fmt": "BBw",    "desc": "[kind, wait, frames s16]: SoundCtrlClass::BGMFadeSet(kind, frames); wait≠0 → wait kind 0xb for frames (ARM)"},
    0x35: {"name": "PlayBGM",             "fmt": "Bw",     "desc": "[indirect, id s16]: id < 100 → ReserveBGM(id) and FC+0xdc58 (the map's current BGM, GetMapData(7)) = id; else nothing (ARM)"},
    0x36: {"name": "PlaySE",              "fmt": "Bw",     "desc": "[indirect, id s16]: SoundCtrlClass::ReserveSE(id) (ARM)"},
    0x37: {"name": "StopBGM",             "fmt": "",       "desc": "FC+0xdc58 = 0, ReserveBGM(0) (ARM)"},
    0x38: {"name": "PlaySEDefault",       "fmt": "",       "desc": "ReserveSE(0) (ARM)"},
    0x39: {"name": "SetMapData8",         "fmt": "B",      "desc": "FC+0xae8 = byte: map-header field GetMapData(8) (LoadMap restores it from +0xaec) (ARM)"},
    0x3a: {"name": "SetMapData1",         "fmt": "B",      "desc": "FC+0xad0 = byte: map-header field GetMapData(1) (LoadMap restores it from +0xad4) (ARM); retail packets are 3 bytes, the last never read"},
    0x3b: {"name": "YesNoDialog",         "fmt": "wBw",    "desc": "[msg s16, flags, no-block s16]: SetMessageYesNo, SetDivergeInfo(0, f>>1&1, 2, f>>3&1), params (next block, no-block, no-block), StartMessageSelect, DelTrigger(-1); wait kind 4, mode 0x20101 (ARM)"},
    0x3c: {"name": "MultiChoiceDialog",   "fmt": "BB*",    "desc": "Choice select: flags, N, then N×(value s16, target block s16); cancel → next block; wait kind 5, mode 0x20101 (ARM)"},
    0x3d: {"name": "ScriptIf",            "fmt": "B*",     "desc": "If-NOT-goto: mask@1, left ref(b3,w4,w6,L8), right ref(b13,w14,w16,L18), op w@22, target block w@24; jumps when condition FAILS"},
    0x3f: {"name": "Jump",                "fmt": "w",      "desc": "Unconditional jump to script block (s16); frame words 4..6 = (1, block, 0) (ARM)"},
    0x40: {"name": "RandomJump",          "fmt": "B*",     "desc": "Jump to block w@(2+2*Rand(N)) of the N-entry s16 list (GameClass::Rand; N=0 → the first) (ARM)"},
    0x41: {"name": "MapChange",           "fmt": "B*",     "desc": "Warp: mask@1 then 5 BE words map,layer,x,y,dir (mask bit=operand is var index; SetMapChangeSelect)"},
    0x42: {"name": "ChangeViewMode",      "fmt": "",       "desc": "Toggle the 2D/3D view (no operands)"},
    0x43: {"name": "SetOblique",          "fmt": "BBBB",   "desc": "Set oblique / isometric camera angle"},
    0x4f: {"name": "OpenShop",            "fmt": "BWWWBB*", "desc": "Shop (FieldClass::ScriptShop): [1] type 0 items / 1 magic, [2..3] title message id, [4..5] ignored, [6..7]/[8] unused, [9] count, [10..] 64 BE id slots (formats/shops.md)"},
    0x50: {"name": "StartBattle",         "fmt": "BWBWBWBWBWBWBW", "desc": "FieldClass::ScriptEncount (c:120374) -- 22 bytes: 7 x (u8 indirect flag + u16-BE value). p0=formation id -> LoadFormation, p1/p2=battle bg pair, p3=FORCED INITIATIVE 1 preemptive / 2 sneak attack / 3 back attack (start_flags |= {1,2,4}; corrected 2026-09-28 -- it is not a transition effect), p4/p5=bgm (p4==p5 keeps current: BC+0x7dd4 bit2), p6=flags (bit0 CLEAR -> start_flags bit4 = ESCAPE FORBIDDEN, bit1 -> BC+0x7dd4 bit1 = defeat allowed, i.e. no Game Over). indirect!=0 means the value is a bank-2 variable index (FieldClass+0xe9ac); the u16 is read sign-extended (GetBuffToWord). ARM-verified: ffd/field/handover.py. This is the ONLY entry point to battle in the Android build. Retail packets are 23 bytes: one trailing byte after the seven operands that ScriptEncount never reads (decompile; ARM 2026-12-08 on the 1.1.9 and 1.2.0 libraries, `tools/handover_oracle.py trailing`)"},
    0x51: {"name": "OpenItemBag",         "fmt": "",       "desc": "Wait kind 0x14, next mode 0x30005 (item bag) (ARM)"},
    0x52: {"name": "ReadString",          "fmt": "*",      "desc": "Byte 1 = n, n bytes skipped; no effect (DEC; no retail use)"},
    0x53: {"name": "SetConnectCertify",   "fmt": "B*",     "desc": "SetConnect(type 1, scenario −1): the connect pause (mode 0x50000); not a network check (DEC; no retail use)"},
    0x54: {"name": "EndField",            "fmt": "",       "desc": "Frame words 14..16 = (1, 0x100000, 1): next mode 0x100000 without a wait kind (ARM); ModeEnd → 0x101000 → SetWipe(1, 0, 0): TitleScene (DEC). Formerly 'WaitBattle'"},
    0x55: {"name": "MovePlayer",          "fmt": "Bwwwww", "desc": "Move the player: indirect mask, map, layer, x, y, facing (s16 words; layouts.py). FC+0xdc10 = map; SetCharaPosition sets z = 0 without clamping; wait kind 0x14, mode 0x30006 → StartSaveScene(5), the clear save"},
    0x57: {"name": "ScriptEnd",           "fmt": "",       "desc": "Script frame words 4..6 = (4, 0, 0): end (ARM)"},
    0x5a: {"name": "ChangeNPCSprite",     "fmt": "BBBBBBBB","desc": "Change actor graphic: source mode (0 operands, 1 character, 2 party slot, 3 actor), apply mask (bits 0-3), indirect mask (bits 0-4), actor, source value, image id, variant, animation type (layouts.py)"},
    0x5e: {"name": "DungeonReset",        "fmt": "Bwwww",  "desc": "GameClass::DegeonReset(a,b,c,d) from operands a,d,b,c (mask bits 0..3 → bank-2 var) → GameClass+0x25348..54, saved at record 0x3ad4 (ARM)"},
    0x61: {"name": "SetConnect",          "fmt": "BB",     "desc": "SetConnect: FC+0xfca0 = a, +0xfca4 = b, SetConnect(b, a); wait kind 10 [Android]"},
    0x64: {"name": "SetMapFlags",         "fmt": "WW",     "desc": "u16 selector mask, u16 flag values (ARM). Selector 5 maps flag 0x100 to camera clamp FC+0xdc30; selector bits and value bits are different."},
    0x66: {"name": "CallEvent",           "fmt": "BBww",   "desc": "[_, mask, event s16, script s16] (mask bits 0/1 → bank-2 var): frame words 7..10 = (1, EventIDToIndex(event), script, 0). Common pool = map 10000: 0x101 battle launcher, 0x103 spawn, 0x104 warp (ARM)"},
    0x67: {"name": "WaitKey",             "fmt": "l",      "desc": "Wait (kind 2) for a key: value = bank<<24 | var<<8 | key mask; pressed & mask is stored in the variable, the wait ends when non-zero (ARM, scheduler)"},
    0x68: {"name": "StartEntityAction",   "fmt": "BBBB*",  "desc": "Start NPC action sequence: actor u8 (flags bit 2 → bank-2 var), mode u8, flags (bits 0-1 → start flags << 12), n, n command bytes (32-entry buffer, copy unbounded); layouts.py"},
    0x69: {"name": "WaitEntityAction",    "fmt": "",       "desc": "Wait for the event's actor action to finish (no operands; layouts.py)"},
    0x6b: {"name": "BulkSetVars",         "fmt": "bB*",    "desc": "SetVariable for n (s16 idx, s32 value) pairs of bank b1 (0..5, bank-5 specials; other banks: nothing); warp idiom sets var0=map,2=x,3=y,4=dir (ARM)"},
    0x6c: {"name": "NameInput",           "fmt": "wwBB",   "desc": "SetMenuNameInput(a, b, c, d); wait kind 0x14, next mode 0x30003 (ARM)"},
    0x6d: {"name": "LearnForgetJob",      "fmt": "BBB",    "desc": "[_, job, flags]: bit0 LearnJob (jobs 0..19) / ForgetJob (unchecked) on GameClass+0x21524 (ARM)"},
    0x6e: {"name": "SetFogColor",         "fmt": "L",      "desc": "FC+0xf9d0 = 0xRRGGBB, the 3D fog colour (Set3DFog) (ARM)"},
    0x6f: {"name": "MergePartyData",      "fmt": "",       "desc": "GameClass::MargePartyData: gil of bags 1+2 into bag 0 (cap 99 999 999), items merged (cap 99, type 0x19 dropped) and all bags re-sorted, learned magic / ability tables OR-ed into bag 0; bag 0 in use (ARM, events.md \"Party-data ops\")"},
    0x70: {"name": "SetAppFlags",         "fmt": "ww",     "desc": "GameClass+0x3447c bits 0..10: every bit set in the mask (w3) takes the bit of the value (w1) (ARM)"},
    0x71: {"name": "SetPartyConfig",      "fmt": "BBB",    "desc": "Party side / item bag: [flags, side, bag]; flags bit0 → SetUsePartyNumber(side) + InitControlMember, bit1 → SetUseItemBagNo(bag) (MoveScript fx:~126978; ARM, events.md)"},
    0x72: {"name": "SetMapZoom",          "fmt": "BBBB",   "desc": "Set map zoom level"},
    0x73: {"name": "AddJP",               "fmt": "BBB",    "desc": "[flags, member, amount]: bit0 every member 0..23, bit2 member indirect, bit3 amount indirect; JP (+0xc0) = clamp(JP + amount, 0, 255) for members with +0xbc bit0 (ARM)"},
    0x74: {"name": "SetEncountEffect",    "fmt": "Bw",     "desc": "[effect, s16 ignored]: FieldClass+0xfb8c.. from the 4-entry .so tables (times·3/2, fade start, flags) (ARM)"},
    0x75: {"name": "PlayJingle",          "fmt": "Bw",     "desc": "[indirect, id s16]: SoundCtrlClass::ReserveJINGLE(id) (ARM)"},
    0x76: {"name": "ShowHelpDialog",      "fmt": "BBB",    "desc": "[flag, a, b]: MenuClass::SetHelpDialog(a, b, flag≠0); wait kind 0x14, next mode 0x30004 (ARM)"},
    0x77: {"name": "OpenTextBox",         "fmt": "B",      "desc": "FC+0xfca8 = 0; wait kind 0x16 (mode 0x20100) or, byte≠0, kind 0x17 (mode 0x60000) (ARM)"},
    0x78: {"name": "WaitMessage",         "fmt": "B",      "desc": "While IsMessageActive: wait kind 8 (mode 0x20100) or, byte≠0, kind 0x17 (mode 0x60001); else nothing (ARM)"},
    0x79: {"name": "SetNPCName",          "fmt": "Bw",     "desc": "Copy message data (s16 id) into member record n's name (n unchecked) (layouts.py)"},
    0x7a: {"name": "SetCharaFlags",       "fmt": "BBL*",    "desc": "Change actor properties: indirect bit, actor, descriptor u32 (bits 0-7 optional bytes present, 8-18 flags changed, 19-29 their values), then the optional bytes in bit order (layouts.py)"},
    0x7b: {"name": "SetPartyMemory",      "fmt": "BBw",    "desc": "[flags, index, value s16]: Recollect memory counters GameClass+0x4deb4: bit0 all 5, bit1 absolute else relative, bit2 index indirect, bit3 value indirect; clamp 10..255; SetMemberEquipStatus for members 0..7 per counter (ARM)"},
    0x7c: {"name": "SetMemberLevel",      "fmt": "BBw",    "desc": "[flags, member, level s16]: bit0 the current party (slots 0..7), bit1 absolute else relative, bit2 member indirect, bit3 level indirect; GameClass::SetLV (level byte, EXP from the table, SetJobStatus, HP/MP caps) (ARM)"},
    0x96: {"name": "SetScreenFilter",     "fmt": "BLLBBwLL", "desc": "[kind, colour u32 0xRRGGBBAA, strength f32 bits, b10, b11, w12, l14, f18 bits] (22-byte block, every retail use): FC+0xdb88 kind (0 off, 1 side curtains, 2 vignette circle), +0xdb8c colour, +0xdb90 strength (> 1: a second pass) — DrawScreenFilter; +0xdb94/+0xdb95 = b10/b11 != 0, +0xdb98 = w12 != 0, +0xdb9c = l14, +0xdba0 = f18 are written and never read (MoveScreenFilter is empty). Was mislabelled AnimConfig with an 11-byte fmt (ARM, maps.md \"Over the screen\") [Android]"},
    0xa0: {"name": "AddButton",           "fmt": "BBwwwwwBB","desc": "[id, bank, msg s16, x, y, w, h s16, b13, b14]: AddScriptButton(id, GetMessageData(bank, msg), x, y, w, h, b13≠0, b14≠0) (ARM)"},
    0xa1: {"name": "RemoveButton",        "fmt": "B",      "desc": "RemoveScriptButton(id) (ARM)"},
    0xaa: {"name": "OpenWorldMap",        "fmt": "",       "desc": "Wait kind 0x14, next mode 0x30007 (ARM) → MenuInit(0x10): the World Map (ffd.menus.world_map; DEC). Formerly 'OpenSpecialMenu'"},
    0xab: {"name": "SetMemberField58",    "fmt": "Bww",    "desc": "[mask, member s16, value s16]: member +0x58 = value (no bounds check; saved at record 0x17aa) (ARM; no retail use)"},
}


def _decode_event_operands(opcode: int, args: bytes):
    """
    Pretty-print a packed operand byte string using the per-opcode `fmt`
    grammar from EVENT_SCRIPT_OPCODES. Returns a list of human-readable
    field strings like ['B=0x05', 'W=0x0103', 'L=0x00000010']; '*' eats
    the remaining bytes as a single hex blob.
    """
    info = EVENT_SCRIPT_OPCODES.get(opcode)
    fmt = (info or {}).get("fmt", "*")
    out, p = [], 0
    n = len(args)
    for ch in fmt:
        if p >= n:
            break
        if ch in "B.":
            out.append(f"B=0x{args[p]:02x}");                              p += 1
        elif ch == "b":
            v = args[p] if args[p] < 0x80 else args[p] - 0x100
            out.append(f"b={v}");                                          p += 1
        elif ch == "W":
            if p + 2 > n: break
            out.append(f"W=0x{(args[p]<<8)|args[p+1]:04x}");               p += 2
        elif ch == "w":
            if p + 2 > n: break
            u = (args[p] << 8) | args[p+1]
            s = u if u < 0x8000 else u - 0x10000
            out.append(f"w={s}");                                          p += 2
        elif ch == "L":
            if p + 4 > n: break
            v = (args[p]<<24) | (args[p+1]<<16) | (args[p+2]<<8) | args[p+3]
            out.append(f"L=0x{v:08x}");                                    p += 4
        elif ch == "l":
            if p + 4 > n: break
            u = (args[p]<<24) | (args[p+1]<<16) | (args[p+2]<<8) | args[p+3]
            s = u if u < 0x80000000 else u - 0x100000000
            out.append(f"l={s}");                                          p += 4
        elif ch == "*":
            out.append("*=" + args[p:].hex())
            p = n
            break
    # Trailing bytes not covered by fmt
    if p < n:
        out.append("+" + args[p:].hex())
    return out


def disassemble_script_block(data: bytes, version: str = "mobile") -> str:
    """
    Disassemble a single script block (one length-prefixed event command).
    data[0] = opcode, data[1..] = raw argument bytes.

    Format used by both Mobile (``i.b([B[I)V`` = class_10.method_482 / per-NPC array) and
    Android (FieldClass::MoveScript / LoadEventData length-prefixed list).
    """
    if not data:
        return "  (empty block)"
    opcode = data[0] & 0xFF
    args   = data[1:]
    info   = EVENT_SCRIPT_OPCODES.get(opcode)
    name   = (info or {}).get("name", "???")
    arg_hex = " ".join(f"{b:02x}" for b in args) if args else "(no args)"

    decoded = _decode_event_operands(opcode, args) if info else []
    detail = ("  ; " + ", ".join(decoded)) if decoded else ""

    # Add the highest-value semantic notes on top of generic field decode
    try:
        if opcode == 0x00 and len(args) >= 5:
            msg_id = (args[0] << 8) | args[1]
            detail += f"  ; msg_id={msg_id}"
        elif opcode == 0x01 and len(args) >= 2:
            msg_id = (args[0] << 8) | args[1]
            detail += f"  ; msg_id={msg_id} (positioned/cinematic text)"
        elif opcode in (0x35, 0x36, 0x75) and len(args) >= 3:
            track_id = (args[1] << 8) | args[2]
            detail += f"  ; track={track_id}"
        elif opcode == 0x3f and len(args) >= 2:
            offset = (args[0] << 8) | args[1]
            detail += f"  ; -> block {offset}"
        elif opcode == 0x40 and len(args) >= 3:
            n = args[0]
            tgts = [(args[1 + 2*i] << 8) | args[2 + 2*i]
                    for i in range(n) if 2 + 2*i < len(args)]
            detail += f"  ; random -> blocks {tgts}"
        elif opcode == 0x41 and len(args) >= 11:
            mask = args[0]
            ws = [(args[1 + 2*i] << 8) | args[2 + 2*i] for i in range(5)]
            ind = ["var" if (mask >> i) & 1 else "" for i in range(5)]
            detail += (f"  ; map={ind[0]}{ws[0]} layer={ind[1]}{ws[1]} x={ind[2]}{ws[2]}"
                       f" y={ind[3]}{ws[3]} dir={ind[4]}{ws[4]}")
        elif opcode == 0x3d and len(args) >= 0x19:
            # ScriptIf (FieldClass::ScriptIf): jump to target when cond FAILS.
            b = bytes([opcode]) + bytes(args)
            mask = b[1]
            lt, lp, lk = b[3], (b[4] << 8) | b[5], (b[6] << 8) | b[7]
            li = (b[8] << 24) | (b[9] << 16) | (b[10] << 8) | b[11]
            rt, rp, rk = b[0xd], (b[0xe] << 8) | b[0xf], (b[0x10] << 8) | b[0x11]
            ri = (b[0x12] << 24) | (b[0x13] << 16) | (b[0x14] << 8) | b[0x15]
            op = (b[0x16] << 8) | b[0x17]
            tgt = (b[0x18] << 8) | b[0x19]
            OPS = {0: "==", 1: "!=", 2: ">", 3: "<", 4: ">=", 5: "<=",
                   6: "&", 7: "!both", 8: "!="}
            REF = {1: "flag", 2: "bool", 3: "var", 4: "chara", 5: "party",
                   6: "event", 7: "item", 8: "battle", 9: "imm", 10: "imm",
                   0xb: "etc", 0xe: "mappos", 0xf: "rand", 0x11: "map",
                   0x12: "encount"}

            def _ref(t, p2, k, i):
                nm = REF.get(t, f"t{t}")
                if t in (9, 10):
                    return str(i)
                return f"{nm}({p2},{k},{i})"
            detail += (f"  ; ifnot {_ref(lt, lp, lk, li)} {OPS.get(op, '?')} "
                       f"{_ref(rt, rp, rk, ri)} -> block {tgt}")
        elif opcode == 0x50 and len(args) >= 21:
            names = ["formation", "bg", "bg_water", "initiative", "bgm", "bgm_cmp",
                     "flags"]
            parts = []
            for i, nm in enumerate(names):
                ind = args[3 * i]
                val = (args[3 * i + 1] << 8) | args[3 * i + 2]
                parts.append(f"{nm}={'var' if ind else ''}{val}")
            detail += "  ; " + " ".join(parts)
        elif opcode == 0x03 and len(args) >= 15:
            REF = {0: "op", 1: "flag", 2: "bool", 3: "var", 4: "chara",
                   5: "party", 6: "event", 7: "item", 8: "battle", 9: "imm",
                   10: "imm", 0xb: "etc", 0xe: "mappos", 0xf: "rand",
                   0x11: "map", 0x12: "encount"}
            CALC = {0: "=", 1: "+=", 2: "-=", 3: "*=", 4: "/=", 5: "%=",
                    6: "&=", 7: "|=", 8: "^="}
            tgt, mask = args[0], args[1]
            vt = (args[2] << 8) | args[3]
            vi = (args[4] << 8) | args[5]
            op = (args[6] << 8) | args[7]
            p2 = (args[8] << 8) | args[9]
            k = (args[10] << 8) | args[11]
            i = (args[12] << 24) | (args[13] << 16) | (args[14] << 8) | args[15]
            nm = REF.get(tgt, f"t{tgt}")
            rhs = str(i) if tgt in (9, 10) else f"{nm}({p2},{k},{i})"
            detail += (f"  ; var[{vt}][{vi}] {CALC.get(op, f'op{op}')} {rhs}"
                       + (f"  (indirect mask 0x{mask:02x})" if mask else ""))
        elif opcode == 0x3c and len(args) >= 2:
            n = args[1]
            pairs = [((args[2 + 4*i] << 8) | args[3 + 4*i],
                      (args[4 + 4*i] << 8) | args[5 + 4*i])
                     for i in range(n) if 5 + 4*i < len(args)]
            detail += f"  ; choices (value->block): {pairs}"
    except (IndexError, TypeError):
        pass

    return f"  {opcode:02X}  {name:<26} | {arg_hex}{detail}"

"""Battle-script opcode table (``BattleClass::BattleScriptExec``).

Every entry below was read from the handler for that opcode in
``BattleScriptExec`` (Functions export ``libjniproxy_c.c`` ~68793-70590;
ELF VA 0x38c4d8, 10,320 bytes).  The dispatch is a 255-entry u16 jump table
at ELF VA 0x31812c indexed by ``opcode-1``: exactly **70** opcodes have a
handler; opcode 0x00 and the other 185 values share one default path which
**ends the script frame** (same as 0xFF).  The instruction lengths below are
therefore *engine facts*, and they were cross-checked by disassembling all
840 distinct retail records: no unknown opcode is ever reached and every
branch lands on an instruction boundary (see docs/formats/battle_scripts.md).

Operand encoding: bytes are unsigned; ``s16`` = ``GetBuffToWord`` (big-endian,
**sign-extended** — ARM ``ldrsb``+``bfi`` @ VA 0x382114); ``s32`` =
``GetBuffToLong`` (big-endian).  ``rel`` = s16 branch displacement relative to
the address of the displacement word itself.

Flow kinds:
    next    continue with the following instruction
    jump    unconditional relative jump (0x01)
    cond    0x09: condition TRUE -> fall through past the rel word;
            condition FALSE -> jump to rel
    yield   set a wait bit / state, save PC after the instruction, return 1
            (the scheduler resumes the frame when BattleClass::IsBtlWait clears)
    action  0x64/0x65: if BSC_SetAction succeeds the frame yields (the action
            is now queued); otherwise execution continues
    return  save PC after the instruction and return 0 **without** a wait bit
            (the frame stays on the stack; used for phase changes / menus)
    end     pop the script frame
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class OpSpec:
    op: int
    name: str
    operands: Tuple[Tuple[str, str], ...]   # (field, type) after the opcode byte
    flow: str = "next"
    doc: str = ""
    confidence: str = "HIGH"                # of the *semantics*; lengths are all HIGH

    @property
    def length(self) -> int:
        return 1 + sum({"u8": 1, "s16": 2, "s32": 4, "rel": 2}[t] for _, t in self.operands)


def _op(op, name, operands=(), flow="next", doc="", confidence="HIGH"):
    return OpSpec(op, name, tuple(operands), flow, doc, confidence)


U8, S16, S32, REL = "u8", "s16", "s32", "rel"

OPCODES: Dict[int, OpSpec] = {o.op: o for o in [
    _op(0x00, "END", flow="end",
        doc="End of script: pop the frame (also every opcode without a handler)."),
    _op(0x01, "JMP", [("rel", REL)], "jump", "Unconditional relative jump."),
    _op(0x02, "WAIT", [("frames", U8)], "yield",
        "wait_frames = max(wait_frames, n); wait bit 0x002; yield."),
    _op(0x03, "BGM", [("bgm", U8)], doc="SoundCtrl::ReserveBGM(bgm, false)."),
    _op(0x04, "BGM_0", doc="SoundCtrl::ReserveBGM(0, false) (BGM id 0; likely 'stop').",
        confidence="MEDIUM"),
    _op(0x05, "SE", [("se", U8)], doc="SoundCtrl::ReserveSE2(se)."),
    _op(0x06, "SE_0", doc="SoundCtrl::ReserveSE2(0).", confidence="MEDIUM"),
    _op(0x07, "FLAG", [("bank", U8), ("key", S16), ("mode", U8)],
        doc="flag[bank][key]: mode 0 set, 1 clear, 2 toggle, other = rewrite unchanged."),
    _op(0x08, "CALC", [("dst_bank", U8), ("dst_key", S32), ("calc", U8),
                       ("src_bank", U8), ("src_key", S32)],
        doc="value[dst] = value[dst] <calc> value[src]; calc 0 '=' 1 '+' 2 '-' 3 '*' "
            "4 '/' 5 '%' 6 min 7 max 8 abs(src); >8 writes dst back unchanged. Division/modulo "
            "by zero yields 0. Writes to bank 0 (immediate) are ignored."),
    # 0x09 IF is variable (see IF_SUBOPS)
    _op(0x0A, "TARGET", [("mode", U8)],
        doc="BSC_SetTarget(mode): build the target list for the selected actor "
            "(see TARGET_MODES)."),
    _op(0x0B, "SELECT", [("kind", U8), ("indirect", U8), ("id", S16)],
        doc="selected actor = BSC_SearchCharacter(kind, id) (id = battle_var[id] if "
            "indirect); -1 when not found (most later ops then no-op)."),
    _op(0x0C, "MSG", [("msg", S16), ("hold", U8)],
        doc="Top message = BattleClass+8 string table[msg]. hold=0: timed "
            "(max(1, msg_speed*40/16) ticks); hold!=0: stays until closed/waited."),
    _op(0x0D, "MSG_CLOSE", doc="Hide the top message (BattleClass+0x7c6c = 0)."),
    _op(0x0E, "MSG_WAIT", flow="yield",
        doc="Wait for the top message (bit 0x100); an open-ended message is first "
            "given the default timed duration."),
    _op(0x0F, "BOTTOM_MSG", [("msg", S16)], doc="StartBottomMessage(table[msg])."),
    _op(0x10, "BOTTOM_MSG_END", doc="Free the bottom-message list (+0x7d80) and mark it done."),
    _op(0x11, "BOTTOM_MSG_WAIT", flow="yield", doc="Wait for the bottom message (bit 0x200)."),
    _op(0x15, "ANIM", [("anim", U8), ("hold", U8)],
        doc="Selected actor: MtxAnmCtrl::SetAnimeID(anim) (0xFF = SetChrWaitAnim); "
            "obj+0x40 = hold!=0."),
    _op(0x16, "PAL_FX", [("who", U8), ("kind", U8), ("color", U8)],
        doc="kind 0 palette fade / kind 1 palette rotate, to GameClass::_color_tbl[color]; "
            "who 0 = selected actor, 1 = current targets."),
    _op(0x17, "PAL_RESET", [("who", U8)], doc="BSC_SetPaletteNormal(who) (selector, see SELECTORS)."),
    _op(0x18, "FADE", [("layer", U8), ("color", U8), ("p3", U8), ("p4", U8),
                       ("count", U8), ("p6", U8)],
        doc="layer 0: fade block @+0x50; 1: screen fade block @+0xa8 "
            "(color=_color_tbl[color], +0xb4=p3, +0xb8=p4, count, p6!=0 -> mode 7 "
            "else 3); 2: SetBtlBgFadeEvent(color, p4, count)."),
    _op(0x19, "FADE_CLEAR", [("layer", U8)], doc="Clear fade layer 0/1/2."),
    _op(0x1A, "FADE_WAIT", [("layer", U8)], "yield",
        "Wait for fade layer 0 (bit 0x10), 1 (0x20) or 2 (0x400); other = plain yield."),
    _op(0x1B, "EFFECT", [("spread", U8), ("hit_only", U8), ("kind", U8), ("effect", S16),
                         ("p6", U8), ("p7", U8)],
        doc="BSC_SetEffect(kind -> EffectPlay type kind+1, effect, from frame.attacker, "
            "to frame.target (spread 0) or every current target (spread 1)); "
            "hit_only: skip targets whose BTLACT+0xbc & 0x3f0 == 0. kind 1 + effect "
            "0x1000 = thrown-item effect. p7 < 0 -> 7.", confidence="MEDIUM"),
    _op(0x1C, "EFFECT_WAIT", flow="yield", doc="Wait for effects (bit 0x008)."),
    _op(0x1D, "WAIT_EFFECT", [("p1", U8), ("value", S16), ("p4", U8)],
        doc="Selected actor's waiting effect: BTLACT+0x190 = p1+1 (bank), +0x194 = value "
            "(entry), +0x198 = p4 (variant). SetChrWaitMotion / SetChrWaitAnim play "
            "EffectPlay(bank, entry, actor, none, variant, 7, weapon) into +0x188 while it is "
            "empty and the bank > 0; ClsWaitEffect stops it and zeroes +0x190..+0x198. "
            "No retail use. (Was ACTOR_EVENT.)", confidence="MEDIUM"),
    _op(0x1E, "SET_ROLE", [("which", U8), ("kind", U8), ("indirect", U8), ("id", S16)],
        doc="frame.attacker (which 0) / frame.target (which !=0) = index of "
            "BSC_SearchCharacter(kind, id); unchanged if not found. Used by EFFECT."),
    _op(0x32, "SHAKE", [("p1", U8), ("p2", U8), ("p3", U8)],
        doc="Start screen shake (BattleClass+0xe4..+0xfc).", confidence="MEDIUM"),
    _op(0x33, "SHAKE_STOP", doc="Stop screen shake.", confidence="MEDIUM"),
    _op(0x34, "LOAD_BG", [("bg", U8), ("variant", U8)],
        doc="Load battle background btlbg{bg}_{variant}.dat (mid-battle BG change)."),
    _op(0x35, "ENEMY_MODEL", [("model", S16), ("variant", U8), ("flag", U8)], "yield",
        "Selected ENEMY: SetBtlEnemyModel(model, variant) + action 0x15 (transform); "
        "yields when applied, otherwise continues."),
    _op(0x36, "BG_EFFECT", [("mode", U8), ("slot", U8), ("kind", U8), ("value", S16), ("p6", U8)],
        doc="mode 0: SetBtlBgEffect(slot, table@0x3187c8[kind], value, p6); "
            "mode !=0: stop BG effect slot.", confidence="MEDIUM"),
    _op(0x37, "STATUS_BITS", [("field", U8), ("mask", S32), ("mode", U8)],
        doc="Selected actor status/attribute word[field] |= mask (mode 0) or &= ~mask "
            "(mode 1). Fields as IF STATUS (see STATUS_FIELDS)."),
    _op(0x38, "PLAYER_MODEL", [("model", S16), ("p3", U8), ("p4", U8)],
        doc="Selected PLAYER: override battle model (member+0xb0..0xb5), reload model."),
    _op(0x3C, "PLAY_ACTION_1D", flow="yield",
        doc="Selected actor: SetStartAction(0x1d); yield.", confidence="MEDIUM"),
    _op(0x3D, "JOIN_PARTY", [("chara", U8)],
        doc="Mid-battle party join: first empty party slot gets character `chara` "
            "(FieldClass::SetPartyMember + SetBtlPlayerParam), unless already present."),
    _op(0x47, "TARGET_SAVE", [("slot", U8)], doc="BSC_TargetSave(slot<9)."),
    _op(0x48, "TARGET_LOAD", [("slot", U8)], doc="BSC_TargetLoad(slot<9)."),
    _op(0x50, "MOVE", [("mode", U8), ("x", S16), ("y", S16), ("speed", U8)],
        doc="Selected actor: mode 0 relative move, 1 MoveBasePos, 2 MoveActionPos, "
            "3 absolute move."),
    _op(0x51, "NOP3", [("p1", U8), ("p2", U8), ("p3", U8)], doc="No effect (skips 3 bytes)."),
    _op(0x52, "MOVE_WAIT", flow="yield", doc="Wait until objects stop moving (bit 0x004)."),
    _op(0x53, "SET_POS", [("mode", U8), ("x", S16), ("y", S16)],
        doc="Selected actor base position: mode 0 relative to current, 1 default "
            "row position + offset, 2 absolute."),
    _op(0x64, "ACTION", [("type", U8), ("id", S16)], "action",
        "BSC_SetAction(type, id): type 0 command ability, 1 magic, 2 item, 3 none. "
        "Targets come from the list built by TARGET, else from the data's target class."),
    # 0x65 ACTION_RANDOM is variable
    _op(0x66, "ATTACK_EFFECT", [("p1", U8), ("value", S16), ("p4", U8)],
        doc="Attack-effect override: BattleClass+0x81a8 = 1, +0x81ac = p1+1 (bank), "
            "+0x81b0 = value (entry), +0x81b4 = p4 (variant). While +0x81a8 is set, "
            "PlayAttackEffect plays this instead of bank 4 / weapon item+0x58 - 1 / item+0x5a. "
            "(Was EVENT_PARAM.)"),
    _op(0x67, "ATTACK_EFFECT_CLEAR", doc="BattleClass+0x81a8 = 0: weapon attack effects again. "
        "(Was EVENT_PARAM_CLEAR.)"),
    _op(0x68, "COMMAND", [("command", U8)], "end",
        "Selected actor: flush queued actions, SetCommand(command), then END the frame."),
    _op(0x69, "CLEAR_COMMAND", doc="Selected actor: ClearCommand, ClsChrGuard, clear "
        "wait-state bits, InitATBWait."),
    # 0x6E ATTACK is variable
    _op(0x6F, "POWER", [("indirect", U8), ("percent", S16)],
        doc="Selected actor BTLACT+0xa8 (action power %) = value (var[value] if indirect == 1). "
            "ATTACK sub-ops 0-3 reset it to 100."),
    _op(0x70, "POWER_RESET", doc="Selected actor BTLACT+0xa8 = 100."),
    _op(0x71, "ATTACK_MODS", [("element", U8), ("race", U8), ("status", S16)],
        doc="Selected actor BTLACT+0xac = element override, +0xb0 = race-killer override, "
            "BSC_SetAttackStatus(status); BattleClass+0x81c8 = status (re-applied by the next "
            "ACTION via BSC_SetAction).  ATTACK sub-ops 0-2 clear +0xac/+0xb0 and the attack-status "
            "bits afterwards, so mods meant for a later ATTACK must be set after it.  (Operands "
            "were p1/p2 before 2026-09-22.)"),
    _op(0x72, "ATTACK_MODS_CLEAR", doc="Selected actor +0xac = +0xb0 = 0, BSC_ClearAttackStatus "
        "(state &= 0xffff1fff, act &= 0xfffb071f); BattleClass+0x81c8 = 0."),
    _op(0xD2, "PAL_FADE", [("who", U8), ("color", U8), ("p3", U8), ("p4", U8), ("p5", U8)],
        doc="BSC_SetPaletteFade(who, _color_tbl[color], p3, p4, p5!=0)."),
    _op(0xDC, "SHOW", [("who", U8)], doc="Draw flag on (obj+0x8e = 1) for selector `who`."),
    _op(0xDD, "HIDE", [("who", U8)], doc="Draw flag off (obj+0x8e = 0) for selector `who`."),
    _op(0xE6, "ACTOR_ORDER", [("value", U8)],
        doc="Selected actor obj+0x160 = value (0xFF = party slot+2, or 1).",
        confidence="LOW"),
    _op(0xF0, "BATTLE_END", flow="return",
        doc="Request phase 6 (BattleScaduleEnd: fade out, EndBattle — the normal "
            "script-driven end, e.g. scripted boss exits)."),
    _op(0xF1, "SCENE_4", flow="return", doc="BattleClass+0x6dec = 4 (scene 4 = EndBattle) immediately."),
    _op(0xF2, "BATTLE_PHASE_5", flow="return",
        doc="Request phase 5 (BattleScadule case 5).", confidence="MEDIUM"),
    _op(0xF3, "AUTO_OFF", doc="Auto-battle off: clears the battle UI's Auto toggle "
        "(menu+0x12 = 0), which BattleMain copies into BC+0x6e35 each frame. (Was F3.)"),
    _op(0xF5, "DAMAGE_PHASE", flow="yield",
        doc="Request the commit step: the resolved list BC+0x7e9c is rebuilt from the "
            "target list (a reflected target's alternate replaces it), BC+0x7db1 = "
            "BC+0x6e7d (wait for the numbers), BC+0x7db0 = 1 -> DamageActionExec on the "
            "next frame shows the pending numbers and commits them (battle_resolution.md "
            "§8.6); yield.  (Was RESTORE_TARGETS before 0.10.0.)",
        confidence="HIGH"),
    _op(0xF6, "APPLY", flow="yield",
        doc="Request the apply step: unless a script holds it (BC+0x6e7c), BC+0x7db4 = 1 "
            "-> ReflectionDamage on the next frame (HP / status applied, deaths).  Death "
            "scripts kill other monsters with param[hp] = 0, actor bits 0x2000 (hit) / "
            "0x200a (apply) / 0x200b (no number), DAMAGE_PHASE, APPLY; yield.  (Was F6.)",
        confidence="HIGH"),
    _op(0xF7, "RESERVE_DAMAGE", doc="ReservDamageAction: BattleClass+0x7db2 = 1. IsChrAction "
        "reports an action running until DamageActionExec clears it; its consumer "
        "StartReservDamageAction has no caller in the binary. No retail use. (Was F7.)",
        confidence="MEDIUM"),
    _op(0xFA, "EVENT_START_ON", [("who", U8)],
        doc="BSC_SetEventStartParam(who, true, false): BTLACT+0xc0 |= 0x1000000."),
    _op(0xFB, "EVENT_START_REVIVE", [("who", U8)],
        doc="BSC_SetEventStartParam(who, true, true): as FA and, for players, clears "
            "KO/stone state (0x80: HP=1)."),
    _op(0xFC, "EVENT_START_OFF", [("who", U8)],
        doc="BSC_SetEventStartParam(who, false, false): BTLACT+0xc0 &= ~0x1000000."),
    _op(0xFD, "OPEN_MENU", flow="return",
        doc="AddMenuQueue(owner); owner BTLACT+0xbc |= 0x80000; return (frame stays)."),
    _op(0xFE, "END_TURN", flow="end",
        doc="owner BTLACT+0x19c (turn counter) = 0, then as 0xFF."),
    _op(0xFF, "END_ACTION", flow="end",
        doc="End of frame. For modes other than 100: modes >=2 of a bank-0 frame "
            "re-init the owner's ATB wait (unless +0xb9 bit 2 / +0x7df1 bit 1); "
            "mode 3 (death script) then calls DeadBtlCharacter(owner)."),
]}

# ----- 0x09 IF ----------------------------------------------------------------
# Common: [0x09][sub] <sub operands> [rel s16]; condition TRUE -> skip rel.
IF_SUBOPS: Dict[int, OpSpec] = {o.op: o for o in [
    _op(0, "IF_FLAG", [("bank", U8), ("key", S16), ("invert", U8), ("clear", U8), ("rel", REL)],
        "cond", "flag[bank][key] (xor invert!=0); clear!=0 resets the flag after reading."),
    _op(1, "IF_CMP", [("a_bank", U8), ("a_key", S32), ("cmp", U8),
                      ("b_bank", U8), ("b_key", S32), ("rel", REL)],
        "cond", "value[a] <cmp> value[b]; cmp 0 == 1 != 2 < 3 <= 4 > 5 >= (signed), "
        "other = false."),
    _op(2, "IF_STATUS", [("field", U8), ("mask", S32), ("mode", U8), ("clear", U8), ("rel", REL)],
        "cond", "Selected actor status word[field]: mode 0 all mask bits set, 1 any set, "
        "2 none set, other false; clear!=0 -> BSC_SetStatus afterwards."),
    _op(3, "IF_HIT_BY", [("kind", U8), ("id", S16), ("rel", REL)],
        "cond", "Last action that hit the selected actor (written for every target by "
        "SetTargetNormalPhysicAttack/MagicAttack etc.: BTLACT+0x4f0 attacker, +0x4f8 "
        "attacker's command id, +0x4fc its magic/effect id): kind 0 command==id, "
        "1 effect==id (items resolve to their magic id, e.g. Elixir = 303), "
        "2 command==2(Item) && effect==id."),
    _op(4, "IF_EXISTS", [("kind", U8), ("indirect", U8), ("id", S16), ("rel", REL)],
        "cond", "BSC_SearchCharacter(kind, id) found and its active byte != 0."),
    _op(5, "IF_LEARNED", [("kind", U8), ("id", S16), ("rel", REL)],
        "cond", "Selected PLAYER has learned ability (kind 0) / magic (kind 1) id."),
]}
IF_DEFAULT = _op(-1, "IF_FALSE", [("rel", REL)], "cond",
                 "Unknown IF sub-op: condition false -> always jumps.")

# ----- 0x6E ATTACK --------------------------------------------------------------
# Common header: [0x6E][sub][flag u8][p3 u8][indirect u8][power s16] (7 bytes)
ATTACK_HEADER = (("sub", U8), ("flag", U8), ("p3", U8), ("indirect", U8), ("power", S16))
ATTACK_SUBOPS: Dict[int, OpSpec] = {o.op: o for o in [
    _op(0, "ATK_PHYSICAL", [("element", U8), ("race", U8), ("status", S16)], "next",
        "Normal physical attack on every resolved target: SetUseWeaponParam(actor, hand_in_use), "
        "then dmg_rate +0xa8 = power%, element override +0xac, race-killer override +0xb0, "
        "attack status (BSC_SetAttackStatus), SetTargetNormalPhysicAttack(actor, heal=flag!=0); "
        "afterwards +0xa8=100, +0xac=+0xb0=0 and the attack-status bits are cleared "
        "(ffd.battle.script_attack, ARM-verified).  (Operands were p7/p8 before 2026-09-22.)"),
    _op(1, "ATK_MAGIC", [("ind2", U8), ("base", S16), ("element", U8), ("race", U8), ("status", S16)],
        "next", "INT-based normal magic attack on every resolved target: SetTargetNormalMagicAttack("
        "actor, use_int=True, heal=flag!=0, base) — base power (var[base] if ind2 == 1) x64 scaled "
        "by INT/level, element -> BTLACT+0xac, race mask -> +0xb0, dmg_rate +0xa8 = power%, attack "
        "status (BSC_SetAttackStatus); reset afterwards as ATK_PHYSICAL. power 0 = a no-damage "
        "'touch' that only resolves the targets and marks them hit (retail: 7 of 9 sites). "
        "ARM-verified: battle_resolution.md §7.7."),
    _op(2, "ATK_MAGIC_MND", [("ind2", U8), ("base", S16), ("element", U8), ("race", U8), ("status", S16)],
        "next", "As ATK_MAGIC but MND-based (use_int=False).  (Was mislabelled ATK_MAGIC_ALL / "
        "'single=False' before 2026-09-22; retail: Runic Requiem only.)"),
    _op(3, "ATK_CAST", [("magic", S16)], "next",
        "SetActionMagicAttack: actor.magic = magic (if > 0), dmg_rate = power%; IsMagicHit + "
        "SetMagicDamage on every chosen target (reflection not applied); dmg_rate reset to 100."),
    _op(4, "ATK_FORMULA", [("stat", U8), ("spread_lo", U8), ("spread_hi", U8),
                           ("src_bank", U8), ("src_key", S32)], "next",
        "For every RESOLVED target (BC+0x7e9c list built by a previous ATTACK 0-3 / 0xF5): "
        "skipped (result bit1) when a battle actor is selected and the target is boss-class "
        "(+0xa4) vs a boss-proof attack (act bit13), off-field, Stone or KO; else v = value[src]*power/100 (selected = "
        "target while reading when p3!=0); v += v*(Rand((hi-lo)*100)+lo*100)/10000 with lo/hi "
        "SIGNED bytes; stat 0 -> pending HP (+0xc8, magnitude cap 9999, or 9999+half the "
        "excess up to 99999 with break-limit), 1 -> pending MP (+0xd0, +-999); flag!=0 heals."),
    _op(5, "ATK_STEAL", [("what", S16)], "next",
        "Selected battle actor, what > 0, for every RESOLVED target (no success roll — the "
        "script decides): 1 = gil max(1, monster gil/4) -> BC+0x7e10 + AddMoney, "
        "2 = the monster's steal item -> BC+0x7e14 + AddItem(item, 1)."),
]}
ATTACK_DEFAULT = _op(-1, "ATK_NONE", [], "next", "Unknown ATTACK sub-op: no effect.")

# ----- selectors ----------------------------------------------------------------
SEARCH_KINDS = {0: "owner", 1: "party_chara", 2: "enemy_monster", 3: "target_index"}
SELECTORS = {0: "selected", 1: "all_party", 2: "all_enemies", 3: "targets"}  # other: all actors
TARGET_MODES = {
    0: "one_party(random if none)", 1: "all_party", 2: "random_party", 3: "all_dead_party",
    4: "one_enemy", 5: "all_enemies", 6: "random_enemy", 7: "all_dead_enemies",
    8: "everyone", 9: "given", 10: "random_anyone", 11: "own_side_except_self",
    12: "random_own_side_except_self",
    0xFA: "last_attacker", 0xFB: "preset", 0xFC: "self", 0xFD: "previous_target",
    0xFE: "copy_action_targets", 0xFF: "self",
}
VALUE_BANKS = {0: "imm", 1: "actor_var", 2: "param", 3: "var", 4: "item", 5: "rand", 6: "other"}
FLAG_BANKS = {0: "actor_flag", 1: "actor_bit", 2: "btl_flag", 3: "field_flag2",
              4: "field_flag4", 5: "btl_ctrl"}
#: BSC_GetStatus / 0x37 field index -> BTLACT word of the selected actor.
#: 7 = hits received since the last counter check (CheckCounter clears it):
#:     0x001 physical hit, 0x002 magic hit, 0x004 magic effect_cat 3, 0x010 item
#:     used on me, 0x040 attacker +0xb8 bit 10, 0x080 by a player, 0x100 by an
#:     enemy, 0x200 reflected (SetNormalPhysicAttack / SetNormalMagicAttack /
#:     SetMagicDamage / ChrActionMagicUse / ReflectionDamageOne).
STATUS_FIELDS = {0: "status0(+b4)", 1: "status1(+b8)", 2: "w70", 3: "w74", 4: "w78",
                 5: "w7c", 6: "w84", 7: "hits_taken(+1a4)", 8: "w1a8", 9: "w94"}
#: Named flag keys (bank, key) — see battle_scripts.md §5.
FLAG_NAMES = {
    (1, 0x8000): "actor.no_death(+62f)",     # DeadBtlCharacter returns early (HIGH)
    (1, 0x8001): "actor.+630",               # 1 after Init/ChrActionStart/EndCommandAction (LOW)
    (1, 0x8002): "actor.leave_1hp(+631)",    # CalcMagicDmg returns 1 - target HP (MEDIUM)
    (1, 0x8003): "actor.+15c",
    (5, 0x1008): "result.victory",           # BattleClass+0x7dec bit 8 (HIGH)
    (5, 0x1009): "result.defeat",            # bit 9 (HIGH)
    (5, 0x100A): "result.escaped",           # bit 10 (HIGH)
    (5, 0x100E): "result.roster_changed",    # bit 14 (MEDIUM)
}

CMP_OPS = {0: "==", 1: "!=", 2: "<", 3: "<=", 4: ">", 5: ">="}
CALC_OPS = {0: "=", 1: "+=", 2: "-=", 3: "*=", 4: "/=", 5: "%=", 6: "min=", 7: "max=", 8: "=abs"}

#: BSC_GetParamValue keys (ELF jump table @0x3186cc, 113 entries; verified against the
#: ARM64 binary by FFSeraph tools/audit_binary.py) -> BTLACT field of the selected actor.
#: Keys 28-49 / 57-99 / 104-109 fall to the default path: 200..243 read BTLACT+0x1b0+4*(k-200),
#: 250..281 read (players only) MEMBER_STATUS+0x138+4*(k-250); anything else reads 0.
#: BSC_SetParamValue writes the same fields for 0..27, 50 (row, then re-place), 53, 54,
#: 100..103 and 200..243 (negative values are clamped to 0 for keys < 100).
PARAMS = {
    0: "turn_count(+19c)", 1: "+1a0", 2: "level(+28)", 3: "max_hp(+2c)", 4: "max_mp(+34)",
    5: "hp(+30)", 6: "mp(+38)", 7: "hp_lost", 8: "mp_lost", 9: "hp_pct", 10: "mp_pct",
    11: "watk(+4c)", 12: "acc(+54)", 13: "def(+58)", 14: "+5c", 15: "+60",
    16: "+64", 17: "atk(+3c)", 18: "+40", 19: "+48", 20: "+44", 21: "+68",
    22: "+148", 23: "+150", 24: "+138", 25: "+140", 26: "+144", 27: "+14c",
    50: "row(+a0)", 51: "is_enemy(+14)", 52: "job|monster_b1", 53: "+174", 54: "+a4",
    55: "slot(+4)", 56: "chara|monster_id", 100: "pending_hp(+c8)", 101: "pending_mp(+d0)",
    102: "+cc", 103: "+d4", 110: "steal_item", 111: "steal_rate", 112: "monster_gil",
}
OTHER_VALUES = {0: "gil", 1: "exp_pool", 2: "gil_pool", 3: "ap_pool", 4: "stolen_item",
                5: "stolen_gil", 0x32: "+7de0", 0x33: "tick(+7dc0)", 0x34: "tick/+7de0",
                100: "+8bc4", 0x65: "target_count", 0x66: "avg_party_level",
                0x67: "avg_enemy_level", 0x68: "joins(+7dfc)", 0x69: "enemies_spawned(+7e00)"}


def opcode_length(buf: bytes, pc: int) -> Optional[int]:
    """Engine instruction length at ``pc`` (None only past the buffer end)."""
    if pc >= len(buf):
        return None
    op = buf[pc]
    if op == 0x09:
        sub = buf[pc + 1] if pc + 1 < len(buf) else -1
        return (IF_SUBOPS.get(sub) or IF_DEFAULT).length + 1  # +1 for the sub byte
    if op == 0x65:
        return 2 + 4 * (buf[pc + 1] if pc + 1 < len(buf) else 0)
    if op == 0x6E:
        sub = buf[pc + 1] if pc + 1 < len(buf) else -1
        return 7 + (ATTACK_SUBOPS.get(sub) or ATTACK_DEFAULT).length - 1
    spec = OPCODES.get(op)
    return spec.length if spec else 1   # unhandled opcode = END (1 byte)

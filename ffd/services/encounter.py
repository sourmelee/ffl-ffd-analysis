"""Retail encounter builder for the Battle Sandbox: a ``form.bin`` formation (monsters through
``SetBtlEnemyParam``) against a party built from boot data (level row × job growth →
``SetJobStatus``, equipment → ``SetMemberEquipStatus``, ``SetBtlPlayerParam``), started with
``InitBtlStatus`` / ``SetStartATB`` and run frame by frame on the verified models
(``BattleMain`` state 2 = ``CheckEscape → IsBtlWait → BattleScadule``).

What is *sandbox*, not game (every item is visible in the session's ``notes``):

* **Presentation**: sprite moves report "arrived at once" (``MovePos`` 0), effect / object
  managers idle; BattleMain's tail runs every frame (message timer, shakes — which draw RNG
  — and screen layers, :mod:`ffd.battle.screen`); every result window is tapped as soon as
  it may be (``Battle.touch``).
* **The end phase** runs to BattleMain state 3 / 4 on the verified model
  (:mod:`ffd.battle.victory`): rewards, level-ups, job levels and learned entries go through
  ``ffd.jobs.progression`` (AddExp / LevelUp / AddAp / IsMemberAddApEnable, all
  ARM-verified); the SetJobStatus after a level-up is the sandbox's member rebuild; job caps
  are 20; gil is counted in ``gil_gained``.
* **Player input**: a player whose ATB fills waits in the menu queue; the session either
  auto-issues Attack on a monster (policy ``attack``), pauses for ``choose()`` (``manual``;
  each choice is recorded as EndBattleMenu does), or runs the game's **Auto-battle**
  (``auto``: ARM-verified ``SetAutoModeCommand`` — the last recorded command again, else
  Attack / Defend).
* **Monster AI**: ``script`` (default) runs the monster's real bank-0 script on the
  whole-action BSC executor (:mod:`ffd.battle.bsc_exec`, ARM-verified op by op, every op);
  all 1887 retail formations run to the end or to 6000 frames.  A character joining through
  ``JOIN_PARTY`` gets a sandbox member (job 1, the party's mean level).  ``attack`` substitutes the plain
  auto attack (``CheckEnemyAutoAction`` path, random party member) through
  ``Battle.overrides`` and runs no monster script at all (no counter / death / init hooks).
* RNG: a seeded stand-in for libc ``rand()``.

Nothing here changes the models; overrides are per-session."""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from ..battle import actor as A

PARTY_SLOTS = 5
ENEMY_BASE = 5


@dataclass
class MemberSpec:
    job: int = 1
    level: int = 10
    hands: tuple = (1, 0)                 # item ids in hand 0 / hand 1 (+0x4e / +0x50)
    armour: tuple = (0, 0, 0)             # head / body / accessory (+0x52..+0x56)
    job_level: int = 0
    abilities: tuple = ()                 # extra selected ability ids (after Attack + innate)


class GameData:
    """Everything the builder reads, parsed once from the user's files."""

    def __init__(self, assets):
        from ..items.parser import parse_items_android
        from ..abilities.parser import parse_magic_android
        from ..monsters.parser import parse_monsters_android
        from ..jobs.progression import parse_job_records, parse_command_defs, parse_ability_defs
        from ..formats.form_bin import parse_form_bin_android
        from ..bsc.container import parse_bsc
        self.boot = assets.get('boot_data.dat')
        bsc = assets.get('bsc.dat')
        form = assets.get('form.bin')
        if self.boot is None or bsc is None or form is None:
            raise FileNotFoundError('needs boot_data.dat, bsc.dat and form.bin')
        self.items = {r['id']: bytes(r['body']) for r in parse_items_android(self.boot) if r['body']}
        self.magic = {r['id']: bytes(r['body']) for r in parse_magic_android(self.boot) if r['body']}
        self.monsters = {r['id']: bytes(r['body']) for r in parse_monsters_android(self.boot) if r['body']}
        self.jobs = parse_job_records(self.boot)
        self.commands = parse_command_defs(self.boot)
        self.abilities = parse_ability_defs(self.boot)
        self.formations = parse_form_bin_android(form)
        self.bsc_raw = bsc
        self.bsc = parse_bsc(bsc)

    def formation_list(self):
        return [(b, f, rec) for b, d in sorted(self.formations.items()) for f, rec in sorted(d.items())
                if rec.get('enemies')]


def _auto_attack(bt, a):
    """Sandbox AI stand-in: the plain auto attack on a random party member (the
    ``CheckEnemyAutoAction`` Berserk path without the status)."""
    bt.play_action = 1
    a.set32(0x434, 2)
    a.set_ptr(0x448, None)
    a.set32(0x41c, 0)
    a.set32(0x420, 1)
    return 1


@dataclass
class Event:
    frame: int
    text: str


class Encounter:
    def __init__(self, gd: GameData, bank: int, formation: int, party: List[MemberSpec],
                 ai: str = 'script', player: str = 'attack', seed: int = 1, battle_speed: int = 2):
        from ..battle import derive as DV, escape as ES, scheduler as SC
        from ..battle.commands import Command
        from ..battle.vectors import ACTION_NATIVE
        from ..jobs.derive import level_row_bases
        from ..jobs.progression import job_status_values
        self.gd, self.ai, self.player = gd, ai, player
        self.form = gd.formations[bank][formation]
        self.bank, self.formation = bank, formation
        rng = random.Random(seed)
        bt = A.Battle(A.Rng([rng.getrandbits(32) for _ in range(1 << 16)]))
        self.bt = bt
        bt.items = {i: A.Item.from_body(b) for i, b in gd.items.items()}
        bt.magic = {i: A.Magic.from_body(b) for i, b in gd.magic.items()}
        bt.monsters = {i: A.Monster.from_body(b) for i, b in gd.monsters.items()}
        bt.commands = {c.id: Command.from_def(c) for c in gd.commands}
        from ..battle.fusion import parse_fusions
        bt.fusions = [f.as_battle() for f in parse_fusions(gd.boot)]  # Fusion (F-Abilities)
        bt.fusion_count = len(bt.fusions)
        bt.bsc_image = gd.bsc_raw
        for bnk, dst in ((0, bt.bsc_offsets), (1, bt.bsc_offsets1)):
            for i, rec in enumerate(gd.bsc.records.get(bnk, [])):
                if rec is not None:
                    dst[i] = rec.offset
        bt.bsc_hooks = {i: tuple(r.hooks) for i, r in enumerate(gd.bsc.records.get(0, [])) if r is not None}
        bt.native = frozenset(ACTION_NATIVE)
        if ai == 'attack':
            bt.overrides['CheckEnemyAutoAction'] = lambda b, a: _auto_attack(b, a)
            bt.hooks_off = 1                                  # no init scripts either
        bt.time_unit = (60, 76, 90, 100, 112, 124)[battle_speed]
        bt.msg_unit = 16
        bt.script_top = -1
        bt.exp_rate = bt.gil_rate = bt.ap_rate = 100            # GameClass+0x169d4.. (100 % = no bonus)
        bt.formation_script = self.form.get('battle_script', 0) if ai == 'script' else 0
        self.notes = []
        self._ability_table = {d.id: (d.stat_mask, d.stat_flat, d.stat_pct, d.command) for d in gd.abilities}
        actors = {}
        for s in range(13):
            a = DV.btlact_init()
            a.party_slot = s
            actors[s] = a
        bt.actors = self.actors = actors
        for k, e in enumerate(self.form['enemies'][:8]):
            a = actors[ENEMY_BASE + k]
            mid = e['enemy_id']
            DV.enemy_to_btlact(bt, a, bt.monsters[mid], mid)
            a.set32(0x63c, e['x'])
            a.set32(0x640, e['y'])
            # bank-0 AI script = monster id; the 'attack' stand-in runs no scripts at all
            # (no turn / counter / death / init hooks)
            a.set32(0x18, mid if ai == 'script' else 0xffffffff)
            DV.btl_equip_param(bt, a, (bt.monsters[mid].get(0x4a, 'i16'), bt.monsters[mid].get(0x4c, 'i16')))
            bt.enemy_count += 1
        from ..jobs.derive import level_thresholds
        self._thresholds = level_thresholds(gd.boot)
        self.members = []
        self._party_specs = list(party[:PARTY_SLOTS])
        for s, spec in enumerate(party[:PARTY_SLOTS]):
            m = self._build_member(spec)
            m.b[0x30] = s                                      # character index = slot here
            a = actors[s]
            DV.player_to_btlact(bt, a, m, s)
            n = m.get(0x412, 'u16')
            cmds = [m.get(0x414 + 2 * i, 'u16') for i in range(n)]
            for i, c in enumerate(cmds):                       # SetBtlPlayerAbility's menu list
                a.set32(0x2b4 + 4 * i, c)
            a.set32(0x2b4 + 4 * len(cmds), 0xffffffff)
            self.members.append(m)
        bt.party_count = len(self.members)
        # BSC JOIN_PARTY: a character outside the party joins with a sandbox member (job 1 at
        # the party's mean level — the game would use its saved MEMBER_STATUS)
        bt.member_factory = self._join_member
        # the victory phase's GameClass routines (ffd.battle.victory): the progression models
        # stand in (AddExp / LevelUp ARM-verified, AddAp / IsMemberAddApEnable ARM-verified);
        # SetJobStatus = the sandbox's member rebuild
        self.gil_gained = 0
        self.result = None
        for name, fn in (('GameClass::AddMoney', self._add_money), ('GameClass::AddExp', self._add_exp),
                         ('GameClass::LevelUp', self._level_up), ('GameClass::AddAp', self._add_ap),
                         ('GameClass::IsMemberAddApEnable', self._ap_enable)):
            bt.overrides[name] = fn
        bt.touch = 1                                           # the sandbox taps every result window
        ES.init_btl_status(bt)
        ES.start_initiative(bt)
        SC.set_start_atb(bt, actors)
        bt.phase = 2                                           # start message / wait poses skipped
        self.frame = 0
        self.events: List[Event] = []
        self.stopped: Optional[str] = None
        self.waiting: Optional[int] = None                     # party slot waiting for a command
        self._hp = {s: a.hp for s, a in actors.items() if a.present}
        self._hooks = 0
        if bt.start_flags & 7:
            self.log(['', 'preemptive strike', 'sneak attack', '', 'back attack'][bt.start_flags & 7])

    # ---------------------------------------------------------------- party
    def _build_member(self, spec: 'MemberSpec'):
        """MEMBER_STATUS for ``spec``: level row × job growth (SetJobStatus), hand items /
        armour, selected abilities, SetMemberEquipStatus, full HP / MP."""
        from ..battle import derive as DV
        from ..jobs.derive import level_row_bases
        from ..jobs.progression import job_status_values
        gd, bt = self.gd, self.bt
        m = A.Member()
        m.b[0x34] = spec.job
        lv = max(0, spec.level - 1)                            # level byte = level-table row
        m.put(0x114, lv, 'i8')
        m.set32(0x38, self._thresholds[min(lv, len(self._thresholds) - 1)])   # EXP at that level
        m.b[0xbc] |= 1                                          # job system on
        for k in range(20):                                     # sandbox: every job cap 20
            m.b[0xd8 + k] = 20
        m.b[0xc4 + spec.job] = spec.job_level & 0xff
        J = gd.jobs[spec.job]
        self._job_status(m, spec.job_level if J.ap_enabled else 0)
        for k, iid in enumerate(tuple(spec.hands) + tuple(spec.armour)):
            m.put(0x4e + 2 * k, iid, 'i16')
        # selected abilities (m+0x310/+0x312): Attack, the job's innate ones, then extras —
        # a sandbox stand-in for the player's slot choice / SetMemberPassiveAbility order
        sel = [1] + [i for i in J.innate if i] + [i for i in spec.abilities if i]
        sel = list(dict.fromkeys(sel))
        m.put(0x310, len(sel), 'i16')
        for i, aid in enumerate(sel):
            m.put(0x312 + 2 * i, aid, 'i16')
        DV.member_equip_status(bt, m, abilities=self._ability_table, job_equip_mask=J.equip_type_mask)
        m.set32(0x118, m.i32(0x1f0))
        m.set32(0x11c, m.i32(0x1f4))
        return m

    def _job_status(self, m, job_level=None):
        """SetJobStatus stand-in: base values of the member's level row × its job's growth."""
        from ..jobs.derive import level_row_bases
        from ..jobs.progression import job_status_values
        J = self.gd.jobs[m.b[0x34]]
        if job_level is None:
            job_level = m.b[0xc4 + m.b[0x34]] if J.ap_enabled else 0
        hp, mp, st = level_row_bases(self.gd.boot, m.get(0x114, 'i8'))
        fin, _plain = job_status_values(hp, mp, st, J.growth, job_level)
        for k, v in enumerate(fin):
            m.set32(0x1d4 + 4 * k, v)

    # ------------------------------------------------ victory (GameClass stand-ins)
    def _member_at(self, slot):
        a = self.actors.get(slot)
        return a.member if a is not None and a.member is not None else None

    def _add_money(self, gil):
        self.gil_gained += gil

    def _add_exp(self, slot, gained):
        from ..jobs.progression import add_exp
        m = self._member_at(slot)
        if m is not None:
            m.set32(0x38, add_exp(self._thresholds, m.i32(0x38), gained))

    def _level_up(self, slot):
        from ..jobs.progression import level_of_exp
        self.bt.win_learned = []                               # LevelUp clears GC+0x17654
        m = self._member_at(slot)
        if m is None:
            return 0
        lv = level_of_exp(self._thresholds, m.i32(0x38))
        if m.get(0x114, 'i8') >= lv:
            return 0
        self.log(f'party {slot}: level {m.get(0x114, "i8") + 1} → {lv + 1}')
        m.put(0x114, lv, 'i8')
        self._job_status(m)
        return 1

    def _ap_enable(self, member_id):
        from ..jobs.progression import is_member_add_ap_enable, member_progress_from_bytes
        m = next((a.member for a in self.actors.values() if a.member is not None and a.member_id == member_id), None)
        if m is None:
            return 0
        mp = member_progress_from_bytes(m.b)
        return int(is_member_add_ap_enable(self.gd.jobs[mp.job], mp))

    def _add_ap(self, slot, ap):
        from ..jobs.progression import add_ap, member_progress_from_bytes, write_member_progress
        m = self._member_at(slot)
        if m is None:
            return 0
        mp = member_progress_from_bytes(m.b)
        res = add_ap(self.gd.jobs, mp, ap)
        write_member_progress(m.b, mp)
        self.bt.win_learned = list(res.learned)
        if res.levels_gained:
            self.log(f'party {slot}: job level {mp.job_levels[mp.job]} (learned {res.learned})')
            self._job_status(m)
        return int(res.levelled)

    def _join_member(self, chara: int):
        lv = [sp.level for sp in self._party_specs] or [1]
        self.log(f'character {chara} joins (sandbox member: job 1, level {sum(lv) // len(lv)})')
        m = self._build_member(MemberSpec(1, sum(lv) // len(lv)))
        m.b[0x30] = chara & 0xff
        return m

    # --------------------------------------------------------------- running
    def log(self, text):
        self.events.append(Event(self.frame, text))

    @property
    def over(self) -> bool:
        """The battle has left BattleMain state 2: the end phase finished (state 3 = the
        item window after a victory with drops, 4 = EndBattle)."""
        return self.stopped is not None or self.bt.main_state in (3, 4)

    @property
    def decided(self) -> bool:
        """Won / lost / escaped / ended by a script (phase ≥ 3; the end phase may still run)."""
        return self.bt.phase >= 3

    def targets(self, side=1):
        return [s for s, a in sorted(self.actors.items())
                if a.present and a.side == side and not a.status & 0xc0 and a.hp > 0]

    def choose(self, slot: int, command: int = 1, target: Optional[int] = None):
        """Issue a command for a party member waiting in the menu queue (Attack = 1)."""
        from ..battle import auto as AU
        bt, a = self.bt, self.actors[slot]
        tgts = self.targets(1)
        t = self.actors[target] if target is not None else (self.actors[tgts[0]] if tgts else None)
        a.set32(0x490, 4)
        a.set_ptr(0x4a0, t)
        a.set32(0x478, 1)
        AU.set_command(bt, a, command)
        AU.record_last_command(a, command)                     # what Auto-battle repeats
        self.log(f'party {slot}: command {command} → slot {t.party_slot if t else "-"}')
        if self.waiting == slot:
            self.waiting = None

    def _pop_menu(self):
        bt = self.bt
        while bt.menu_head != bt.menu_tail:
            a = bt.menu_queue[bt.menu_head]
            bt.menu_queue[bt.menu_head] = None
            bt.menu_head = (bt.menu_head + 1) % 13
            if a is None:
                continue
            if self.player == 'attack':
                tg = self.targets(1)
                self.choose(a.party_slot, 1, tg[0] if tg else None)
            elif self.player == 'auto':                        # Auto-battle: the verified model
                from ..battle import auto as AU
                bt.auto_on = 1
                AU.set_auto_mode_command(bt, a)
                self.log(f'party {a.party_slot}: auto → command {a.i32(0x474)}')
            else:
                self.waiting = a.party_slot
                return True
        return False

    def step(self, n: int = 1):
        from ..battle import escape as ES, screen as SCR
        bt = self.bt
        for _ in range(n):
            if self.over or self.waiting is not None:
                return
            if self._pop_menu():
                return
            try:
                ES.battle_frame(bt)
            except NotImplementedError as e:
                self.stopped = f'not modelled: {e}'
                self.log(self.stopped)
                return
            except A.OriginalNullDeref as e:
                self.stopped = f'the original would crash here: {e}'
                self.log(self.stopped)
                return
            SCR.message_timer_exec(bt, touched=True)            # the sandbox "taps" −2 messages
            SCR.battle_main_screen(bt)                          # shakes (RNG!) and screen layers
            self.frame += 1
            self._report()
        return

    def run(self, max_frames: int = 20000):
        start = self.frame
        while not self.over and self.waiting is None and self.frame - start < max_frames:
            self.step()

    def _report(self):
        bt = self.bt
        for h in bt.hooks[self._hooks:]:
            if h[0] == 'GameClass::GetSystemMessage':
                self.log(f'message {h[1:]}')
        self._hooks = len(bt.hooks)
        for s, a in self.actors.items():
            if not a.present:
                continue
            old = self._hp.get(s, a.hp)
            if a.hp != old:
                who = f'{"party" if a.side == 0 else "enemy"} {s}'
                self.log(f'{who} HP {old} → {a.hp} ({a.hp - old:+d})' + (' — KO' if a.status & 0x80 else ''))
                self._hp[s] = a.hp
        if bt.phase >= 3 and self.result is None:
            self.result = {'phase': bt.phase, 'exp': bt.exp_total, 'gil': bt.gil_total, 'ap': bt.ap_total}
            if bt.phase == 3:
                self.log(f'VICTORY: exp {bt.exp_total}, gil {bt.gil_total}, AP {bt.ap_total}, '
                         f'drops {[(i, n) for i, n in zip(bt.drop_items, bt.drop_nums) if n][:bt.drop_count]}')
            else:
                self.log({4: 'DEFEAT', 5: 'ESCAPED', 6: 'BATTLE END (script)', 7: 'TELEPORTED'}.get(bt.phase, f'phase {bt.phase}'))
        if bt.main_state in (3, 4) and self.result is not None and 'end' not in self.result:
            self.result['end'] = bt.main_state
            if self.result['phase'] == 3:
                self.log(f'rewards paid: {bt.exp_total} EXP each, {self.gil_gained} gil, AP {bt.ap_total}'
                         + (' → item window' if bt.main_state == 3 else ''))
            elif bt.phase == 4 and bt.return_mode == 1:
                self.log('GAME OVER')

    def summary(self) -> List[dict]:
        out = []
        for s, a in sorted(self.actors.items()):
            if not a.present:
                continue
            out.append({'slot': s, 'side': a.side, 'id': a.member_id, 'level': a.level, 'hp': a.hp,
                        'max_hp': a.max_hp, 'mp': a.mp, 'status': a.status, 'atb': a.i32(0x408),
                        'atb_max': a.i32(0x40c), 'ko': bool(a.status & 0x80)})
        return out


def ai_coverage(gd: GameData) -> Dict[str, list]:
    """Which retail monster AI scripts the whole-action BSC executor can run as is:
    {'ok': [ids], 'blocked': [(id, the unmodelled ops the script contains)]}."""
    from ..bsc.disasm import disassemble_script
    from ..battle.bsc_exec import UNMODELLED_OPS
    ok, blocked = [], []
    for sid, rec in enumerate(gd.bsc.records.get(0, [])):
        if rec is None or gd.bsc.is_empty_slot(0, sid) or sid not in gd.monsters:
            continue
        _r, entries, ins = disassemble_script(gd.bsc, 0, sid)
        bad = sorted({i.op for i in ins.values()} & UNMODELLED_OPS)
        (blocked.append((sid, bad)) if bad else ok.append(sid))
    return {'ok': ok, 'blocked': blocked}

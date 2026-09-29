"""Battle sandbox service: replays the conformance vectors on the battle models **frame by
frame** (whole-action vectors, schema ``fforacle.battle.action/1``) or call by call (routine
vectors, ``battle_oracle_vectors.json`` ``cases``), with per-step snapshots of every actor's
BTLACT fields, the call trace, RNG draws, and the final verdict against the outputs the
ORIGINAL code produced.  Plus a *probe*: what would attacker X's physical swing / spell do to
target Y from the current state (run on a copy, nothing mutates)."""
from __future__ import annotations

import copy
import json
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from ..battle import actor as A

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FIXTURES = os.path.join(HERE, 'tests', 'fixtures')

# BTLACT fields shown as table columns by default
DEFAULT_COLS = ['side', 'member_id', 'level', 'hp', 'max_hp', 'mp', 'status', 'state', 'atb_gauge']
STATUS_NAMES = ['status', 'state', 'act']


def catalog() -> List[tuple]:
    """[(name, offset, kind, confidence, evidence)] — the BTLACT map."""
    return list(A.BTLACT_CATALOG)


@dataclass
class Entry:
    idx: int
    source: str            # 'action' | 'routine'
    case: str
    kind: str
    label: str
    vec: dict


def load_library(fixtures: str = FIXTURES) -> List[Entry]:
    out = []
    p = os.path.join(fixtures, 'action_oracle_vectors.json')
    if os.path.isfile(p):
        with open(p, encoding='utf-8') as fh:
            d = json.load(fh)
        for i, v in enumerate(d['vectors']):
            n = v['expect'].get('n_frames') or len(v.get('inputs') or ()) or 1
            out.append(Entry(len(out), 'action', v['case'], v.get('kind', ''),
                             f"{v.get('kind')} #{i}: {len(v['state']['actors'])} actors, {n} frames "
                             f"({v.get('driver', 'scadule')})", v))
    p = os.path.join(fixtures, 'battle_oracle_vectors.json')
    if os.path.isfile(p):
        from ..battle.vectors import MODEL_CALLS
        with open(p, encoding='utf-8') as fh:
            d = json.load(fh)
        for i, v in enumerate(d['cases']):
            name = MODEL_CALLS.get(v['case'], (v['case'],))[0]
            out.append(Entry(len(out), 'routine', v['case'], v['case'], f'{name} #{i}', v))
    return out


@dataclass
class Snapshot:
    step: int
    actors: Dict[int, bytes]
    hooks: List[tuple]
    draws: List[int]
    targets: List[Optional[int]]
    cur_targets: List[Optional[int]]
    note: str = ''


def _slot(x):
    return None if x is None else x.party_slot


class Session:
    """One vector loaded into the models.  ``step()`` advances one frame (action vectors) or
    performs the single routine call (routine vectors); ``snapshots[k]`` is the state after
    step k (0 = initial)."""

    def __init__(self, entry: Entry):
        from ..battle import vectors as V
        self.entry = entry
        self.V = V
        v = entry.vec
        self.bt, self.actors = V.decode_state(v['state'])
        if entry.source == 'action':
            V.apply_aux(self.bt, self.actors, v['state']['aux'])
            self.bt.native = frozenset(V.ACTION_NATIVE)
            self.driver = v.get('driver', 'scadule')
            self.inputs = list(v.get('inputs') or ())
            self.n_steps = 1 if self.driver == 'init' else (len(self.inputs) if self.driver == 'escape'
                                                               else v['expect']['n_frames'])
        else:
            self.bt.native = frozenset(v['args'].get('native', ()))
            self.driver = 'call'
            self.n_steps = 1
        self.steps_done = 0
        self.error = None
        self.ret = None
        self.snapshots = [self._snap('initial state')]

    # ---------------------------------------------------------------- stepping
    def _snap(self, note=''):
        bt = self.bt
        prev_h = sum(len(s.hooks) for s in getattr(self, 'snapshots', []))
        prev_d = sum(len(s.draws) for s in getattr(self, 'snapshots', []))
        return Snapshot(self.steps_done, {s: bytes(a.b) for s, a in self.actors.items()},
                        [tuple(h) for h in bt.hooks[prev_h:]], list(bt.rng.used[prev_d:]),
                        [_slot(x) for x in bt.targets], [_slot(x) for x in bt.cur_targets], note)

    @property
    def finished(self) -> bool:
        return self.steps_done >= self.n_steps or self.error is not None

    def step(self) -> Snapshot:
        if self.finished:
            return self.snapshots[-1]
        from ..battle import escape as ES, scheduler as SC
        note = ''
        try:
            if self.driver == 'init':
                ES.init_btl_status(self.bt)
                note = 'InitBtlStatus'
            elif self.driver == 'escape':
                held = self.inputs[self.steps_done]
                self.bt.escape_held = held
                ES.battle_frame(self.bt)
                note = f'BattleMain frame (Escape held={held})'
            elif self.driver == 'call':
                _name, fn = self.V.MODEL_CALLS[self.entry.case]
                self.ret = fn(self.bt, self.actors, self.entry.vec['args'])
                note = f'{_name} -> {self.ret}'
            else:
                SC.battle_scadule(self.bt)
                note = f'BattleScadule frame {self.steps_done + 1}'
        except (NotImplementedError, A.OriginalNullDeref) as e:
            self.error = f'{type(e).__name__}: {e}'
            note = self.error
        self.steps_done += 1
        s = self._snap(note)
        self.snapshots.append(s)
        return s

    def run(self):
        while not self.finished:
            self.step()

    # ------------------------------------------------------------------ verdict
    def verdict(self) -> Optional[tuple]:
        """(ok, problems) once finished, comparing with the ORIGINAL's recorded outputs."""
        if not self.finished:
            return None
        if self.error:
            return False, [self.error]
        V, v = self.V, self.entry.vec
        exp = v['expect']
        probs = []
        if self.entry.source == 'action':
            got = V.action_result(self.bt, self.actors, v['state'])
            for k in ('rand_used', 'hooks', 'bc', 'cur_targets', 'targets', 'hit_by', 'loot', 'bcx', 'queues', 'extra'):
                if got.get(k) != exp.get(k):
                    probs.append(f'{k} differs')
            for k, x in exp['aux'].items():
                if got['aux'].get(k) != x:
                    probs.append(f'aux {k} differs')
        else:
            got = V.result_state(self.bt, self.actors, self.ret, v['state'])
            for k in ('ret', 'rand_used', 'bc', 'hooks'):
                if got[k] != exp[k]:
                    probs.append(f'{k}: model {got[k]!r:.80} vs original {exp[k]!r:.80}')
            for k in ('cur_targets', 'targets', 'hit_by', 'loot', 'bcx', 'queues', 'extra'):
                if k in exp and got[k] != exp[k]:
                    probs.append(f'{k} differs')
        for s, x in exp['actors'].items():
            if got['actors'][s]['b'] != x['b']:
                probs.append(f'actor {s} bytes differ')
            if x.get('member') is not None and got['actors'][s]['member'] != x['member']:
                probs.append(f'actor {s} member differs')
        return not probs, probs

    # --------------------------------------------------------------- inspection
    def fields(self, slot: int, k: int = -1) -> List[tuple]:
        """[(name, offset, kind, value, previous value, confidence, evidence)] for an actor at
        snapshot ``k`` (previous = snapshot k-1)."""
        snaps = self.snapshots
        k = k if k >= 0 else len(snaps) + k
        cur = A.Btlact(snaps[k].actors.get(slot, b''))
        prv = A.Btlact(snaps[k - 1].actors.get(slot, b'')) if k > 0 else cur
        return [(n, o, kd, cur.get(o, kd), prv.get(o, kd), c, e) for n, o, kd, c, e in A.BTLACT_CATALOG]

    def changed_bytes(self, slot: int, k: int = -1) -> List[int]:
        snaps = self.snapshots
        k = k if k >= 0 else len(snaps) + k
        if k == 0:
            return []
        a, b = snaps[k - 1].actors.get(slot, b''), snaps[k].actors.get(slot, b'')
        return [i for i, (x, y) in enumerate(zip(a, b)) if x != y]

    def unnamed_changes(self, slot: int, k: int = -1) -> List[int]:
        """Changed BTLACT bytes no catalog field covers — RE leads."""
        covered = set()
        sizes = {'u8': 1, 'i8': 1, 'u16': 2, 'i16': 2, 'u32': 4, 'i32': 4, 'f32': 4, 'u64': 8, 'ptr': 8}
        for _n, o, kd, _c, _e in A.BTLACT_CATALOG:
            covered.update(range(o, o + sizes.get(kd, 4)))
        return [i for i in self.changed_bytes(slot, k) if i not in covered]

    # ------------------------------------------------------------------- probe
    def probe(self, attacker: int, target: int, what: str = 'physical', arg: int = 100) -> dict:
        """Damage / hit preview on a deep copy of the current state (RNG continues from the
        current draw position).  ``what`` = 'physical' (``arg`` = damage %) or 'magic'
        (``arg`` = magic id, must exist in the vector's magic table)."""
        from ..battle import physical as P, magic as MG
        bt = copy.deepcopy(self.bt)
        ac = bt.actors
        a, t = ac.get(attacker), ac.get(target)
        if a is None or t is None:
            return {'error': 'no such actor'}
        n0 = len(bt.rng.used)
        out = {'attacker': attacker, 'target': target, 'what': what}
        try:
            if what == 'physical':
                out['hit'] = bool(P.is_physic_attack_hit(bt, a, t))
                out['damage'] = P.calc_physic_attack_dmg(bt, a, t, arg)
            else:
                if arg not in bt.magic:
                    return {'error': f'magic {arg} not in this vector (has {sorted(bt.magic)[:12]})'}
                a.set32(0x46c, arg)              # actor+0x46c = the spell being executed (magic_of)
                out['hit'] = bool(MG.is_magic_hit(bt, a, t, False))
                out['damage'] = MG.calc_magic_dmg(bt, a, t)
        except Exception as e:
            out['error'] = f'{type(e).__name__}: {e}'
        out['draws'] = bt.rng.used[n0:]
        return out

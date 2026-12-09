"""Field event scheduler, chara / event / map references and map load / reload.

Models: ``ffd/field/scheduler.py``, ``ffd/field/scheduler_ops.py``, ``ffd/field/event_refs.py``,
``ffd/field/map_load.py``.  The fixtures hold outputs of the ORIGINAL routines under emulation
(``tools/event_oracle.py``) on synthetic states — no game data:

* ``field_sched_vectors.json`` (``fforacle.field.sched/1``, family ``sched``): whole-event runs,
  N field frames each (UpdateMode → CheckRangeEvent → MoveEvent → MoveTrigger → MoveTimer →
  ModeMain);
* ``field_evref_vectors.json`` (family ``evref``): GetReference targets 4 / 6 / 0x11;
* ``field_reload_vectors.json`` (family ``reload``): UpdateMode → ModeInit → LoadMap for the
  four init modes.
"""
from __future__ import annotations

import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'tools'))

from ffd.field import scheduler as S  # noqa: E402
from ffd.field import vm_vars as VM  # noqa: E402
from ffd.field import event_refs as ER  # noqa: E402
from ffd.field import map_load as ML  # noqa: E402
from ffd.field import scheduler_ops as SO  # noqa: E402
from ffd.events.opcodes import _decode_event_operands, disassemble_script_block

FIX = os.path.join(HERE, 'fixtures')


class TestMapFlagOperands(unittest.TestCase):
    def test_two_unsigned_words_and_selector_value_distinction(self):
        for selectors, values in ((0x20, 0), (0x120, 0x100), (0x8020, 0xffff)):
            packet = selectors.to_bytes(2, 'big') + values.to_bytes(2, 'big')
            self.assertEqual(_decode_event_operands(0x64, packet),
                             [f'W=0x{selectors:04x}', f'W=0x{values:04x}'])
            text = disassemble_script_block(bytes([0x64]) + packet, 'android')
            self.assertIn(f'W=0x{selectors:04x}', text)
            self.assertIn(f'W=0x{values:04x}', text)


def _load(name):
    with open(os.path.join(FIX, name)) as fh:
        return json.load(fh)


def _event(eid, boot, scripts, typ=1, appear=b''):
    h = bytearray(0x40)
    h[0:2] = (eid & 0xffff).to_bytes(2, 'big')
    h[2:6] = bytes([0, 0, 1, 1])
    h[7], h[8] = typ, boot
    h[9:9 + len(appear)] = appear
    return S.Event(bytes(h), scripts)


def _sched(events, n_map=None):
    m = VM.FieldMem()
    m.w32(S.MODE, 0x20000); m.w32(S.NEXT_MODE, 0x20000)
    sc = S.Scheduler(m, events, len(events) if n_map is None else n_map,
                     lambda s, op, fr: SO.run_op(s, op, fr, m.gc))
    for k in range(S.N_CHARAS):
        m.w32(S.CHARAS + k * S.CHARA_SIZE, 0xffffffff)
    return sc


SET_VAR = lambda idx, v: bytes([0x6b, 0, 1]) + idx.to_bytes(2, 'big') + v.to_bytes(4, 'big')  # noqa: E731
WAIT = lambda n: bytes([0x32]) + n.to_bytes(2, 'big')  # noqa: E731
END = bytes([0x57])


class TestScheduler(unittest.TestCase):
    def test_runs_until_a_wait_then_counts_frames(self):
        sc = _sched([_event(1, 4, [SET_VAR(0, 1), WAIT(3), SET_VAR(0, 2), END])])
        sc.main_frame()                                   # starts, sets var 0 = 1, waits 3 frames
        self.assertEqual(VM.get_variable(sc.m, 0, 0), 1)
        for _ in range(2):
            sc.main_frame()
            self.assertEqual(VM.get_variable(sc.m, 0, 0), 1)
        sc.main_frame()                                   # the 3rd frame after the wait resumes
        self.assertEqual(VM.get_variable(sc.m, 0, 0), 2)

    def test_waiting_sync_event_drops_a_later_sync_start(self):
        a = _event(1, 4, [WAIT(5), END])
        b = _event(2, 1, [SET_VAR(1, 7), END])            # select-started, synchronous
        sc = _sched([a, b])
        sc.main_frame()                                   # a waits (sync)
        sc.main_frame([(0x1e, 2)])                        # b's trigger arrives while a waits
        self.assertEqual(VM.get_variable(sc.m, 0, 1), 0)
        self.assertEqual(sc.counts[1], 0)                 # pushed, popped, dropped

    def test_parallel_runs_beside_a_waiting_sync_event(self):
        a = _event(1, 4, [WAIT(5), END])
        p = _event(2, 5, [SET_VAR(1, 7), END])
        sc = _sched([a, p])
        sc.main_frame()
        self.assertEqual(VM.get_variable(sc.m, 0, 1), 7)

    def test_call_returns_to_the_next_line(self):
        caller = _event(1, 4, [bytes([0x66, 0, 0, 0, 2, 0, 1]), SET_VAR(0, 9), END])
        callee = _event(2, 0, [SET_VAR(1, 1), SET_VAR(2, 5), END])
        sc = _sched([caller, callee])
        sc.main_frame()
        self.assertEqual([VM.get_variable(sc.m, 0, k) for k in range(3)], [9, 0, 5])   # entered at line 1

    def test_triggers_live_one_pass(self):
        sc = _sched([_event(1, 1, [SET_VAR(0, 3), END])])
        sc.add_trigger(0x1e, 1)
        sc.clear_triggers()                               # MoveTrigger after the pass
        sc.main_frame()
        self.assertEqual(VM.get_variable(sc.m, 0, 0), 0)
        sc.main_frame([(0x1e, 1)])
        self.assertEqual(VM.get_variable(sc.m, 0, 0), 3)

    def test_vectors(self):
        import event_oracle as EO
        doc = _load('field_sched_vectors.json')
        self.assertEqual(doc['schema'], 'fforacle.field.sched/1')
        self.assertGreaterEqual(len(doc['vectors']), 200)
        for v in doc['vectors']:
            self.assertEqual(EO._diff(v['expect'], EO.model(v['state'])), [])


class TestEventRefs(unittest.TestCase):
    def test_member_level_and_map_sum(self):
        g = ER.GameMem()
        g.b[ER.MEMBER_BASE + 3 * ER.MEMBER_SIZE + 0x114] = 41
        self.assertEqual(ER.get_reference_chara(g, 3, 2, 0, []), 42)
        prints = []
        self.assertEqual(ER.get_reference_chara(g, 24, 2, 0, prints), 0)
        self.assertEqual(len(prints), 1)
        m = VM.FieldMem()
        m.w32(0xac0, 2)
        self.assertEqual(ER.get_reference_map(m, 0, 6, [0, 5, 0, 0, 0, 0, 0, 7], []), 12)

    def test_vectors(self):
        import event_oracle as EO
        doc = _load('field_evref_vectors.json')
        self.assertGreaterEqual(len(doc['vectors']), 300)
        for v in doc['vectors']:
            self.assertEqual(EO._diff(v['expect'], EO.model_ref(v['state'])), [])


class TestMapLoad(unittest.TestCase):
    def test_what_each_mode_clears(self):
        for mode, cleared in ((ML.INIT_SELECT, {'f2', 'v2', 'v3'}), (ML.INIT_RELOAD, {'v2'}),
                              (ML.INIT_LOAD, {'f0', 'v0', 'v2'})):
            m = VM.FieldMem()
            for bank in range(5):
                VM.set_flag(m, bank, 1, True)
                VM.set_variable(m, bank, 1, 5)
            ML.init_flags_and_variables(m, mode)
            got = {f'f{b}' for b in range(5) if not VM.is_flag_enabled(m, b, 1)} | \
                  {f'v{b}' for b in range(5) if VM.get_variable(m, b, 1) == 0}
            self.assertEqual(got, cleared, hex(mode))

    def test_vectors(self):
        import event_oracle as EO
        doc = _load('field_reload_vectors.json')
        self.assertGreaterEqual(len(doc['vectors']), 140)
        for v in doc['vectors']:
            self.assertEqual(EO._diff(v['expect'], EO.model_reload(v['state'])), [])


class TestMapHeader(unittest.TestCase):
    """LoadMapInfo (ffd/field/map_header.py)."""

    def test_areas_are_clamped_inclusive_rects(self):
        from ffd.field import map_header as MH
        head = bytes([0, 1]) + (7).to_bytes(2, 'big') + (4).to_bytes(2, 'big') + (3).to_bytes(2, 'big') + \
            bytes(2) + bytes.fromhex('80112233') + bytes(7) + bytes([0])
        tail = bytes([0]) + bytes(4) + bytes(1) + bytes([0xff, 0, 0xff, 0]) + bytes(3) + bytes(3) + bytes(4) + \
            bytes([0, 0, 0, 0]) + bytes([1]) + (5).to_bytes(2, 'big') + bytes([9, 2, 1, 9, 9])
        res = MH.load_map_info(head + tail)
        self.assertEqual(res['areas'], [[5, 9, 2, 1, 3, 2]])
        self.assertEqual(res['words'][0xdc24], 0x11223380)          # AARRGGBB -> RRGGBBAA
        self.assertEqual(res['bytes'][0xdc36], 1)

    def test_vectors(self):
        import event_oracle as EO
        doc = _load('field_mapinfo_vectors.json')
        self.assertGreaterEqual(len(doc['vectors']), 200)
        for v in doc['vectors']:
            self.assertEqual(EO._diff(v['expect'], EO.model_mapinfo(v['state'])), [])


class TestSelectedEvent(unittest.TestCase):
    """SelectedEvent (ffd/field/select.py)."""

    def test_vectors(self):
        import event_oracle as EO
        doc = _load('field_select_vectors.json')
        self.assertGreaterEqual(len(doc['vectors']), 300)
        picked = 0
        for v in doc['vectors']:
            self.assertEqual(EO._diff(v['expect'], EO.model_select(v['state'])), [])
            picked += bool(v['expect']['trig'])
        self.assertGreater(picked, 50)


class TestPauseModes(unittest.TestCase):
    """SceneMain through the menu / connect / scene pauses (ffd/field/modes.py)."""

    def test_menu_pause_returns_with_its_trigger(self):
        from ffd.field import modes as MD
        m = VM.FieldMem()
        m.w32(S.MODE, 0x20000); m.w32(S.NEXT_MODE, 0x30001)
        sc = S.Scheduler(m, [], 0, None)
        const = bytearray(0x140); const[0x24], const[0x28] = 5, 8
        hooks = []
        for _ in range(12):
            MD.scene_main(sc, bytes(const), MD.Env(), hooks, main=lambda: None)
        self.assertEqual(m.r32(S.MODE), 0x20000)
        self.assertEqual(VM.get_variable(m, 0, 8), 1)                   # the menu sub-mode
        self.assertTrue(VM.is_flag_enabled(m, 0, 5))
        self.assertEqual((m.r32(S.TRIG_COUNT), m.r32(S.TRIG_BASE)), (1, 0x20))

    def test_vectors(self):
        import event_oracle as EO
        doc = _load('field_scene_vectors.json')
        self.assertGreaterEqual(len(doc['vectors']), 200)
        for v in doc['vectors']:
            self.assertEqual(EO._diff(v['expect'], EO.model_scene(v['state'])), [])

    def test_field_end_vectors(self):
        """FieldClass::ModeEnd through SceneMain on the ARM code: 0x100000 / 0x100002 / 0x100003
        request 0x101000, which wipes to END_WIPE[prev & 0xffff] (1 = TitleScene)."""
        import event_oracle as EO
        doc = _load('field_end_vectors.json')
        self.assertGreaterEqual(len(doc['vectors']), 200)
        wipes = set()
        for v in doc['vectors']:
            self.assertEqual(EO._diff(v['expect'], EO.model_end(v['state'])), [])
            wipes.update(h[1] for h in v['expect']['hooks'] if h[0] == 'GameClass::SetWipe')
        self.assertEqual(wipes, {1, 2})


class TestEngineCommons(unittest.TestCase):
    """Engine-called commons: CallCommonEvent + an immediate MoveEvent(i, sync=true)."""

    RESULT = lambda v: bytes([0x6b, 2, 1, 0, 0]) + v.to_bytes(4, 'big')  # noqa: E731

    def test_check_result_runs_inside_the_call(self):
        com = _event(0x101, 0, [TestEngineCommons.RESULT(1), SET_VAR(3, 4), END])
        sc = _sched([_event(1, 0, [END]), com], n_map=1)
        self.assertTrue(sc.check_result_common(0x101))
        self.assertEqual(VM.get_variable(sc.m, 0, 3), 4)
        self.assertEqual(sc.counts[1], 0)

    def test_a_waiting_common_is_left_for_the_pass(self):
        com = _event(0x100, 0, [WAIT(1), TestEngineCommons.RESULT(1), END])
        sc = _sched([_event(1, 0, [END]), com], n_map=1)
        self.assertEqual(sc.run_common(0x100), 0)       # the result is read before the wait ends
        self.assertEqual(sc.counts[1], 1)

    def test_item_event_runs_one_and_queues_the_other(self):
        use = _event(0x100, 0, [SET_VAR(0, 1), END])
        after = _event(0x101, 0, [SET_VAR(1, 1), END])
        sc = _sched([_event(1, 0, [END]), use, after], n_map=1)
        fc = bytearray(0x140); fc[0xc:0xe] = b'\x01\x00'
        const = bytearray(0x140); const[0x17], const[0x18], const[0x23], const[0x25] = 1, 0, 3, 10
        sc.call_item_event(2, bytes(fc), bytes(const))
        self.assertEqual([VM.get_variable(sc.m, 0, k) for k in (0, 1)], [1, 0])
        self.assertEqual(sc.counts[2], 1)
        self.assertTrue(VM.is_flag_enabled(sc.m, 0, 3) and VM.is_flag_enabled(sc.m, 0, 12))

    def test_pass_flags_of_control_masks_by_the_common(self):
        com = _event(0x100, 0, [TestEngineCommons.RESULT(0b0101), END])
        sc = _sched([_event(1, 0, [END]), com], n_map=1)
        fc = bytearray(0x140); fc[0xc:0xe] = b'\x01\x00'
        self.assertEqual(sc.pass_flags_of_control(0b1011, bytes(fc), bytes(0x140)), 0b1010_1011)
        self.assertEqual(S.control_direction({0x10010, 0x80100}), 2)

    def test_vectors(self):
        import event_oracle as EO
        doc = _load('field_calls_vectors.json')
        self.assertGreaterEqual(len(doc['vectors']), 190)
        for v in doc['vectors']:
            self.assertEqual(EO._diff(v['expect'], EO.model_calls(v['state'])), [])


class TestFieldFrame(unittest.TestCase):
    """SceneMain → ModeMain → MoveMainProcess (ffd/field/frame.py)."""

    def _world(self):
        from ffd.field import frame as FR
        save_common = _event(0x100, 0, [TestEngineCommons.RESULT(1), END])
        sc = _sched([_event(1, 0, [END]), save_common], n_map=1)
        sc.m.gc[FR.GC_MENU_ENABLE] = 1
        const = bytearray(0x140); const[0xc:0xe] = b'\x01\x00'; const[0x1d] = 0
        const[0x2f], const[0x87] = 16, 2
        return FR, sc, bytes(const), FR.Button(), FR.Button()

    def test_suspend_save_once_per_map_load(self):
        FR, sc, const, menu, save = self._world()
        hooks = []
        for _ in range(3):
            FR.field_frame(sc, const, FR.Env(), hooks, menu, save)
        self.assertEqual(sum(h[0] == 'GameClass::SaveSuspendData' for h in hooks), 1)
        self.assertEqual(save.shown, 0x101)                       # the save common said 1
        self.assertEqual(save.alpha, 3 * 0x20)

    def test_map_name_closes_on_the_step_counter(self):
        FR, sc, const, menu, save = self._world()
        sc.m.fc[FR.MAP_NAME] = 1
        VM.set_variable(sc.m, 0, 16, 2)
        FR.field_frame(sc, const, FR.Env(step=True), [], menu, save)   # MoveChara queues 0x13
        self.assertEqual(sc.m.fc[FR.MAP_NAME], 0)
        self.assertEqual(sc.triggers, [(0x13, 0)])                 # left for the next pass

    def test_vectors(self):
        import event_oracle as EO
        doc = _load('field_frame_vectors.json')
        self.assertGreaterEqual(len(doc['vectors']), 200)
        for v in doc['vectors']:
            self.assertEqual(EO._diff(v['expect'], EO.model_frame(v['state'])), [])


class TestHitTriggers(unittest.TestCase):
    """MoveCharaActiveHit / MoveCharaPassiveHit (ffd/field/hits.py)."""

    def _world(self):
        from ffd.field import hits as HT
        sc = S.Scheduler(VM.FieldMem(), [], 0, None)
        m = sc.m
        for k, (eid, x, st, act) in enumerate(((0x7d, 1, 1, 0), (5, 2, 0, 1))):   # player, NPC
            a = S.CHARAS + k * S.CHARA_SIZE
            m.w32(a, eid); m.w32(a + 0xc, x); m.w32(a + 0x18, 3)
            m.fc[a + 0x49] = 8; m.w32(a + 0x78, st); m.w32(a + 0x68, act)
        dirs = [0, 0, 0, 1] + [0] * 12                    # direction 3 = +x
        return HT, sc, dirs

    def test_active_hit_needs_a_busy_blocker(self):
        HT, sc, dirs = self._world()
        HT.active_hit(sc, S.CHARAS, dirs, lambda *a: 2, [])
        self.assertEqual(sc.triggers, [(0x19, 5)])
        sc.m.w32(S.CHARAS + S.CHARA_SIZE + 0x68, 0)        # NPC idle: no hit
        HT.active_hit(sc, S.CHARAS, dirs, lambda *a: 2, [])
        self.assertEqual(len(sc.triggers), 1)

    def test_passive_hit_carries_the_mover(self):
        HT, sc, dirs = self._world()
        sc.m.w32(S.CHARAS + S.CHARA_SIZE + 0xc, 0)          # NPC left of the player, moving +x
        HT.passive_hit(sc, S.CHARAS + S.CHARA_SIZE, 3, dirs, lambda *a: 2, [], S.CHARAS)
        self.assertEqual(sc.triggers, [(0x1a, 5)])

    def test_vectors(self):
        import event_oracle as EO
        doc = _load('field_hits_vectors.json')
        self.assertGreaterEqual(len(doc['vectors']), 300)
        for v in doc['vectors']:
            self.assertEqual(EO._diff(v['expect'], EO.model_hits(v['state'])), [])


class TestScreenProducers(unittest.TestCase):
    """SetFade / MoveFade / MoveShake (ffd/field/screen.py)."""

    def test_fade_out_lands_after_frames_plus_one(self):
        from ffd.field import screen as SC
        m, got = VM.FieldMem(), []
        SC.set_fade(m, 0, 0, 0xff, 3)
        for f in range(6):
            SC.move_fade(m, lambda t, p, f=f: got.append((f, t)))
        self.assertEqual(got, [(3, 5), (3, 4)])           # 1 frame delay + 3 frames
        self.assertEqual(m.r32(SC.FADE_NEXT), 3)

    def test_random_shake_draws_two_per_frame(self):
        from ffd.field import screen as SC
        m, n = VM.FieldMem(), [0]
        for k, v in ((0, 1), (4, 3), (0x14, 2), (0x20, 4), (0x24, 4)):
            m.w32(SC.SHAKE + k, v)

        def rand(x):
            n[0] += 1
            return 0
        got = []
        for _ in range(3):
            SC.move_shake(m, lambda t, p: got.append(t), rand=rand, sin=None, parabola=None)
        self.assertEqual(n[0], 6)
        self.assertEqual(got, [0xf])                       # steady, duration 2 → stops after frame 3
        self.assertEqual(S._s32(m.r32(SC.SHAKE)), -1)

    def test_vectors(self):
        import event_oracle as EO
        doc = _load('field_screen_vectors.json')
        self.assertGreaterEqual(len(doc['vectors']), 300)
        for v in doc['vectors']:
            self.assertEqual(EO._diff(v['expect'], EO.model_screen(v['state'])), [])


class TestTweenAndChoice(unittest.TestCase):
    """MoveOblique / MoveMapZoom / MoveMessageSelect (ffd/field/screen.py)."""

    def test_tween_reaches_the_target_and_ends(self):
        from ffd.field import screen as SC
        m, got = VM.FieldMem(), []
        for off, v in zip(SC.MAP_ZOOM, (100, 100, 110, 0, 3)):
            m.w32(off, v)
        for f in range(5):
            SC.move_tween(m, SC.MAP_ZOOM, SC.MAP_ZOOM_END, lambda t, p, f=f: got.append((f, t)))
        self.assertEqual(m.r32(SC.MAP_ZOOM[0]), 110)
        self.assertEqual(got, [(2, 0x21)])

    def test_choice_needs_two_entries(self):
        from ffd.field import screen as SC
        m, got = VM.FieldMem(), []
        m.w32(SC.CHOICE_COUNT, 1)
        w = {0x40: 1, 0x44: 1, 0x48: 0}
        self.assertTrue(SC.move_message_select(m, w, lambda t, p: got.append((t, p)), []))
        m.w32(SC.CHOICE_COUNT, 2); w[0x48] = 1
        self.assertFalse(SC.move_message_select(m, w, lambda t, p: got.append((t, p)), []))
        self.assertEqual((got, m.r32(SC.CHOICE)), ([(7, 1)], 1))

    def test_vectors(self):
        import event_oracle as EO
        doc = _load('field_producers_vectors.json')
        self.assertGreaterEqual(len(doc['vectors']), 300)
        for v in doc['vectors']:
            self.assertEqual(EO._diff(v['expect'], EO.model_producers(v['state'])), [])


class TestMessageBox(unittest.TestCase):
    """MoveMessage (ffd/field/message.py) with the retail-shaped constants."""

    def _box(self, lines, flags=6):
        from ffd.field import message as MSG
        m = VM.FieldMem()
        const = bytearray(0x140); const[0x6c], const[0x6d], const[0x6e], const[0x70] = 2, 12, 0, 3
        for off, v in ((MSG.MODE, 3), (MSG.NEXT, 3), (MSG.STYLE, 0), (MSG.FLAGS, flags),
                       (MSG.COUNT, len(lines)), (MSG.LINES, min(3, len(lines)))):
            m.w32(off, v)
        return MSG, m, bytes(const)

    def _run(self, MSG, m, const, lines, keys, n):
        got, ap = [], {'keys': 0}
        for f in range(n):
            MSG.move_message(m, const, lines, MSG.Input(key=f in keys), lambda t, p, f=f: got.append(f), ap)
        return got

    def test_one_page_closes_the_frame_after_the_key(self):
        MSG, m, const = self._box([b'a', b'b'])
        self.assertEqual(self._run(MSG, m, const, [b'a', b'b'], {0, 3}, 6), [4])   # frame 0 too early
        self.assertEqual(m.r32(MSG.MODE), 0)

    def test_second_page_turns_for_twelve_frames(self):
        lines = [b'x'] * 5
        MSG, m, const = self._box(lines, flags=4)                                   # no flag 2: keep
        got = self._run(MSG, m, const, lines, {1, 16}, 20)
        self.assertEqual(got, [17])
        self.assertEqual((m.r32(MSG.MODE), m.r32(MSG.PAGE)), (4, 1))

    def test_vectors(self):
        import event_oracle as EO
        doc = _load('field_message_vectors.json')
        self.assertGreaterEqual(len(doc['vectors']), 300)
        for v in doc['vectors']:
            self.assertEqual(EO._diff(v['expect'], EO.model_message(v['state'])), [])


class TestSentences(unittest.TestCase):
    """MoveSentence (ffd/field/sentence.py)."""

    def test_one_trigger_when_the_last_slot_is_idle(self):
        from ffd.field import sentence as SN
        m, got, hooks = VM.FieldMem(), [], []
        m.fc[SN.ACTIVE] = 1
        for k, shown in ((0, 2), (3, 5)):
            b = SN.SLOTS + k * SN.SLOT_SIZE
            m.w32(b, k); m.w32(b + 4, 2); m.w32(b + 8, 2); m.w32(b + 0x18, shown)
        strings = {0: [True], 3: None}
        m.w32(SN.SLOTS + 0x10, 1)
        for f in range(8):
            SN.move_sentence(m, strings, False, lambda t, p, f=f: got.append((f, t)), hooks)
        self.assertEqual(got, [(6, 0xa)])             # shown 5 frames → 0 in frame 5 → idle in 6
        self.assertEqual(hooks, [('_FREE', 0, 0), ('_FREE', 0)])
        self.assertEqual((m.fc[SN.ACTIVE], m.r32(SN.SLOTS + 3 * SN.SLOT_SIZE)), (0, 3))

    def test_vectors(self):
        import event_oracle as EO
        doc = _load('field_sentence_vectors.json')
        self.assertGreaterEqual(len(doc['vectors']), 300)
        for v in doc['vectors']:
            self.assertEqual(EO._diff(v['expect'], EO.model_sentence(v['state'])), [])


if __name__ == '__main__':
    unittest.main()

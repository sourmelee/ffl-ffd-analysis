"""The field mode machine around the event system: ``FieldClass::SceneMain`` and the pause
modes a script can request (menu 0x3xxxx, connect 0x5xxxx, scene 0x6xxxx).

Reference model of ``SceneMain`` fx:97582, ``ModeMenuPause`` fx:99929, ``ModeConnectPause``
fx:100244, ``ModeScenePause`` fx:100317 (``docs/formats/events.md`` "Pause modes").  One call
= one field frame:

* ``SceneMain``: pending mode → ``UpdateMode``; ``UpdateSoftkey`` (UI); run the current
  family's mode routine; sync the mini-map switch (+0xaf0 ← +0xaf4); counters +0xc24, +0xc30,
  +0xc3c += 1; while byte +0xc40 is set, +0xc44 counts down and clears it at 0.
* **Menu pause** (sub-state +0xc38, frame count +0xc3c since the family change): wait 7
  frames; open the menu the mode names (0x30000..4: ``MenuInit(table[mode & 0xffff])`` — a
  `.so` table, an input here; 0x30005 / 0x30006: ``StartSaveScene(0 / 5)``; 0x30007:
  ``MenuInit(0x10)``) and go to 0x31000 — the GameClass menu then runs *instead of* the field
  until it closes; 0x30100 polls ``MenuFunc``; **0x31000 ends it**: flag 0:[field_constant
  0x24] (retail flag 5) set, trigger ``menu_pause_end`` (0x20), ``SetControlMember``, +0xc4c = 0,
  byte +0xc40 = 1, +0xc44 = 0, +0xc48 = 7, next mode main_main.  Entering the family also
  sets variable 0:[field_constant 0x28] (retail var 8) = the menu sub-mode (UpdateMode).
* **Connect pause**: 0x50000 → 0x50001 (``MoveConnect`` until done) → 0x51000: trigger
  ``connect_end`` (0xb); back to main_main when FC+0xfbb0 = 0xb, else to 0x100000 (title).
* **Scene pause**: 0x60000 / 0x60001 → 0x60100: after 0x60001 run ``MoveMessage`` until the
  message closes; after 0x60000 wait while the BGM plays, at most 150 frames (+0xfca8); then
  0x61000: trigger 0x22, next main_main.

The pause-end triggers are queued while the field is paused; the first main frame's
``MoveEvent`` sees them (nothing empties the queue in between).  HIGH (ARM,
``tools/event_oracle.py`` family ``scene``).
"""

from __future__ import annotations

from . import vm_vars as VM
from . import scheduler as S


def _s32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


class Env:
    """Per-frame answers of the stubbed callees."""

    def __init__(self, menu_done=False, message_active=False, bgm_playing=False, connect_busy=False,
                 control_pos=0, menu_table=(0, 0, 0, 0, 0)):
        self.menu_done, self.message_active = menu_done, message_active
        self.bgm_playing, self.connect_busy = bgm_playing, connect_busy
        self.control_pos, self.menu_table = control_pos, list(menu_table)


def _next(m, mode):
    m.w32(S.NEXT_MODE, mode)
    m.w32(S.NEXT_PARAM, 0)
    m.prints += 3


def _trigger(sched, t):
    """AddTrigger(t, 0) — into the scheduler's queue, mirrored in FieldClass memory."""
    sched.add_trigger(t, 0)
    sched.mirror_triggers()


def update_mode(m, const):
    old, new = m.r32(S.MODE), m.r32(S.NEXT_MODE)
    m.prints += 2
    m.w32(S.MODE_COUNT, 0)
    m.w32(S.PREV_MODE, old)
    m.w32(S.MODE, new)
    m.w32(S.MODE_PARAM, m.r32(S.NEXT_PARAM))
    if (new ^ old) > 0xffff:
        fam = ((new - 0x10000) & 0xFFFFFFFF) >> 16
        m.w32(0xc38, 0); m.w32(0xc3c, 0)
        if fam == 3:
            m.w32(0xfba8, 0); m.w32(0xfbac, 0)
        elif fam == 2:
            VM.set_variable(m, 0, const[0x28], new & 0xffff)
        elif fam == 0:
            raise NotImplementedError('InitInit: ffd.field.map_load.update_mode')
        if new >> 16 == 1:
            m.w32(0xc30, 0); m.w32(0xc34, 0)


def menu_pause(sched, const, env, hooks):
    m = sched.m
    sub = _s32(m.r32(0xc38))
    if sub == 2:
        if _s32(m.r32(0xc3c)) >= 7:
            _next(m, 0x20000)
        return
    if sub == 0:
        if _s32(m.r32(0xc3c)) >= 7:
            m.w32(0xc38, 1); m.w32(0xc3c, 0)
        return
    if sub != 1:
        return
    mode = m.r32(S.MODE)
    if 0x30000 <= mode <= 0x30004 or mode == 0x30007:
        hooks.append(('MenuClass::MenuInit', 0x10 if mode == 0x30007 else env.menu_table[mode & 0xffff]))
        _next(m, 0x31000)
    elif mode in (0x30005, 0x30006):
        hooks.append(('GameClass::StartSaveScene', 0 if mode == 0x30005 else 5))
        _next(m, 0x31000)
    elif mode == 0x30100:
        hooks.append(('MenuClass::MenuFunc',))
        if env.menu_done:
            _next(m, 0x31000)
    elif mode == 0x31000:
        m.w32(0xc38, 2); m.w32(0xc3c, 0)
        VM.set_flag(m, 0, const[0x24], True)
        _trigger(sched, 0x20)
        hooks.append(('FieldClass::SetControlMember', env.control_pos))
        m.w32(0xc4c, 0)
        m.fc[0xc40] = 1
        m.w32(0xc44, 0); m.w32(0xc48, 7)
        _next(m, 0x20000)


def connect_pause(sched, env, hooks):
    m = sched.m
    mode = m.r32(S.MODE)
    if mode == 0x51000:
        _trigger(sched, 0xb)
        _next(m, 0x20000 if _s32(m.r32(0xfbb0)) == 0xb else 0x100000)
    elif mode == 0x50001:
        hooks.append(('FieldClass::MoveConnect',))
        if not env.connect_busy:
            _next(m, 0x51000)
    elif mode == 0x50000:
        _next(m, 0x50001)


def scene_pause(sched, env, hooks):
    m = sched.m
    mode = m.r32(S.MODE)
    if mode in (0x60000, 0x60001):
        _next(m, 0x60100)
        return
    if mode == 0x61000:
        _trigger(sched, 0x22)
        _next(m, 0x20000)
        return
    if mode != 0x60100:
        return
    prev = m.r32(S.PREV_MODE)
    if prev == 0x60001:
        hooks.append(('FieldClass::MoveMessage',))
        if env.message_active:
            return
    elif prev == 0x60000:
        n = _s32(m.r32(0xfca8))
        m.w32(0xfca8, n + 1)
        if n < 0x95:
            hooks.append(('SoundCtrlClass::IsPlayBGM',))
            if env.bgm_playing:
                return
    _next(m, 0x61000)


#: FieldClass::ModeEnd's wipe table (DAT 0x6f3c8): the main function per previous mode & 0xffff.
END_WIPE = (1, 1, 1, 2)


def mode_end(m, hooks):
    """``FieldClass::ModeEnd``: end / end_wait (0x100000 / 0x100002 / 0x100003) print the mode
    change and request 0x101000 with next-param 0; 0x101000 calls ``SetWipe(END_WIPE[prev],
    0, 0)`` (1 = TitleScene). A previous mode past the table reads unrelated .so data."""
    mode = m.r32(S.MODE)
    if mode in (0x100000, 0x100002, 0x100003):
        m.prints += 3
        m.w32(S.NEXT_PARAM, 0)
        m.w32(S.NEXT_MODE, 0x101000)
    elif mode == 0x101000:
        prev = m.r32(S.PREV_MODE) & 0xffff
        if prev >= len(END_WIPE):
            raise NotImplementedError('ModeEnd wipe index past the four-entry table')
        hooks.append(('GameClass::SetWipe', END_WIPE[prev], 0, 0))


def scene_main(sched, const, env, hooks, main=None, end=None):
    """One SceneMain call for the pause families (main / init / battle / end are the
    caller's: ``main()`` is invoked for family 2)."""
    m = sched.m
    if m.r32(S.MODE) != m.r32(S.NEXT_MODE):
        update_mode(m, const)
    hooks.append(('FieldClass::UpdateSoftkey',))
    fam = ((m.r32(S.MODE) - 0x10000) & 0xFFFFFFFF) >> 16
    if fam == 1 and main:
        main()
    elif fam == 2:
        menu_pause(sched, const, env, hooks)
    elif fam == 4:
        connect_pause(sched, env, hooks)
    elif fam == 5:
        scene_pause(sched, env, hooks)
    elif fam == 15 and end is not None:
        end()           # FieldClass::ModeEnd; the frozen 'scene' vectors recorded it stubbed
    a4 = m.r32(0xaf4)
    if m.r32(0xaf0) != a4:
        m.w32(0xaf0, a4)
        if a4 == 0:
            hooks.append(('FieldClass::ReleaseMiniMap',))
        elif a4 == 1:
            hooks.append(('FieldClass::LoadMiniMap',))
    for off in (0xc24, 0xc30, 0xc3c):
        m.w32(off, m.r32(off) + 1)
    if m.fc[0xc40]:
        v = _s32(m.r32(0xc44))
        m.w32(0xc44, v - 1)
        if v - 1 == 0 or v < 1:
            m.fc[0xc40] = 0

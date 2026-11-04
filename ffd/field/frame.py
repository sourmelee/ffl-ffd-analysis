"""One whole field frame: ``SceneMain`` → ``ModeMain`` → ``MoveMainProcess`` → ``MovePlayer``.

Reference model of ``FieldClass::ModeMain`` fx:99873 and ``FieldClass::MoveMainProcess``
fx:100596 (``docs/formats/events.md`` "One field frame"), on top of the scheduler
(``scheduler.py``) and the pause modes (``modes.py``).  ``MoveMainProcess``, in order:

1. ``CheckRangeEvent`` — its "a step just ended" is ``IsPlayerMoveEnd`` =
   ``CheckTrigger(player_move_end 0x13, 0)``: the trigger ``MoveChara`` queued **last frame**;
2. ``MoveEvent()``; the trigger queue emptied; byte FC+0xfc21 = 0;
3. ``MoveChara`` (the producers: it queues 0x13 when the player's step ends — visible to
   ``MovePlayer`` this frame and to the next frame's ``CheckRangeEvent`` / ``MoveEvent``);
4. the bank-5 countdowns: special 5 (FC+0xe468) −1, special 7 (FC+0xe46c) −1 — while 7 is
   still running (old > 0, new ≠ 0) the frame counter FC+0xfbd0 is reset to 0;
5. ``MoveMessage``, ``MoveSentence``; the **map name** (byte FC+0x5b1) closes on the map-name
   key (``KeyTrigger(0xdf0174)``) or, on a frame whose step ended, when variable
   0:[field_constant 0x2f] (the step counter) equals field_constant byte 0x87;
6. ``MoveShake``, ``MoveTimer``, ``MoveScroll``, ``MoveFar``, ``MoveBGLayerAnime``, the
   projection (3D mode when FC+0xaf0 = 1: ``Set3DMode``; else FC+0xdbb8..0xdbc0 ← FC+0x14,
   FC+0xfc1c = 0, FC+0xfc14 / 0xfc18 = half the screen size — presentation),
   ``MoveFade``, ``MoveEffect``, ``PaletteExec``; in 3D mode FC+0xf8c4 ← the current layer's
   word and ``MoveOblique`` / ``MoveMapZoom`` / ``MoveMiniMap``; ``MenuWidget::Update``,
   ``SyncScriptButton``;
7. the soft system-menu buttons (``MenuWidget`` items FC+0xfbe8 "menu", FC+0xfbf0 "save"):
   hidden while a synchronous event runs, a mode change is pending or the player cannot move
   (``IsMovePlayerActive``: no player action, player state ≠ 4, no live synchronous root
   record, no pending mode); the menu button shows once FC+0xfbd0 > 15 and the countdown
   FC+0xfc10 has run out; **the save button shows when ``IsSaveMenuEnabled``** — which runs
   the save common event (``Scheduler.is_save_enabled``) *every such frame* unless the map
   name is up; a shown button fades in by 0x20 per frame up to 200;
8. **the suspend save**: the first frame the player can move with menus enabled
   (GameClass+0x3447c bit 0) after a map load (byte FC+0xfc23 clear) calls
   ``GameClass::SaveSuspendData`` — not in story bank 0xe and not in E3 mode — and sets the
   byte;
9. FC+0xfbd0 += 1.

``ModeMain`` then: 0x21000 → next 0x100000 (title); main_select 0x20101 → ``MoveMessageSelect``
until it ends; **main_main 0x20000 → ``MovePlayer``**; main_wait → main_main once
``IsRootEventWait(param)`` is false (unless a mode of another family is pending); FC+0xc34 += 1.
The touch block (0.38.0, ``ffd.field.hud`` ``touch_busy`` / ``touch_main`` / ``touch_tail``: the
pad and the buttons as keys) runs when the frame's ``Env`` carries a ``FrameTouch``; without one
it is inert, as the ``frame`` family keeps it.  HIGH (ARM, ``tools/event_oracle.py`` families
``frame`` and ``ftouch``).
"""

from __future__ import annotations

import struct

from . import vm_vars as VM
from . import scheduler as S
from . import modes as MD
from . import hud as HU

MAP_NAME, TRIG_CLEARED, SUSPEND_SAVED, MENU_TOUCH = 0x5b1, 0xfc21, 0xfc23, 0xfbf8
CNT5, CNT7, FRAMES, MENU_WAIT = 0xe468, 0xe46c, 0xfbd0, 0xfc10
GC_MENU_ENABLE, GC_BANK = 0x3447c, VM.GC_BANK
STEP_END = 0x13


def _s32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def color(r, g, b, a):
    """GameClass::GetColor."""
    return (r << 24 | g << 16 | b << 8 | a) & 0xFFFFFFFF


class Button:
    """A MenuWidget item: +0xc u16 shown, +0xb0 alpha (0..200), +0x74 colour."""

    def __init__(self, shown=0, alpha=0, rgba=0):
        self.shown, self.alpha, self.rgba = shown, alpha, rgba

    def hide(self):
        self.shown, self.alpha, self.rgba = 0, 0, color(0xff, 0xff, 0xff, 0)

    def fade(self):
        self.alpha = min(self.alpha + 0x20, 200)
        self.rgba = color(0xff, 0xff, 0xff, (self.alpha * 0xff) // 200)


class Env(MD.Env):
    """Per-frame answers: pause-mode stubs (``modes.Env``) plus the field frame's inputs."""

    def __init__(self, step=False, map_key=False, key_select=False, player_action=False,
                 player_state_event=False, message_select=False, e3=False, active_item=None, touch=None, **kw):
        super().__init__(**kw)
        self.touch = touch                      # an ffd.field.hud.FrameTouch, or None (inert)
        self.step, self.map_key, self.key_select = step, map_key, key_select
        self.player_action, self.player_state_event = player_action, player_state_event
        self.message_select, self.e3 = message_select, e3
        self.active_item = active_item          # the widget's active item: None, 'menu', 'save'


def is_move_player_active(sched, env):
    m = sched.m
    return not (env.player_action or env.player_state_event or sched.sync_event_active()
                or m.r32(S.MODE) != m.r32(S.NEXT_MODE))


def is_save_menu_enabled(sched, const):
    fc = sched.m.fc
    if fc[0xdc36] and fc[0xdc31]:
        return False
    return sched.is_save_enabled(const, const)


def _reset_buttons(sched, env, menu, save, hooks, param=0, clear_tap=False):
    """ResetSystemMenuButtonState(param, clear_tap): with *clear_tap* the touch's tap is consumed."""
    if env.active_item == 'menu':
        hooks.append(('MenuWidget::ResetSelectState',))
    menu.hide(); save.hide()
    sched.m.w32(MENU_WAIT, param + 5)
    t = getattr(env, 'touch', None)
    if clear_tap and t is not None:
        t.tap = False


def main_process(sched, const, env, hooks, menu, save, af0=None):
    m, fc = sched.m, sched.m.fc
    w = sched.world
    w.player_move_end = sched.check_trigger(STEP_END, 0)
    w.key_select = env.key_select
    sched.check_range_event()
    sched.move_events()
    sched.mirror_triggers()
    sched.clear_triggers()
    m.w32(S.TRIG_COUNT, 0)
    fc[TRIG_CLEARED] = 0
    hooks.append(('FieldClass::MoveChara',))
    if env.step:
        sched.add_trigger(STEP_END, 0)
    c7 = _s32(m.r32(CNT7))
    m.w32(CNT5, m.r32(CNT5) - 1)
    m.w32(CNT7, c7 - 1)
    if c7 - 1 != 0 and c7 > 0:
        m.w32(FRAMES, 0)
    hooks.append(('FieldClass::MoveMessage',))
    hooks.append(('FieldClass::MoveSentence',))
    if fc[MAP_NAME]:
        close = bool(env.map_key)
        if sched.check_trigger(STEP_END, 0):
            close |= _s32(VM.get_variable(m, 0, const[0x2f])) & 0xFFFFFFFF == const[0x87]
        fc[MAP_NAME] = int(not close)
    hooks.append(('FieldClass::MoveShake',))
    sched.move_timer()
    for h in ('MoveScroll', 'MoveFar', 'MoveBGLayerAnime'):
        hooks.append(('FieldClass::' + h,))
    three_d = m.r32(0xaf0) == 1
    if three_d:
        hooks.append(('FieldClass::Set3DMode',))
    else:
        v = m.r32(0x14)
        for off in (0xdbb8, 0xdbbc, 0xdbc0):
            m.w32(off, v)
        m.w32(0xfc1c, 0)
        wd, ht = struct.unpack_from('<ff', fc, 0xc)
        struct.pack_into('<ff', fc, 0xfc14, wd * 0.5, ht * 0.5)
    for h in ('FieldClass::MoveFade', 'FieldClass::MoveEffect', 'PaletteCtrlClass::PaletteExec'):
        hooks.append((h,))
    if three_d:
        m.w32(0xf8c4, m.r32(0xc7c + _s32(m.r32(0x9d78)) * 200))
        for h in ('MoveOblique', 'MoveMapZoom', 'MoveMiniMap'):
            hooks.append(('FieldClass::' + h,))
    hooks.append(('MenuWidget::Update',))
    hooks.append(('FieldClass::SyncScriptButton',))
    busy = sched.sync_event_active() or (m.r32(S.NEXT_MODE) ^ m.r32(S.MODE)) >> 16 != 0
    t = getattr(env, 'touch', None)              # (None: no touch input — the block is inert)
    if busy or _s32(m.r32(CNT7)) >= 1:
        if t is not None:
            HU.touch_busy(t, hooks)
        fc[MENU_TOUCH] = 0
    elif t is not None and _s32(m.r32(FRAMES)) >= 16:
        HU.touch_main(t, hooks)
    if busy:
        _reset_buttons(sched, env, menu, save, hooks, clear_tap=True)
    else:
        show_save = False
        if not is_move_player_active(sched, env):
            _reset_buttons(sched, env, menu, save, hooks)
        else:
            if not m.gc.get(GC_MENU_ENABLE, 0) & 1:
                if env.active_item == 'menu':
                    hooks.append(('MenuWidget::ResetSelectState',))
                menu.hide(); save.hide()
                m.w32(MENU_WAIT, 5)
            else:
                if not fc[MAP_NAME] and _s32(m.r32(FRAMES)) > 15:
                    v = _s32(m.r32(MENU_WAIT))
                    m.w32(MENU_WAIT, v - 1)
                    if v < 0:
                        menu.shown = 0x101
                if not fc[SUSPEND_SAVED] and _s32(m.gc.get(GC_BANK, 0)) != 0xe:
                    if not env.e3:
                        hooks.append(('GameClass::SaveSuspendData',))
                    fc[SUSPEND_SAVED] = 1
            show_save = not fc[MAP_NAME] and is_save_menu_enabled(sched, const) and not env.e3
        if show_save:
            save.shown = 0x101
        else:
            if env.active_item == 'save':
                hooks.append(('MenuWidget::ResetSelectState',))
            save.hide()
        if menu.shown & 0xff:
            menu.fade()
        if save.shown & 0xff:
            save.fade()
        if t is not None:
            HU.touch_tail(t, fc[MENU_TOUCH], hooks)
        fc[MENU_TOUCH] = 1
    m.w32(FRAMES, m.r32(FRAMES) + 1)


def mode_main(sched, const, env, hooks, menu, save):
    m = sched.m
    main_process(sched, const, env, hooks, menu, save)
    c = m.r32(S.MODE)
    nxt = None
    if c == 0x21000:
        nxt = 0x100000
    elif c == 0x20101:
        hooks.append(('FieldClass::MoveMessageSelect',))
        if not env.message_select:
            nxt = 0x20000
    elif c == 0x20000:
        hooks.append(('FieldClass::MovePlayer',))
    elif (m.r32(S.NEXT_MODE) ^ c) >> 16 == 0:
        if not sched.is_root_wait(_s32(m.r32(S.MODE_PARAM))):
            nxt = 0x20000
    if nxt is not None:
        m.prints += 3
        m.w32(S.NEXT_MODE, nxt)
        m.w32(S.NEXT_PARAM, 0)
    m.w32(0xc34, m.r32(0xc34) + 1)


def field_frame(sched, const, env, hooks, menu, save):
    """One SceneMain call in any main / pause family."""
    MD.scene_main(sched, const, env, hooks, main=lambda: mode_main(sched, const, env, hooks, menu, save))

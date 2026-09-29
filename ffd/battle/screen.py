"""Screen layers and shakes — the presentation tail of ``BattleMain``.

Reference model of the original Android routines (``fx:N`` = line of the
decompile; spec ``docs/formats/battle_resolution.md`` §8.16):

* ``ShakeExec(int*)`` fx:64793 — one 7-word shake block (flags, x, y, amplitude x,
  amplitude y, counter, period).  While flags bit0 is set the counter runs up to the
  period; then each axis with a positive amplitude draws **GameClass::Rand(amp)**
  (+1 when the axis offset was 0) signed by flags bit1, the counter restarts and bit1
  toggles.  This is the only gameplay-visible effect of the screen code: a running
  shake **consumes the shared RNG** once per axis per period.
* ``ScreenEffectExec(int*)`` fx:64890 — one 11-word screen layer (mode word; +0x14
  fade counter, +0x18 fade reload; +0x20 flash counter, +0x24 flash reload, +0x28
  flash repeats).  Mode bit5 = flash running (bit4 = still repeating), bit1 = fade
  running, bit2 = fade loops (bit3 toggles the direction), bit0 = layer on.
* ``BtlBgExec()`` fx:64834 — ShakeExec(BC+0xe4) then ScreenEffectExec on layer A
  (BC+0x50) inlined.
* ``BattleMain`` fx:62884 tail — ShakeExec(BC+0x100) (actor shake; its offsets go to
  the actors' draw objects), BtlBgExec, then layers C (BC+0x7c) and B (BC+0xa8) inlined
  (same logic as ScreenEffectExec), PaletteExec, BC+0 frame counter + 1.

Only BattleClass words BC+0x50..+0x118 change (``Battle.bcw`` / ``set_bcw``), plus RNG
draws.  HIGH (ARM oracle ``bgexec`` / ``shake`` / ``scrfx`` routine families).
"""

from __future__ import annotations

from .actor import Battle, call
from .cint import s32

#: the three screen layers (A background flash / fade, C area flash, B top layer)
LAYER_A, LAYER_C, LAYER_B = 0x50, 0x7c, 0xa8
#: the two shake blocks (background, actors)
SHAKE_BG, SHAKE_ACTORS = 0xe4, 0x100


def shake_exec(bt: Battle, base: int) -> None:
    """BattleClass::ShakeExec fx:64793 on the shake block at ``BC+base``."""
    w = lambda k: bt.bcw(base + 4 * k)                   # noqa: E731
    flags = w(0)
    if not flags & 1:
        return
    cnt = s32(w(5) + 1)
    bt.set_bcw(base + 20, cnt)
    if w(6) > cnt:
        return
    sign = -1 if flags & 2 else 1
    for k in (1, 2):                                     # x (amp word 3), then y (amp word 4)
        amp = w(k + 2)
        if amp > 0:
            old = w(k)
            v = bt.rand(amp)
            if old == 0:
                v += 1
            bt.set_bcw(base + 4 * k, s32(v * sign))
    bt.set_bcw(base + 20, 0)
    bt.set_bcw(base, flags ^ 2)


def screen_effect_exec(bt: Battle, base: int) -> None:
    """BattleClass::ScreenEffectExec fx:64890 on the layer at ``BC+base`` (also what
    BtlBgExec does for layer A and BattleMain inlines for layers C and B)."""
    mode = mode0 = bt.bcw(base) & 0xFFFFFFFF
    if mode0 >> 5 & 1:                                   # flash
        cnt = bt.bcw(base + 0x20)
        if cnt >= 1:
            bt.set_bcw(base + 0x20, cnt - 1)
        else:
            rep = bt.bcw(base + 0x28)
            done = True
            if rep != 0:
                rep1 = s32(rep - 1)
                bt.set_bcw(base + 0x28, rep1)
                bt.set_bcw(base + 0x20, bt.bcw(base + 0x24))
                if rep1 != 0 and rep > 0:
                    done = False
                else:
                    mode = mode0 & 0xffffffef            # last pass: stop repeating
                    bt.set_bcw(base, mode)
                    done = rep1 == 0                     # negative count: keeps flashing
            if done:
                mode = mode0 & 0xffffffcf
                bt.set_bcw(base, mode)
    if mode >> 1 & 1:                                    # fade
        cnt = bt.bcw(base + 0x14)
        if cnt >= 1:
            bt.set_bcw(base + 0x14, cnt - 1)
            return
        if not mode >> 2 & 1:
            mode &= 0xfffffffe                           # one-shot fade ends: layer off
        else:
            if mode & 8:
                mode &= 0xfffffffe
            mode ^= 8                                    # looping fade: turn round
            bt.set_bcw(base + 0x14, bt.bcw(base + 0x18))
        bt.set_bcw(base, mode)


def btl_bg_exec(bt: Battle) -> None:
    """BattleClass::BtlBgExec fx:64834: the background shake, then layer A."""
    call(bt, 'ShakeExec', shake_exec, bt, SHAKE_BG)
    screen_effect_exec(bt, LAYER_A)


def message_timer_exec(bt: Battle, touched: bool = False) -> None:
    """BattleMain state 2 (fx:63075): the top message (BC+0x7c6c on) with timer BC+0x7d70:
    −1 stays, −2 waits for a touch (``touched``: SE 1, message off), below −2 counts up,
    positive counts down and switches the message off at 0.  MEDIUM (decompile)."""
    if not bt.msg_on or bt.msg_timer == -1:
        return
    t = bt.msg_timer
    if t == -2:
        bt.hook('GetTouchInfo')
        if touched:
            bt.hook('SoundCtrlClass::ReserveSE', 1)
            bt.msg_on = 0
    elif t < -2:
        bt.msg_timer = t + 1
    elif t != 0:
        bt.msg_timer = t - 1
        if t - 1 == 0:
            bt.msg_on = 0


def battle_main_screen(bt: Battle) -> None:
    """The screen part of BattleMain's tail (fx:63117–63231): actor shake, BtlBgExec,
    layers C and B; the frame counter BC+0 is not modelled (no gameplay reader)."""
    call(bt, 'ShakeExec', shake_exec, bt, SHAKE_ACTORS)
    call(bt, 'BtlBgExec', btl_bg_exec, bt)
    screen_effect_exec(bt, LAYER_C)
    screen_effect_exec(bt, LAYER_B)

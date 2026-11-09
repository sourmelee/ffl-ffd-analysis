"""Replay of ``tests/fixtures/hud_vectors.json`` (``fforacle.menus.hud/1``, 0.38.0): programs of
touch-panel states, ``MenuWidget::Update`` frames, slide-pad calls and draws on the menu text's
synthetic GameClass world (``ffd.menus.text_vectors``), run by ``ffd.menus.touch`` /
``ffd.menus.slide_pad`` / ``ffd.field.hud``; the output as ``tools/hud_oracle.py`` records it
from the original routines (returns, the world diff, the recorded calls, the GL calls).
"""

from __future__ import annotations

import json
import struct

from ..effects.keyframe import f32
from ..text.vectors import compact, digest, _is_digest
from . import slide_pad as SP
from . import screens_save as SV
from . import text_vectors as MV
from . import mem as M
from . import touch as TC

SCHEMA = 'fforacle.menus.hud/1'
FAMILIES = ('touch', 'paddraw', 'field')


def _hx(v: float) -> str:
    return struct.pack('<f', v).hex()


class _Screens(SV.SaveScreens):
    """The menu screens' object with the pad's sprite draw (the ``MtxTexture&`` overload)."""

    def anm_data_draw_t(self, data, tex, ident, frame, x, y, z, mode, colour):
        from ..images.graphics3d import _s32
        self.g._call('MtxAnmData::DrawT', data, tex, _s32(ident), _s32(frame), _hx(f32(x)), _hx(f32(y)),
                     _hx(f32(z)), _s32(mode), _s32(colour))


def program(case, handle) -> dict:
    """Run a program on the world: *handle(ctx, op)* → the op's result (ctx: ``env``, ``sc``,
    ``touch``, ``pad``)."""
    st = case['state']
    env = MV.Env(st)
    sc = _Screens(env.game, env.g, lambda: 0, lambda: 0, {k: v[1] for k, v in st.get('globals', {}).items()})
    sc.anm_data_draw = sc.anm_data_draw_t
    hud = st['hud']
    t = TC.Touch(env.mem, hud['ti'], M.GC_BASE, env.calls)
    rect = tuple(hud['rect'])
    pad = SP.SlidePad(t, lambda: rect)
    ctx = {'env': env, 'sc': sc, 'touch': t, 'pad': pad}
    ret: list = []
    for op in case['args']['ops']:
        try:
            if op[0] == 'sync':
                env.font.sync(bool(op[1] & 1))
                ret.append(None)
            elif MV._common(env, sc, op):
                ret.append(None)
            elif op[0] == 'wf':
                env.mem.wf32(op[1], op[2])
                ret.append(None)
            else:
                ret.append(handle(ctx, op))
        except (RuntimeError, MemoryError):
            ret.append('hang')
            break
    if 'hang' in ret:
        return {'ret': ret}
    return env.output(ret)


def _touch_op(ctx, op):
    t, pad, sc, mem = ctx['touch'], ctx['pad'], ctx['sc'], ctx['env'].mem
    k, a = op[0], op[1:]
    if k == 'touch':
        for off, b in zip((TC.T_DOWN, TC.T_HELD, TC.T_HELD2, TC.T_UP, TC.T_TAP), a[:5]):
            mem.w8(t.ti + off, b)
        mem.wf32(t.ti + TC.T_POS, a[5])
        mem.wf32(t.ti + TC.T_POS + 4, a[6])
        return None
    if k == 'update':
        t.update(a[0])
        return None
    if k == 'active':
        TC.set_active(t, a[0], a[1])
        return None
    if k in ('reset', 'select'):
        TC.reset_active(t, a[0], select=k == 'select')
        return None
    if k == 'wdraw':
        _widget_draw(ctx, a[0])
        return None
    if k == 'paddraw':
        pad.draw(a[0], sc, sc.g)
        return None
    if k == 'dir':
        return pad.calc_dir(a[0])
    if k == 'dirlen':
        out = []
        d = pad.calc_dir(a[0], out)
        return [d, _hx(out[0] if out else -1.0)]
    if k == 'subdir':
        return pad.calc_sub_dir(a[0])
    if k == 'angle':
        return _hx(pad.calc_angle(a[0]))
    if k == 'clen':
        return _hx(pad.calc_length(a[0]))
    if k == 'cmove':
        return [_hx(v) for v in pad.calc_move(a[0])]
    if k == 'psize':
        return _hx(pad.pad_size())
    if k == 'padupd':
        pad.update(a[0])
        return None
    raise ValueError(k)


def _widget_draw(ctx, w):
    """``MenuWidget::Draw`` with the pad's draw plugged into the widgets' table."""
    from . import widgets as W
    sc, pad = ctx['sc'], ctx['pad']
    old = W.DRAW['JobsMenuSlidePad']
    W.DRAW['JobsMenuSlidePad'] = lambda s, it: pad.draw(it, s, s.g)
    try:
        W.draw_widget(sc, w)
    finally:
        W.DRAW['JobsMenuSlidePad'] = old


def model_touch(case) -> dict:
    return program(case, _touch_op)


HEAP = 0x5400_0000                                  # the routines' heap (FieldClass, items): not compared


def model_field(case) -> dict:
    from ..field import hud as HU
    from ..text import layout as L
    st = case['state']
    evs = st['hud'].get('events', [])
    waiting = any(n >= 1 and f4 == 0 and f0 == 1 for n, f0, f4 in evs)
    box = {}

    def cls_of(it):
        from . import widgets as W
        return W.TAG_CLASS.get(box['mem'].u64(it), '?')

    def handle(ctx, op):
        env, t, sc = ctx['env'], ctx['touch'], ctx['sc']
        if 'hud' not in box:
            box['mem'] = env.mem
            heap = HU.Heap(env.mem, HEAP, 0x80000)
            fc = heap.new(0x10000)
            box['hud'] = HU.FieldHud(t, heap, fc, env.game, lambda s: L.get_string_width(env.g, s), env.calls)
        hu = box['hud']
        k, a = op[0], op[1:]
        if k == 'dump':
            return HU.dump(env.mem, hu.fc, cls_of)
        if k == 'init':
            hu.scene_init()
        elif k == 'sbinit':
            hu.init_script_buttons()
        elif k == 'sbadd':
            env.put_str(bytes.fromhex(a[1]))
            hu.add_script_button(a[0], bytes.fromhex(a[1]), a[2], a[3], a[4], a[5], bool(a[6]), bool(a[7]))
        elif k == 'sbremove':
            hu.remove_script_button(a[0])
        elif k == 'sbrelease':
            hu.release_script_buttons()
        elif k == 'sbsync':
            hu.sync_script_buttons(waiting, bool(a[0]), bool(a[1]))
        elif k == 'sbpush':
            return int(hu.is_select_push_enabled())
        elif k == 'sbid':
            return hu.push_id()
        elif k == 'rstate':
            hu.reset_system_menu_state()
        elif k == 'rbtn':
            hu.reset_system_menu_button_state(a[0], bool(a[1]))
        elif k == 'wres':
            w = env.mem.u64(hu.fc + HU.WIDGET)
            env.mem.w32(w + TC.W_RESULT, a[0])
            env.mem.w32(w + TC.W_RESULT + 4, a[1])
        elif k == 'wtap':
            env.mem.w8(t.ti + TC.T_TAP, a[0])
        elif k == 'wact':
            w = env.mem.u64(hu.fc + HU.WIDGET)
            it = (env.mem.u64(hu.fc + HU.SB_ITEMS + 8 * a[0]) if isinstance(a[0], int)
                  else env.mem.u64(hu.fc + {'menu': HU.MENU_BTN, 'save': HU.SAVE_BTN, 'pad': HU.PAD}[a[0]]))
            env.mem.w64(w + TC.W_ACTIVE, it)
        elif k == 'wi':
            it = env.mem.u64(hu.fc + {'menu': HU.MENU_BTN, 'save': HU.SAVE_BTN, 'pad': HU.PAD}[a[0]])
            env.mem.write(it + a[1], (a[3] & ((1 << 8 * a[2]) - 1)).to_bytes(a[2], 'little'))
        elif k == 'fupdate':
            t.update(env.mem.u64(hu.fc + HU.WIDGET))
        elif k == 'fdraw':
            _widget_draw(ctx, env.mem.u64(hu.fc + HU.WIDGET))
        else:
            return _touch_op(ctx, op)
        return None
    return program(case, handle)


MODELS = {'touch': model_touch, 'paddraw': model_touch, 'field': model_field}


def model_vector(case) -> dict:
    return MODELS[case['case']](case)


def replay(vec):
    """(model output == ``vec['expect']``, the model output)."""
    got = json.loads(json.dumps(model_vector(vec)))
    for k, v in vec['expect'].items():
        if _is_digest(v) and k in got and not _is_digest(got[k]):
            got[k] = digest(got[k])
    return got == vec['expect'], got


__all__ = ['SCHEMA', 'FAMILIES', 'program', 'model_vector', 'replay', 'compact']

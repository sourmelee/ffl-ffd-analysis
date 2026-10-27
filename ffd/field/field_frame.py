"""The field's whole frame on the screen: ``DrawMapField``, ``DrawMapAll`` at GL level, the
encounter transition and the scene's layering.

Reference model of ``FieldClass::DrawMapField`` / ``DrawMapAll`` / ``DrawEncountEffect`` (both)
/ ``CreateEncountEffectScreen`` and the order of ``SceneDraw`` / ``DrawMainProcess`` /
``DrawModeBattlePause`` (spec ``docs/formats/maps.md`` "The frame"; HIGH: ARM,
``tools/fieldview_oracle.py`` families ``mapfield``, ``encount``, ``scene``).  It composes the
models of the parts: ``field_view`` (2D / 3D view, fog), ``backdrop`` (far, BG layer animation),
``draw_order`` (the sort), ``map_draw`` (chips), ``chara_draw`` (charas), the effect draw
(``keyframe.draw_ops`` → ``graphics3d.apply_efc_ops``), ``ffd.effects.obj_draw`` (effect
objects) and ``screen_draw`` (filter, fade).

**DrawMapField(gfx, zoom)** (nothing without a chip world, FC+0xdc40): push; the 2D view
(``field_view.set_2d_view``); depth test off; ``DrawFar``; in view mode 1 ``Set3DMode`` +
``Set3DFog``, else fog off; depth test off; the zoom vector FC+0xdbb8 is moved to FC+0xdbc4 and
replaced by (1, 1, 1), ``Scale(dbc4, 1)``, ``Scale(zoom, zoom, zoom, 1)``; FC+0xf8cc =
``Invert(ViewPort(0, 0, w, h))``, FC+0xf90c = ``Invert(projection)``, FC+0xf94c =
``Invert(modelview)``; ``DrawBGLayerAnime``; ``DrawMapAll(gfx, FC+0xdbd0)``; fog off; depth test
off; ``DrawEffect`` (effect objects); FC+0xdbb8 ← FC+0xdbc4; pop; ``DrawScreenFilter``.

**DrawMapAll(gfx, m)**: the draw order of ``SortIndexOfChara`` (324 slots, until −1); before
each entry depth test off; effect *i* → ``MtxEfcCtrl::Draw(FC+0xdc60[i], gfx, m)``; layer *l*
(< the layer count, tiled) → ``DrawMapChips(l, scroll[l].+0x28, +0x2c)``; chara *c* →
``DrawChara(gfx, chara c, m)``; one more depth test off at the end.

**DrawEncountEffect(gfx, _, t, T, flags, fade_start)** (called with FC+0xfb90 / 0xfb94 /
0xfb9c / 0xfb98): depth test off; when bit 1 of **FC+0xfb9c** is set the player chara's
(``*(FC+0x9a68)``) flag bits 0xc00 are cleared for the zoomed redraw — ``DrawMapField`` at zoom
fma(|SinToDeg(t · 360 / T)|, 0.8, fma(t / T, 0.6, 1)) — and put back; with bit 1 of *flags*
and both bits set the player is then drawn unzoomed on top (push, the 2D or 3D view again, the
zoom vector moved as above, ``DrawChara(gfx, player, FC+0xdbd0)``, pop); ``DrawFade``; the
transition's effect controller FC+0xfba8 (``MtxEfcCtrl::Draw(…, NULL)``); with bit 3 of
*flags* and t − fade_start ≥ 1 white at alpha (t − fs) · 255 / (T − fs); depth test on.
``DrawEncountEffect(gfx)`` (no caller) forwards FC+0xfb90 / 0xfb94 / 0xfb9c / 0xfb98.
``CreateEncountEffectScreen(gfx)`` (no caller): with bit 0 of FC+0xfb9c, the same hide /
``DrawMapField(1)`` / restore, then ``Flush``, ``ClearView``, ``Flush``.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence

from ffd.effects.keyframe import f32
from ffd.field import backdrop as BD
from ffd.field import chara_draw as CD
from ffd.field import draw_order as DO
from ffd.field import field_view as FV
from ffd.field import map_draw as MD
from ffd.field import screen_draw as SD
from ffd.field.field_view import FieldWords
from ffd.field.screen import sdiv
from ffd.effects import obj_draw as OD
from ffd.images import graphics3d as G

ZOOM, ZOOM_KEPT, TRANSPOSE = 0xdbb8, 0xdbc4, 0xdbd0
INV_VP, INV_PROJ, INV_MV = 0xf8cc, 0xf90c, 0xf94c
FOG_FADE = (0xf9d4, 0xf8bc, 0xf8ac)          # what DrawChara reads in 3D: fog end, far.w, distance
VIEW_MODE = 0xaf0
ENC_PEEK = 0.6
ENC_PULSE = 0.8
HIDE = 0xc00
MAX_ENTRIES = 324
PLAYER = 0x9a68                             # pointer to the player chara (in the chara table)
CHARAS, CHARA_SIZE = 0xc68, 200
DO_EFC_N, DO_THRESH, DO_SHAKE, DO_SHAKE_XY, DO_MASK = 0xe460, 0xdc2c, 0xda78, 0xda88, 0xda98


def _s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


class Effect:
    """A field effect controller as ``DrawMapAll`` / ``DrawEncountEffect`` draw it: its draw
    operations (``keyframe.draw_ops(..., tag_layers=True)``, computed from the state the
    controller holds) and its layer references (``graphics3d.apply_efc_ops``)."""

    def __init__(self, ops: List[tuple], refs: Sequence[tuple]):
        self.ops, self.refs = ops, list(refs)

    def draw(self, g: G.Graphics3D, matrix: Optional[Sequence[float]]) -> None:
        G.apply_efc_ops(g, self.ops, matrix, self.refs)


class FieldFrame:
    """Everything the frame reads: the FieldClass words (*fw*, the master copy), field_constant
    (*const*), the draw-order scene, the map sheets (two textures) and each layer's two
    primitives, the charas' view (controllers, shadows, extra words), the backdrop (far / BG
    controllers), the effect controllers FC+0xdc60 (by index), the encounter's FC+0xfba8, the
    effect objects and the player chara's index."""

    def __init__(self, fw: FieldWords, const: bytes, scene: DO.Scene, map_tex, layer_prims,
                 cv: CD.CharaView, bd: BD.Backdrop, effects: Dict[int, Effect],
                 enc_effect: Optional[Effect] = None, objects: Sequence = (), player: int = 0,
                 gc_colour: int = 0):
        self.fw, self.const, self.scene = fw, const, scene
        self.map_tex, self.layer_prims = list(map_tex), list(layer_prims)
        self.cv, self.bd, self.effects = cv, bd, dict(effects)
        self.enc_effect, self.objects, self.player = enc_effect, list(objects), player
        self.gc_colour = gc_colour

    def screen(self):
        return tuple(self.fw.fs(FV.SCREEN, 2))


# ------------------------------------------------------------------ DrawMapAll ---
def draw_map_all(ff: FieldFrame, g: G.Graphics3D, matrix: Sequence[float]) -> None:
    """``FieldClass::DrawMapAll(gfx, matrix)``."""
    fw, sc = ff.fw, ff.scene
    sc.m1, sc.m2 = list(g.m[0]), list(g.m[1])
    sc.cam = (fw.f(BD.CAM), fw.f(BD.CAM + 4))
    sc.zoom = (fw.f(ZOOM), fw.f(ZOOM + 4))
    sc.view = fw.i32(VIEW_MODE)
    idx, _keys = DO.sort_index(sc)
    n = len(sc.world.layers)
    inv = [fw.fs(off, 16) for off in (INV_VP, INV_PROJ, INV_MV)]
    ff.cv.screen = ff.screen()
    ff.cv.zoom = tuple(fw.fs(ZOOM_KEPT, 3))
    ff.cv.fade = tuple(fw.f(off) for off in FOG_FADE)
    for v in idx[:MAX_ENTRIES]:
        if v == -1:
            break
        g.set_depth_test(0)
        kind, k = v & 0xFF000000, v & 0xFFFFFF
        if kind == DO.T_EFFECT:
            e = ff.effects.get(k)
            if e is None:
                raise ValueError(f'effect {k} has no controller (the original reads a null pointer)')
            e.draw(g, matrix)
        elif kind == DO.T_LAYER:
            if k < n and sc.world.layers[k].tiles:
                s = sc.scroll_of(k)
                mv = MD.MapView(sc.world, ff.screen(), sc.cam, sc.view, *inv, ff.map_tex,
                                ff.layer_prims[k])
                MD.draw_map_chips(mv, g, k, _s32(s[2]), _s32(s[3]))
        elif kind == DO.T_CHARA:
            CD.draw_chara(ff.cv, g, sc.chara(k), list(matrix))
    g.set_depth_test(0)


# ------------------------------------------------------------------ DrawMapField ---
def draw_map_field(ff: FieldFrame, g: G.Graphics3D, zoom: float) -> None:
    """``FieldClass::DrawMapField(gfx, zoom)``."""
    fw = ff.fw
    g.push_matrix()
    FV.set_2d_view(fw, g)
    g.set_depth_test(0)
    BD.draw_far(ff.bd, g)
    if fw.i32(VIEW_MODE) == 1:
        FV.set_3d_mode(fw, g)
        FV.set_3d_fog(fw, g, ff.const)
    else:
        g.set_fog_enable(0)
    g.set_depth_test(0)
    _move_zoom(fw, g)
    g.scale(f32(zoom), f32(zoom), f32(zoom), 1.0)
    w, h = ff.screen()
    fw.set_fs(INV_VP, G.mat_invert(G.mat_viewport(0.0, 0.0, w, h)))
    fw.set_fs(INV_PROJ, G.mat_invert(g.m[1]))
    fw.set_fs(INV_MV, G.mat_invert(g.m[0]))
    ff.bd.inv = [fw.fs(off, 16) for off in (INV_VP, INV_PROJ, INV_MV)]
    BD.draw_bg_layer_anime(ff.bd, g)
    draw_map_all(ff, g, fw.fs(TRANSPOSE, 16))
    g.set_fog_enable(0)
    g.set_depth_test(0)
    OD.draw_objects(ff.objects, g)
    fw.fc[ZOOM:ZOOM + 12] = fw.fc[ZOOM_KEPT:ZOOM_KEPT + 12]
    g.pop_matrix()
    SD.draw_screen_filter(fw, g)


def _move_zoom(fw: FieldWords, g: G.Graphics3D) -> None:
    """FC+0xdbc4 ← FC+0xdbb8, FC+0xdbb8 ← (1, 1, 1), ``Scale(dbc4, 1)``."""
    fw.fc[ZOOM_KEPT:ZOOM_KEPT + 12] = fw.fc[ZOOM:ZOOM + 12]
    fw.set_fs(ZOOM, [1.0, 1.0, 1.0])
    g.scale(*fw.fs(ZOOM_KEPT, 3), 1.0)


# ------------------------------------------------------------------ encounter ---
def _player(ff: FieldFrame) -> DO.Chara:
    ch = ff.scene.charas.get(ff.player)
    if ch is None:
        ch = ff.scene.charas[ff.player] = DO.Chara()
    return ch


def encount_zoom(sine, t: int, T: int) -> float:
    """fma(|SinToDeg(t · 360 / T)|, 0.8, fma(t / T, 0.6, 1)) (``sdiv`` for the angle)."""
    base = G.fma32(G._div(f32(float(t)), f32(float(T))), f32(ENC_PEEK), 1.0)
    s = abs(sine.sin(f32(float(sdiv(_s32(t * 360), T)))))
    return G.fma32(s, f32(ENC_PULSE), base)


def draw_encount_effect(ff: FieldFrame, g: G.Graphics3D, t: int, T: int, flags: int,
                        fade_start: int) -> None:
    """``FieldClass::DrawEncountEffect(gfx, _, t, T, flags, fade_start)``."""
    fw = ff.fw
    g.set_depth_test(0)
    pl = _player(ff)
    mask = (pl.flags & HIDE) if fw.i32(SD.ENC_FLAGS) & 2 else 0
    pl.flags = _s32(pl.flags ^ mask)
    z = encount_zoom(g.sine, t, T)
    draw_map_field(ff, g, z)
    pl.flags = _s32(pl.flags | mask)
    if flags & 2 and pl.flags & HIDE == HIDE:
        g.push_matrix()
        if fw.i32(VIEW_MODE) == 1:
            FV.set_3d_mode(fw, g)
        else:
            FV.set_2d_view(fw, g)
        _move_zoom(fw, g)
        ff.cv.screen = ff.screen()
        ff.cv.zoom = tuple(fw.fs(ZOOM_KEPT, 3))
        ff.cv.fade = tuple(fw.f(off) for off in FOG_FADE)
        ff.scene.cam = (fw.f(BD.CAM), fw.f(BD.CAM + 4))
        CD.draw_chara(ff.cv, g, pl, fw.fs(TRANSPOSE, 16))
        fw.fc[ZOOM:ZOOM + 12] = fw.fc[ZOOM_KEPT:ZOOM_KEPT + 12]
        g.pop_matrix()
    ss = SD.ScreenState(g, ff.gc_colour)
    SD.draw_fade(ss, g, [fw.i32(SD.FADE_LIVE + 4 * k) for k in range(9)], ff.const)
    ff.gc_colour = ss.gc_colour
    if ff.enc_effect is not None:
        ff.enc_effect.draw(g, None)
    if flags & 8 and _s32(t - fade_start) >= 1:
        a = sdiv(_s32(_s32(t - fade_start) * 255), _s32(T - fade_start))
        g.colour = SD.get_color(0xff, 0xff, 0xff, a)
        g.fill_rect(0, 0, SD.SCREEN_W, SD.SCREEN_H)
    g.set_depth_test(1)


def draw_encount_effect_stored(ff: FieldFrame, g: G.Graphics3D) -> None:
    """``FieldClass::DrawEncountEffect(gfx)`` (unreferenced): the stored arguments."""
    fw = ff.fw
    draw_encount_effect(ff, g, fw.i32(SD.ENC_COUNT), fw.i32(SD.ENC_TIME), fw.i32(SD.ENC_FLAGS),
                        fw.i32(SD.ENC_FADE))


def create_encount_effect_screen(ff: FieldFrame, g: G.Graphics3D) -> None:
    """``FieldClass::CreateEncountEffectScreen(gfx)`` (unreferenced)."""
    fw = ff.fw
    if not fw.i32(SD.ENC_FLAGS) & 1:
        return
    pl = _player(ff)
    mask = (pl.flags & HIDE) if fw.i32(SD.ENC_FLAGS) & 2 else 0
    pl.flags = _s32(pl.flags ^ mask)
    draw_map_field(ff, g, 1.0)
    g.flush()
    g.clear_view()
    g.flush()
    pl.flags = _s32(pl.flags | mask)


# ------------------------------------------------------------------ the scene ---
SCENE_MODE, SCENE_MODE_KEPT = 0xc18, 0xc20
DIM_KIND, DIM_STEP = 0xc38, 0xc3c
BLACKOUT_ON, BLACKOUT_COUNT, BLACKOUT_TIME = 0xc40, 0xc44, 0xc48
MENU_LOCK, MENU = 0xe46c, 0xfbd8
DIM_STEPS = 7
SCALE_WORDS = (1.0, 1.125)                  # SceneDraw's FC+0x14 / +0x18 (2D, 3D scale)
POISON_TINT = 0x00800040
APP_SCALE, APP_RATIO = 0x178, 0x184         # App (g_myApplet): screen / (640, 384), the min


class SceneHooks:
    """The routines ``SceneDraw`` / ``DrawMainProcess`` compose that are modelled elsewhere or
    not at all, as methods; this base records each call into the graphics log as
    ``['call', name, args...]`` and answers the predicates from *answers*.  A full frame
    overrides ``map_field`` (``draw_map_field``) and ``encount_effect``."""

    PREDICATES = ('IsMovePlayerActiveOfTrigger', 'IsDiseaseDamageEnabled', 'IsDamagedPoison',
                  'IsDamagedFloor', 'CheckSyncEventActive')

    def __init__(self, g: G.Graphics3D, answers: Optional[Dict[str, bool]] = None):
        self.g, self.answers = g, dict(answers or {})

    def call(self, name: str, *args) -> None:
        self.g.gl.append(['call', name] + list(args))

    def ask(self, name: str) -> bool:
        self.call(name)
        return bool(self.answers.get(name, False))

    def map_field(self, zoom: float) -> None:
        self.call('DrawMapField', G._arr([zoom]))

    def encount_effect(self, t: int, T: int, flags: int, fade_start: int) -> None:
        self.call('DrawEncountEffect', t, T, flags, fade_start)


def _fill_black(g: G.Graphics3D, alpha: int) -> None:
    g.colour = SD.get_color(0, 0, 0, alpha)
    g.fill_rect(0, 0, SD.SCREEN_W, SD.SCREEN_H)


def draw_main_process(fw: FieldWords, g: G.Graphics3D, hooks: SceneHooks, ss: SD.ScreenState,
                      const: bytes, has_world: bool = True) -> None:
    """``FieldClass::DrawMainProcess(gfx)`` (also ``DrawModeMain``, unreferenced)."""
    if not has_world:
        return
    hooks.map_field(1.0)
    for name in ('DrawTimer', 'DrawMiniMap', 'DrawMapName', 'DrawSentence', 'DrawMoneyWindow'):
        hooks.call(name)
    if hooks.ask('IsMovePlayerActiveOfTrigger'):
        hurt = hooks.ask('IsDiseaseDamageEnabled') and hooks.ask('IsDamagedPoison')
        if hurt or hooks.ask('IsDamagedFloor'):
            g.colour = POISON_TINT
            g.fill_rect(0, 0, SD.SCREEN_W, SD.SCREEN_H)
    if not hooks.ask('CheckSyncEventActive'):
        mode = fw.u32(SCENE_MODE)
        if mode & 0xFFFF0000 != 0x30000 and (fw.u32(SCENE_MODE_KEPT) ^ mode) >> 16 == 0 \
                and fw.i32(MENU_LOCK) <= 0:
            hooks.call('MenuWidget::Draw')
    SD.draw_fade(ss, g, [fw.i32(SD.FADE_LIVE + 4 * k) for k in range(9)], const)
    hooks.call('DrawMessage')
    hooks.call('DrawMessageSelect')
    fw.fc[SD.FADE_KEPT:SD.FADE_KEPT + 0x24] = fw.fc[SD.FADE_LIVE:SD.FADE_LIVE + 0x24]
    g.set_depth_test(1)


def draw_mode_battle_pause(fw: FieldWords, g: G.Graphics3D, hooks: SceneHooks,
                           ss: SD.ScreenState, const: bytes, has_world: bool = True) -> None:
    """``FieldClass::DrawModeBattlePause(gfx)`` (unreferenced): modes 0x40000 / 0x40001 draw
    the main process, 0x40002 the encounter transition."""
    mode = fw.u32(SCENE_MODE)
    if (mode - 0x40000) & 0xFFFFFFFF < 2:
        draw_main_process(fw, g, hooks, ss, const, has_world)
    elif mode == 0x40002:
        _stored_encount(fw, hooks)


def _stored_encount(fw: FieldWords, hooks: SceneHooks) -> None:
    hooks.encount_effect(fw.i32(SD.ENC_COUNT), fw.i32(SD.ENC_TIME), fw.i32(SD.ENC_FLAGS),
                         fw.i32(SD.ENC_FADE))


def scene_draw(fw: FieldWords, g: G.Graphics3D, hooks: SceneHooks, ss: SD.ScreenState,
               const: bytes, scale=(1.0, 1.0), ratio: float = 1.0,
               has_world: bool = True) -> None:
    """``FieldClass::SceneDraw(gfx)`` (``FieldSceneDraw``, from ``GameClass::MainDraw``).
    *scale* / *ratio* are the App's (``g_myApplet``) floats +0x178 / +0x17c (screen w / 640,
    h / 384, ``App::setScreenRatio``) and +0x184 (their minimum): the field is
    trunc(640 · sx / ratio) × trunc(384 · sy / ratio) game pixels — wider than 640 on a wide
    screen."""
    from ffd.effects.keyframe import trunc_i32
    fw.set_fs(FV.SCALE2D, list(SCALE_WORDS))
    fw.set_fs(ZOOM, [1.0, 1.0, 1.0])
    w = G._div(f32(f32(scale[0]) * 640.0), f32(ratio))
    h = G._div(f32(f32(scale[1]) * 384.0), f32(ratio))
    fw.set_fs(FV.SCREEN, [float(trunc_i32(w)), float(trunc_i32(h))])
    mode = fw.u32(SCENE_MODE)
    fam = ((mode - 0x10000) & 0xFFFFFFFF) >> 16
    main = lambda: draw_main_process(fw, g, hooks, ss, const, has_world)   # noqa: E731
    if fam == 0:
        SD.draw_fade(ss, g, [fw.i32(SD.FADE_KEPT + 4 * k) for k in range(9)], const)
    elif fam in (1, 5, 0xf):
        main()
    elif fam == 2:
        _dim(fw, g, main)
    elif fam == 3:
        if (mode - 0x40000) & 0xFFFFFFFF < 2:
            main()
        elif mode == 0x40002:
            _stored_encount(fw, hooks)
    elif fam == 4:
        main()
        if mode == 0x50001:
            hooks.call('DrawConnectCertify')
    if fw.fc[BLACKOUT_ON]:
        n = max(0, _s32(fw.i32(BLACKOUT_TIME) - fw.i32(BLACKOUT_COUNT)))
        a = sdiv(_s32(n * 255), fw.i32(BLACKOUT_TIME))
        if a >= 1:
            _fill_black(g, a)


def _dim(fw: FieldWords, g: G.Graphics3D, main) -> None:
    """Mode 0x3xxxx: FC+0xc38 = 1 black; else the main process dimmed by FC+0xc3c / 7 (0
    darkening, 2 brightening)."""
    if fw.i32(DIM_KIND) == 1:
        _fill_black(g, 0xff)
        return
    main()
    kind = fw.i32(DIM_KIND)
    if kind == 1:
        _fill_black(g, 0xff)
        return
    if kind == 2:
        n = max(0, _s32(DIM_STEPS - fw.i32(DIM_STEP)))
    elif kind == 0:
        n = min(DIM_STEPS, fw.i32(DIM_STEP))
    else:
        return
    v = _s32(n * 255)
    if v >= DIM_STEPS:
        _fill_black(g, sdiv(v, DIM_STEPS))


def scene_words(fw: FieldWords, sc: DO.Scene) -> None:
    """Write into *fw* the FieldClass words a draw-order scene (and its chip world) stands for —
    what the routines read back as plain words: the map size, layer count, clear chip, frame,
    slots, view mode, effect count, overhead threshold, shake, the camera / zoom pair and the
    charas' sort fields (the chara table FC+0xc68, 200 bytes each).  ``Set3DMode``'s camera
    height is a chara's word, for one."""
    from ffd.field import chips as C
    w = sc.world
    fw.set_i(C.FC_W, w.w)
    fw.set_i(C.FC_H, w.h)
    fw.set_i(C.FC_LAYERS_N, len(w.layers))
    fw.set_i(C.FC_CLEAR, w.clear)
    fw.set_i(C.FC_FRAME, w.frame)
    for s in range(2):
        for k in range(4):
            fw.set_i(C.FC_SLOTS + 16 * s + 4 * k, w.slots[s][k])
            fw.set_i(C.FC_TINFO + 16 * s + 4 * k, w.tinfo[s][k])
    fw.set_i(VIEW_MODE, sc.view)
    fw.set_i(DO_EFC_N, len(sc.effects))
    fw.set_i(DO_THRESH, sc.threshold)
    fw.set_i(DO_SHAKE, sc.shake)
    fw.set_i(DO_SHAKE_XY, sc.shake_xy[0])
    fw.set_i(DO_SHAKE_XY + 4, sc.shake_xy[1])
    for k, v in enumerate(sc.mask):
        fw.set_i(DO_MASK + 4 * k, v)
    fw.set_fs(BD.CAM, [f32(v) for v in sc.cam])
    fw.set_fs(ZOOM, [f32(v) for v in sc.zoom])
    for c, ch in sc.charas.items():
        a = CHARAS + CHARA_SIZE * c
        for off, v in zip(DO.Chara.OFFSETS, ch.as_list()):
            fw.set_i(a + off, v)


__all__ = ['FieldFrame', 'Effect', 'draw_map_all', 'draw_map_field', 'draw_encount_effect',
           'draw_encount_effect_stored', 'create_encount_effect_screen', 'encount_zoom',
           'scene_words', 'SceneHooks', 'scene_draw', 'draw_main_process',
           'draw_mode_battle_pause']

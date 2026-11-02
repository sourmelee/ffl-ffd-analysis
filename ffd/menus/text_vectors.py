"""Menu-text vectors (``tests/fixtures/menu_text_vectors.json``, schema ``fforacle.menus.text/1``):
encoding and replay against the menu-drawing models.

A vector is ``{case, state, args, expect}``.  ``state`` = the synthetic Java font, the graphics
and the font (as in :mod:`ffd.text.vectors`) plus ``world``: the regions of the synthetic
GameClass image and the tables, strings and objects it points at
(:func:`ffd.menus.mem.encode`), mapped at the same addresses on both sides, and ``syn``: the seeds
of the injected callee answers.  ``args.ops`` is the program; ``expect`` holds each op's result
(``ret``), the GL calls with the recorded window / icon / sprite / image calls (``gl``), the JNI
calls (``java``), the font and graphics state, and the world bytes that changed (``world``).
"""

from __future__ import annotations

import json
from typing import Callable, Dict, List

from ..effects.keyframe import SineTable, f32
from ..images import graphics3d as G
from ..text import font as F
from ..text import layout as L
from ..text import tokens as T
from ..text.vectors import TEX_NAME, SynthFont, _model_java_log, compact, digest, _is_digest
from . import draw as D
from . import screens_misc as SX
from . import screens_save as SV
from . import widgets as W
from . import mem as M

SCHEMA = 'fforacle.menus.text/1'
SCRATCH = M.WORLD_BASE + M.WORLD_SIZE + 0x100_0000   # strings a program hands in (not compared)
FAMILIES = ('token', 'layout', 'screen', 'items', 'widget', 'jobs', 'misc', 'shop', 'save')


# ------------------------------------------------------------------ injected callees ---
def syn_ref_var(seed: int) -> Callable[[int], int]:
    """``FieldClass::GetReferenceVariable(fc, 0, 2, n)`` answered from a seed."""
    return lambda n: ((n * 0x9E3779B1 + seed) >> 9 & 0xFFFFFFFF) % 209 - 9


def syn_bsc_value(seed: int) -> Callable[[int, int], int]:
    """``BattleClass::BSC_GetValue(bc, k, n)`` answered from a seed."""
    return lambda k, n: ((n * 0x85EBCA77 + k * 0x27D4EB2F + seed) >> 11 & 0xFFFFFFFF) % 209 - 9


def syn_icon_size(seed: int) -> Callable[[int], tuple]:
    """``MtxAnmData::GetUVDataSize(id, ..)`` (a sprite's size, for ``GetIconSize``) answered
    from a seed: 8..47 × 8..47."""
    return lambda i: (8 + (((i * 0x9E3779B1 + seed) & 0xFFFFFFFF) >> 7) % 40,
                      8 + (((i * 0x85EBCA77 + seed) & 0xFFFFFFFF) >> 9) % 40)


def syn_flag2(seed: int) -> Callable[[int, int], int]:
    """``FieldClass::IsFlagEnabled(bank, n)`` answered from a seed."""
    return lambda bank, n: (((n * 0x9E37 + bank * 7 + seed) & 0xFFFFFFFF) >> 3) & 1


def syn_show(seed: int) -> Callable[[int], int]:
    """``FieldClass::IsCharaShow(chara)`` answered from a seed (and the address)."""
    return lambda a: ((a >> 4) ^ seed) & 1


# ------------------------------------------------------------------ the user-message slots ---
def mask_slots(mem: M.Mem) -> M.Mem:
    """The world with GameClass +0x4dfc0 (16 user-message pointers) zeroed: a slot may hold a heap
    string's address, which differs between the two sides; :func:`user_strings` compares them."""
    m = mem.copy()
    m.write(M.GC_BASE + T.GC_STRS, bytes(8 * 16))
    return m


def user_strings(mem: M.Mem, read=None) -> list:
    out = []
    for k in range(16):
        a = mem.u64(M.GC_BASE + T.GC_STRS + 8 * k)
        if a == 0:
            out.append(None)
        else:
            try:
                out.append((read or mem.cstr)(a).hex())
            except MemoryError:
                out.append('bad')
    return out


# ------------------------------------------------------------------ the model env ---
#: the sine table the vectors use (``FillEllipse`` …): a synthetic ramp, written over the .so's
#: own table (ELF 0x317480) on the ARM side — no shipped values
SYN_SINE_VALUES = [i / 720.0 for i in range(721)]
SYN_SINE = SineTable(SYN_SINE_VALUES)


class Env:
    """The models' side of one vector: graphics, font, world, game."""

    def __init__(self, st: dict):
        java = SynthFont(**st['java'])
        g = G.graphics_of(st['gfx'], SYN_SINE)
        g.viewport = tuple(f32(v) for v in st['gfx']['viewport'])
        if 'origin' in st['gfx']:
            g.vp_origin = tuple(st['gfx']['origin'])
            g.ratio = tuple(st['gfx']['ratio'])
        font = None
        if st.get('font'):
            fs = st['font']
            font = F.MtxFont(java.font_height, java.draw_font, scale=fs['scale'], tex_name=TEX_NAME, gl=g)
            font.shadow = fs['shadow']
            font.create(fs['size'])
            font.set_language_type(fs['lang'])
        g.font = font
        self.g, self.font = g, font
        self.mem = M.decode(st['world'])
        self.mem.zero_range = (M.WORLD_BASE, M.WORLD_BASE + M.WORLD_SIZE)
        self.before = self.mem.copy()
        self.scratch = M.Pool(self.mem, SCRATCH, 0x10000)
        syn = st.get('syn', {})
        self.calls: List[list] = []

        def ref_var(n):
            v = syn_ref_var(syn.get('ref', 0))(n)
            self.calls.append(['GetReferenceVariable', n])
            return v

        def bsc_value(k, n):
            v = syn_bsc_value(syn.get('bsc', 0))(k, n)
            self.calls.append(['BSC_GetValue', k, n])
            return v
        self.game = T.Game(self.mem, M.GC_BASE, ref_var, bsc_value,
                           lambda s: L.get_string_width(g, s))

    def put_str(self, s: bytes) -> int:
        """A string the program hands in: in a scratch region outside the compared world (the
        ARM side puts it on its heap; only its contents are ever read)."""
        return self.scratch.cstr(s)

    def output(self, ret) -> dict:
        after = M.Mem()
        for b, d in self.mem.regions():
            if b != SCRATCH:
                after.map(b, bytes(d))
        out = {'ret': ret, 'ustr': user_strings(self.mem), 'world': M.diff(mask_slots(self.before),
                                                                          mask_slots(after)),
               'calls': self.calls}
        if self.font is not None:
            out.update({'gl': self.g.gl, 'java': _model_java_log(self.font), 'font': self.font.state()})
        return out


def _h(b):
    return None if b is None else b.hex()


# ------------------------------------------------------------------ families ---
def model_token(case) -> dict:
    env = Env(case['state'])
    g, m = env.game, env.mem
    ret: list = []
    for op in case['args']['ops']:
        k, a = op[0], op[1:]
        s = bytes.fromhex(a[0]) if a and isinstance(a[0], str) else None
        try:
            if k == 'oneline':
                ret.append(_h(T.parse_message_one_line(g, s)))
            elif k == 'line':
                ret.append(_h(T.parse_line(g, s, a[1])))
            elif k in ('parse', 'parse2'):
                ret.append([_h(x) for x in T.parse_message(g, s, a[1] if k == 'parse' else 0)])
            elif k == 'words':
                ret.append(_h(T.parse_words(g, s, a[1])))
            elif k == 'regular':
                ret.append(_h(T.parse_regular(g, s)))
            elif k == 'totype':
                ret.append(T.regular_to_type(s))
            elif k == 'tagend':
                ret.append(T.tag_end(s, a[1]))
            elif k == 'name':
                ret.append(_h(T.get_regular_name(g, a[0], a[1])))
            elif k == 'member':
                ret.append(_h(T.get_user_member_string(g, a[0])))
            elif k == 'sysmes':
                ret.append(_h(T.get_system_message(g, a[0])))
            elif k == 'atoi':
                ret.append(T.atoi(s))
            elif k == 'count':
                ret.append(T.token_count(g, s))
            elif k == 'split':
                ret.append([_h(x) for x in T.split_string(g, s)])
            elif k == 'remove':
                ret.append(_h(T.token_remove_string(g, s)))
            elif k == 'change':
                ret.append(_h(T.token_change_string(s, a[1], a[2])))
            elif k == 'setmember':
                m.w64(M.GC_BASE + T.GC_MEMBER, M.GC_BASE + T.GC_MEMBERS + a[0] * T.MEMBER_SIZE)
                ret.append(None)
            elif k == 'nomember':
                m.w64(M.GC_BASE + T.GC_MEMBER, 0)
                ret.append(None)
            elif k == 'setvalue':
                m.w32(M.GC_BASE + T.GC_INTS + 4 * a[0], a[1])
                ret.append(None)
            elif k == 'sync':
                env.font.sync(bool(a[0] & 1))
                ret.append(None)
            else:
                raise ValueError(k)
        except (RuntimeError, MemoryError):
            ret.append('hang')
            break
    if 'hang' in ret:
        return {'ret': ret}
    return env.output(ret)


def _common(env, menu, op) -> bool:
    m, gc = env.mem, M.GC_BASE
    k, a = op[0], op[1:]
    if k == 'umsg':
        m.w64(gc + T.GC_STRS + 8 * a[0], env.put_str(bytes.fromhex(a[1])) if a[1] is not None else 0)
    elif k == 'uval':
        m.w32(gc + T.GC_INTS + 4 * a[0], a[1])
    elif k == 'umem':
        m.w64(gc + T.GC_MEMBER, gc + T.GC_MEMBERS + a[0] * T.MEMBER_SIZE)
    elif k == 'uanim':
        m.w64(gc + T.GC_ANIMS + 8 * a[0], a[1])
    elif k == 'frame':
        m.w32(gc + D.GC_FRAME, a[0])
    elif k == 'colour':
        m.w32(gc + D.GC_COLOUR, a[0])
    elif k == 'w32':                                    # a word of the world (a screen's state)
        m.w32(a[0], a[1])
    elif k == 'w8':
        m.w8(a[0], a[1])
    else:
        return False
    return True


def syn_flag(v: int) -> Callable[[], int]:
    """``FieldClass::IsSaveEnabled`` / ``IsTeleportEnabled`` answered with a fixed bit."""
    return lambda: v & 1


def _program(case, handle, screens: bool = False) -> dict:
    env = Env(case['state'])
    if screens:
        syn = case['state'].get('syn', {})

        def flag(name, v):
            def f():
                env.calls.append([name])
                return syn_flag(v)()
            return f
        menu = SV.SaveScreens(env.game, env.g, flag('IsSaveEnabled', syn.get('save', 0)),
                         flag('IsTeleportEnabled', syn.get('tele', 0)),
                         {k: v[1] for k, v in case['state'].get('globals', {}).items()})
        menu.keep = env.put_str
        isz = syn_icon_size(syn.get('icon', 0))

        def icon_size(i):
            env.calls.append(['GetUVDataSize', i])
            return isz(i)
        menu.icon_size_fn = icon_size
        fl, sh = syn_flag2(syn.get('flag', 0)), syn_show(syn.get('show', 0))

        def flag(bank, n):
            env.calls.append(['IsFlagEnabled', bank, n])
            return fl(bank, n)

        def chara(ident):
            env.calls.append(['GetCharaOfEventID', ident])
            tab = syn.get('charas', 0)
            return env.mem.u64(tab + 8 * (ident & 7)) if tab else 0

        def show(a):
            env.calls.append(['IsCharaShow', a])
            return sh(a)
        menu.is_flag_enabled, menu.chara_of_event, menu.is_chara_show = flag, chara, show
        rs = syn_flag2(syn.get('slots', 0))

        def read_slot(k, a, b, c):
            env.calls.append(['ReadSaveSceneSlotImage', k, a, b, c])
            return rs(k, c)
        menu.read_slot_image = read_slot
        menu.so_strings = {int(k, 16): bytes.fromhex(v) for k, v in case['state'].get('so_strings', {}).items()}
    else:
        menu = D.Menu(env.game, env.g)
    ret: list = []
    for op in case['args']['ops']:
        try:
            if op[0] == 'sync':
                env.font.sync(bool(op[1] & 1))
                ret.append(None)
            elif _common(env, menu, op):
                ret.append(None)
            else:
                ret.append(handle(menu, op))
        except (RuntimeError, MemoryError):
            ret.append('hang')
            break
    if 'hang' in ret:
        return {'ret': ret}
    return env.output(ret)


def model_layout(case) -> dict:
    def handle(menu, op):
        k, a = op[0], op[1:]
        if k in ('draw', 'draw3'):
            menu.draw_layout_data(*a)
        elif k == 'list':
            menu.draw_layout_data_list(*a)
        elif k == 'cursor':
            menu.draw_layout_cursor(*a)
        elif k == 'param':
            return menu.get_layout_data_param(*a)
        elif k == 'lparam':
            return menu.get_layout_param(a[0])
        elif k == 'menubg':
            menu.draw_menu_bg()
        else:
            raise ValueError(k)
        return None
    return _program(case, handle)


def model_screen(case) -> dict:
    def handle(sc, op):
        k, a = op[0], op[1:]
        if k == 'status':
            sc.draw_status(*a)
        elif k == 'main':
            sc.draw_main_menu(*a)
        elif k == 'widget':
            sc.draw_widget()
        elif k == 'scroll':
            sc.draw_scroll_cursor()
        elif k == 'icons':
            sc.draw_player_icon_list()
        elif k == 'lr':
            sc.draw_lr(a[0], bool(a[1]))
        elif k == 'edge5':
            sc.draw_edge(*a[:4], bool(a[4]))
        elif k == 'edge1':
            sc.draw_edge_rec(a[0])
        elif k == 'flat5':
            sc.draw_flat_button(*a[:4], bool(a[4]))
        elif k == 'flat2':
            sc.draw_flat_button_rec(a[0], bool(a[1]))
        elif k == 'manim':
            sc.draw_menu_animation(*a)
        elif k == 'abdata':
            sc.draw_ability_data(*a)
        elif k == 'abwin':
            return sc.draw_ability_window(a[0], a[1], a[2], a[3], bool(a[4]), bool(a[5]), bool(a[6]))
        elif k == 'minfo':
            sc.draw_member_info(*a)
        elif k in ('minfosub', 'minfosub2'):
            sc.draw_member_info_sub(*a)
        else:
            raise ValueError(k)
        return None
    return _program(case, handle, screens=True)


def model_items(case) -> dict:
    def handle(sc, op):
        k, a = op[0], op[1:]
        if k == 'item':
            sc.draw_item()
        elif k == 'magic':
            sc.draw_magic()
        elif k == 'equip':
            sc.draw_equip()
        elif k == 'menuitem':
            sc.draw_menu_item(*a)
        elif k == 'itemdata':
            sc.draw_item_data(*a)
        elif k == 'detail':
            sc.draw_item_detail(*a)
        elif k == 'mhelp':
            sc.draw_magic_help(*a)
        elif k == 'usesel':
            sc.draw_use_select_char(a[0])
        else:
            raise ValueError(k)
        return None
    return _program(case, handle, screens=True)


def model_widget(case) -> dict:
    def handle(sc, op):
        k, a = op[0], op[1:]
        if k == 'wdraw':
            W.draw_widget(sc, a[0])
        elif k == 'witem':
            W.draw_item(sc, a[0])
        else:
            raise ValueError(k)
        return None
    return _program(case, handle, screens=True)


def model_jobs(case) -> dict:
    def handle(sc, op):
        {'ability': sc.draw_ability, 'job': sc.draw_job}[op[0]]()
    return _program(case, handle, screens=True)


def model_misc(case) -> dict:
    def handle(sc, op):
        k, a = op[0], op[1:]
        if k == 'ictrl':
            sc.draw_menu_item_ctrl(a[0])
        elif k == 'help':
            st = sc.mi(SX.MN_HELP_STATE) & 0xFFFFFFFF
            if st < 2:
                sc.draw_help_column()
            elif st == 2:
                sc.draw_help_page()
        else:
            {'menu': sc.draw_menu, 'config': sc.draw_config, 'name': sc.draw_name_input, 'wmap': sc.draw_world_map,
             'hcol': sc.draw_help_column, 'hpage': sc.draw_help_page}[k]()
    return _program(case, handle, screens=True)


SHOP_OPS = {'shop': 'draw_shop', 'bg': 'draw_shop_bg', 'money': 'draw_shop_top_money', 'tcursor': 'draw_shop_top_cursor',
            'chara': 'draw_shop_chara', 'buy': 'draw_shop_item_buy', 'info': 'draw_shop_item_info',
            'ebuy': 'draw_shop_item_etc_right_buy', 'count': 'draw_shop_item_count', 'confirm': 'draw_shop_item_confirm',
            'seal': 'draw_shop_item_seal', 'tmsg': 'draw_shop_top_message', 'eseal': 'draw_shop_item_etc_right_seal'}


def model_shop(case) -> dict:
    def handle(sc, op):
        getattr(sc, SHOP_OPS[op[0]])()
    return _program(case, handle, screens=True)


def model_save(case) -> dict:
    def handle(sc, op):
        k, a = op[0], op[1:]
        if k == 'scene':
            sc.save_scene_draw()
        elif k == 'list':
            sc.draw_save_slot_list()
        elif k == 'slot':
            return int(sc.draw_save_slot(a[0], bool(a[1])))
        elif k == 'info':
            sc.draw_save_slot_info(a[0])
        elif k == 'icon':
            sc.draw_save_icon(*a)
        elif k == 'dialog':
            sc.dialog_draw()
        elif k == 'input':
            sc.input_dialog_draw()
        elif k == 'title':
            sc.title_scene_draw()
        elif k == 'spr6':
            sc.draw_cursor_spr(a[0], a[1], a[2], a[3], a[4], bool(a[5]))
        elif k == 'spr5':
            sc.draw_cursor_spr(*a)
        elif k == 'spr4':
            sc.draw_cursor_spr(a[0], a[1], a[2], 0, 0xff, bool(a[3]))
        elif k == 'spr3':
            sc.draw_cursor_spr(a[0], a[1], a[2], 0, 0xff)
        else:
            raise ValueError(k)
        return None
    return _program(case, handle, screens=True)


MODELS: Dict[str, Callable] = {'save': model_save, 'token': model_token, 'layout': model_layout, 'screen': model_screen,
                               'items': model_items, 'widget': model_widget, 'jobs': model_jobs, 'misc': model_misc,
                               'shop': model_shop}


def model_vector(case) -> dict:
    return MODELS[case['case']](case)


def replay(vec):
    """(model output == ``vec['expect']``, the model output)."""
    got = json.loads(json.dumps(model_vector(vec)))
    for k, v in vec['expect'].items():
        if _is_digest(v) and k in got and not _is_digest(got[k]):
            got[k] = digest(got[k])
    return got == vec['expect'], got


__all__ = ['SCHEMA', 'FAMILIES', 'Env', 'model_vector', 'replay', 'compact', 'syn_ref_var', 'syn_bsc_value']

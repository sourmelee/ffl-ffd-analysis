"""Replay of the text vectors (``tests/fixtures/text_vectors.json``, schema
``fforacle.text/1``, made by ``tools/text_oracle.py export-vectors``): one vector's state and
program → what the models (:mod:`ffd.text.font`, :mod:`ffd.text.layout`,
:mod:`ffd.text.field_text`) do with it.

A vector is ``{'case': family, 'state': {...}, 'args': {'ops': [...]}, 'expect': {...}}``.
**Java is synthetic** (:class:`SynthFont`, seeded per vector): the font heights and the glyph
bitmaps the game asks ``getFontHeight`` / ``drawFont`` for are made up, so no system font and
no game data is involved.  Families: ``utf8``, ``font``, ``gfx``, ``game``, ``field``.
"""

from __future__ import annotations

import hashlib
import json

from ffd.effects.keyframe import f32
from ffd.images import graphics3d as G
from ffd.text import font as F

SCHEMA = 'fforacle.text/1'
FAMILIES = ('utf8', 'font', 'gfx', 'game', 'field')
TEX_NAME = 0x4321                # the atlas texture name the harness's glGenTextures hands out


class SynthFont:
    """Java's side, made up: ``getFontHeight(px)`` = trunc(px · k + c) (≥ 1 unless *zero*),
    ``drawFont(text, cell, view, 0)`` = [advance, height, height² ARGB pixels] — the advance
    from a hash of the text and the cell (now and then wider than the cell), the height the
    cell (or one less / one more than... no: at most the cell), the alpha from a hash."""

    def __init__(self, seed: int, k: float = 1.2, c: float = 1.0, short: float = 0.0):
        self.seed, self.k, self.c, self.short = seed, k, c, short

    def _h(self, *xs) -> int:
        d = hashlib.sha256(repr((self.seed,) + xs).encode()).digest()
        return int.from_bytes(d[:8], 'little')

    def font_height(self, px: float) -> int:
        return max(1, int(px * self.k + self.c))

    def draw_font(self, text: bytes, cell: int, view: float, flag: int):
        hv = self._h(text, cell)
        w = (hv % (cell + 3)) if cell > 0 else 0
        if text == b' ':
            w = hv % max(1, cell // 3 + 1)
        h = cell if (hv >> 20) % 100 >= int(self.short * 100) else max(0, cell - 1 - (hv >> 30) % 3)
        px = []
        for r in range(h):
            for c in range(h):
                a = (self._h(text, cell, r, c) >> 3) & 0xff if (r + c + hv) % 5 else 0
                px.append(a << 24 | 0xffffff)
        return [w, h] + px


def _model_java_log(font):
    out = []
    for c in font.java:
        out.append(['GetStaticMethodID', c[0], {'getFontHeight': '(F)I', 'drawFont': '(Ljava/lang/String;IFI)[I'}[c[0]]])
        out.append(c)
    return out


def model_utf8(case):
    out = []
    for op in case['args']['ops']:
        k, t, i = op[0], op[1], op[2]
        s = bytes.fromhex(t) + b'\0' if t is not None else None
        j = i if t is not None else None
        if k == 'size':
            out.append(F.utf8_size(s, j))
        elif k == 'char':
            out.append(F.utf8_char(s, j))
        elif k == 'len':
            out.append(F.length_mls(s, j) if s is not None else 0)
        elif k == 'ptr':
            out.append(F.pointer_of_index(s, j, op[3]))
        elif k == 'charat':
            out.append(F.char_at(s, j, op[3]))
        else:
            out.append(F.calc_word_end(s, j, op[3]))
    return {'ret': out, 'null': 0}


def model_font(case):
    st, ops = case['state'], case['args']['ops']
    java = SynthFont(**st['java'])
    gl = G.Graphics3D(None)
    font = F.MtxFont(java.font_height, java.draw_font, scale=st['scale'], tex_name=TEX_NAME, gl=gl)
    font.shadow = st['shadow']
    ret = []
    for op in ops:
        k = op[0]
        if k == 'create':
            font.create(op[1])
            ret.append(None)
        elif k == 'setsize':
            font.set_size(op[1])
            ret.append(None)
        elif k == 'glyph':
            g = font.get_uni_char_glyph(op[1])
            ret.append(-1 if g is None else g.cell)
        elif k == 'mkglyph':
            ret.append(font.create_uni_char_glyph(op[1], op[2]).cell)
        elif k == 'cwidth':
            ret.append(font.get_uni_char_width(op[1]))
        elif k == 'sync':
            font.sync(bool(op[1] & 1))
            ret.append(None)
        elif k == 'lang':
            font.set_language_type(op[1])
            ret.append(None)
        elif k == 'shadow':
            font.shadow = op[1]
            ret.append(None)
        elif k == 'check':
            ret.append(font.check_string_glyph_enable(bytes.fromhex(op[1]) + b'\0', op[2], bool(op[3])))
        elif k == 'width':
            ret.append(font.get_string_width(bytes.fromhex(op[1])))
        elif k in ('draw', 'draw4'):
            dr = bool(op[5] & 1) if k == 'draw' else True
            ret.append(font.draw_string(bytes.fromhex(op[1]), op[2], op[3], op[4], dr))
        elif k in ('drawr', 'sizer', 'drawr5'):
            t = bytes.fromhex(op[1])
            try:
                if k == 'drawr':
                    w, h, n, out = font.draw_string_r(t, op[2], op[3], op[4], bool(op[5] & 1), op[6],
                                                      bool(op[7]))
                    want_out = op[8]
                elif k == 'drawr5':
                    font.draw_string_r(t, op[2], op[3], op[4], True, op[5], False)
                    ret.append(None)
                    continue
                else:
                    w, h, n, out = font.get_string_size_r(t, op[2], bool(op[3]))
                    want_out = op[4]
            except RuntimeError:
                ret.append('hang')
                break
            ret.append([w, h, n, [x.hex() for x in out] if want_out else None])
    if 'hang' in ret:
        return {'ret': ret}
    return {'ret': ret, 'gl': gl.gl, 'java': _model_java_log(font), 'font': font.state(), 'null': 0}


def model_text(case):
    from ffd.text import layout as L
    st = case['state']
    java = SynthFont(**st['java'])
    g = G.graphics_of(st['gfx'], None)
    g.viewport = tuple(f32(v) for v in st['gfx']['viewport'])
    font = None
    if st['font']:
        fs = st['font']
        font = F.MtxFont(java.font_height, java.draw_font, scale=fs['scale'], tex_name=TEX_NAME, gl=g)
        font.shadow = fs['shadow']
        font.create(fs['size'])
        font.set_language_type(fs['lang'])
    g.font = font
    c = st['gc']
    gt = L.GameText(g, c['colour'], c['lang'], c['blink'], bytes.fromhex(c['colon']),
                    sysmes={int(k): bytes.fromhex(v) for k, v in c.get('sysmes', {}).items()})
    ret = []
    for op in case['args']['ops']:
        k, a = op[0], op[1:]
        t = bytes.fromhex(a[0]) if a and isinstance(a[0], str) else None
        try:
            if k == 'sync':
                font.sync(bool(a[0] & 1)); ret.append(None)
            elif k == 'setsize':
                font.set_size(a[0]); ret.append(None)
            elif k == 'lang':
                font.set_language_type(a[0]); ret.append(None)
            elif k == 'shadow':
                font.shadow = a[0]; ret.append(None)
            elif k == 'colour':
                g.colour = a[0] & 0xFFFFFFFF; ret.append(None)
            elif k == 'blink':
                gt.blink = a[0] & 0xff; ret.append(None)
            elif k == 'gdraw':
                ret.append(L.draw_string(g, t, *a[1:]))
            elif k == 'gdrawr':
                L.draw_string_r(g, t, *a[1:]); ret.append(None)
            elif k == 'gwidth':
                ret.append(L.get_string_width(g, t))
            elif k == 'gwidthr':
                ret.append(L.get_string_width_r(g, t, a[1]))
            elif k == 'gheightr':
                ret.append(L.get_string_height_r(g, t, a[1]))
            elif k == 'gfsize':
                ret.append(L.get_font_size(g))
            elif k == 'gvsize':
                ret.append(L.get_font_view_size(g))
            elif k == 'gnum':
                L.draw_number_string(g, *a); ret.append(None)
            elif k in ('setcolor', 'setcolor1', 'setcolor2'):
                gt.set_color(a[0]); ret.append(None)
            elif k == 'getcolor':
                ret.append(gt.get_color(*a))
            elif k == 'syscolor':
                ret.append(gt.get_system_color(a[0]))
            elif k == 'small':
                gt.lang = a[0]
                ret.append(gt.is_small_font_use_language())
            elif k in ('cdraw', 'cdraw4'):
                ret.append(gt.draw_string(t, *a[1:]))
            elif k == 'low':
                ret.append(gt.draw_string_low(t, *a[1:]))
            elif k in ('sw', 'gsw'):
                ret.append(gt.string_width(t))
            elif k in ('multi', 'multi5'):
                gt.draw_string_multi_line(g, t, *a[1:]); ret.append(None)
            elif k == 'value':
                ret.append(gt.draw_value_string(*a))
            elif k == 'frame':
                gt.draw_frame_string(t, *a[1:]); ret.append(None)
            elif k == 'time':
                gt.draw_play_time(*a); ret.append(None)
            elif k == 'lines':
                ret.append(L.calc_str_line_count(font, t, a[1]))
            elif k == 'numstr':
                ret.append(gt.number_string(*a).hex())
            elif k == 'parse':
                ret.append([x.hex() for x in L.create_str_parse_message(font, t, a[1])])
            else:
                raise ValueError(k)
        except RuntimeError:
            ret.append('hang')
            break
    if 'hang' in ret:
        return {'ret': ret}
    return {'ret': ret, 'gl': g.gl, 'java': _model_java_log(font) if font else [],
            'gfx': g.snapshot(), 'colour': [g.colour & 0xFFFFFFFF, gt.colour & 0xFFFFFFFF],
            'font': font.state() if font else None, 'null': 0}


def _syn_sin(v):
    v = F._s32(v)
    return ((v * 37) % 513) - 256


def model_field(case):
    from ffd.field.field_view import FieldWords
    from ffd.text import field_text as FT
    from ffd.text import layout as L
    st = case['state']
    java = SynthFont(**st['java'])
    gs = st['gfx']
    g = G.graphics_of(gs, None)
    g.viewport = tuple(f32(v) for v in gs['viewport'])
    g.vp_origin = tuple(gs['origin'])
    g.ratio = tuple(gs['ratio'])
    fs = st['font']
    font = F.MtxFont(java.font_height, java.draw_font, scale=fs['scale'], tex_name=TEX_NAME, gl=g)
    font.shadow = fs['shadow']
    font.create(fs['size'])
    font.set_language_type(fs['lang'])
    g.font = font
    c = st['gc']
    gt = L.GameText(g, c['colour'], c['lang'], c['blink'], bytes.fromhex(c['colon']),
                    sysmes={int(k): bytes.fromhex(v) for k, v in c['sysmes'].items()},
                    const=bytes.fromhex(c['const']), money=c['money'],
                    map_names=[bytes.fromhex(m) for m in c['maps']], scene=c['scene'], sin=_syn_sin)
    fw = FieldWords()
    f = st['fc']
    for off, (kind, v) in f['words'].items():
        if kind == 'b':
            fw.fc[int(off, 16)] = v & 0xff
        else:
            fw.set_i(int(off, 16), v)
    ft = FT.FieldText(fw, gt, [bytes.fromhex(x) for x in f['lines']], bytes.fromhex(f['name']),
                      [[bytes.fromhex(x) for x in sl] for sl in f['sentences']])
    ret = []
    for op in case['args']['ops']:
        k, a = op[0], op[1:]
        try:
            if k == 'sync':
                font.sync(bool(a[0] & 1)); ret.append(None)
            elif k == 'set':
                if a[1] == 'b':
                    fw.fc[int(a[0], 16)] = a[2] & 0xff
                else:
                    fw.set_i(int(a[0], 16), a[2])
                ret.append(None)
            elif k == 'starty':
                ret.append(ft.message_window_start_y())
            elif k == 'setmsg':
                msg, name = (bytes.fromhex(x) for x in f['messages'][f'{a[0]},{a[1]}'])
                ft.set_message(font, msg, name, *a[2:])
                ret.append([[fw.i32(off) for off in range(0x340, 0x370, 4)], [x.hex() for x in ft.lines],
                            ft.name.hex()])
            else:
                fn = {'message': ft.draw_message, 'mtext': ft.draw_message_text, 'mname': ft.draw_message_name,
                      'micon': ft.draw_message_icon, 'mwindow': ft.draw_message_window,
                      'select': ft.draw_message_select, 'mapname': ft.draw_map_name,
                      'money': ft.draw_money_window, 'timer': ft.draw_timer, 'sentence': ft.draw_sentence}[k]
                fn(g, *a)
                ret.append(None)
        except RuntimeError:
            ret.append('hang')
            break
    if 'hang' in ret:
        return {'ret': ret}
    snap = dict(g.snapshot(), scissor=g.scissor_on, sidx=g.scissor_idx)
    return {'ret': ret, 'gl': g.gl, 'java': _model_java_log(font), 'gfx': snap,
            'colour': [g.colour & 0xFFFFFFFF, gt.colour & 0xFFFFFFFF], 'font': font.state(), 'null': 0}


def model_script(case):
    """Family ``script`` (0.37.0): ``ScriptSentence`` / ``MoveSentence`` / ``IsSentenceActive`` /
    the releases and inits on the field family's world, and ``DrawSentence`` of the result
    (``ffd.field.sentence`` + ``ffd.text.field_text``): the returns, the sentence words, the
    string tables (their lines' text), the injected calls (with the tables' ``_FREE`` s, as
    [table] / [table, line]), the GL / Java / font output."""
    from ffd.field.field_view import FieldWords
    from ffd.field import sentence as SN
    from ffd.field import vm_vars as VM
    from ffd.text import field_text as FT
    from ffd.text import layout as L
    st = case['state']
    java = SynthFont(**st['java'])
    gs = st['gfx']
    g = G.graphics_of(gs, None)
    g.viewport = tuple(f32(v) for v in gs['viewport'])
    g.vp_origin = tuple(gs['origin'])
    g.ratio = tuple(gs['ratio'])
    fs = st['font']
    font = F.MtxFont(java.font_height, java.draw_font, scale=fs['scale'], tex_name=TEX_NAME, gl=g)
    font.shadow = fs['shadow']
    font.create(fs['size'])
    font.set_language_type(fs['lang'])
    g.font = font
    c = st['gc']
    gt = L.GameText(g, c['colour'], c['lang'], c['blink'], bytes.fromhex(c['colon']),
                    sysmes={int(k): bytes.fromhex(v) for k, v in c['sysmes'].items()},
                    const=bytes.fromhex(c['const']), money=c['money'],
                    map_names=[bytes.fromhex(m) for m in c['maps']], scene=c['scene'], sin=_syn_sin)
    f = st['fc']
    m = VM.FieldMem()
    fw = FieldWords(m.fc)
    for off, (kind, v) in f['words'].items():
        if kind == 'b':
            m.fc[int(off, 16)] = v & 0xff
        else:
            fw.set_i(int(off, 16), v)
    strings = {k: [bytes.fromhex(x) for x in sl] for k, sl in enumerate(f['sentences'])}
    ft = FT.FieldText(fw, gt, [bytes.fromhex(x) for x in f['lines']], bytes.fromhex(f['name']))
    msgs = {int(k): bytes.fromhex(v) for k, v in f.get('smsgs', {}).items()}

    class _Calls(list):                               # the frees go in line with the other calls
        def append(self, x):
            super().append(list(x))
    calls, ret = _Calls(), []
    hooks = calls

    def add_trigger(t, p):
        calls.append(['AddTrigger', t, p])
    for op in case['args']['ops']:
        k, a = op[0], op[1:]
        try:
            if k == 'sync':
                font.sync(bool(a[0] & 1)); ret.append(None)
            elif k == 'script':
                ret.append(SN.script_sentence(m, bytes.fromhex(a[0]), font, ft._small_font(),
                                              lambda i: msgs.get(i, b''), strings, calls))
            elif k == 'smove':
                SN.move_sentence(m, strings, bool(a[0] or a[1]), add_trigger, hooks); ret.append(None)
            elif k == 'sactive':
                ret.append(int(SN.is_sentence_active(m)))
            elif k == 'srelease':
                SN.release_sentence(m, strings, a[0], hooks); ret.append(None)
            elif k == 'sreleaseall':
                SN.release_sentences(m, strings, hooks); ret.append(None)
            elif k == 'sinit':
                SN.init_sentence(m, strings); ret.append(None)
            elif k == 'sinfo':
                SN.init_sentence_info(m); ret.append(None)
            elif k == 'sentence':
                ft.sentences = [None if strings.get(i) is None else list(strings[i]) for i in range(FT.N_SENTENCES)]
                ft.draw_sentence(g); ret.append(None)
            else:
                raise ValueError(k)
        except RuntimeError:
            ret.append('hang')
            break
    if 'hang' in ret:
        return {'ret': ret}
    return {'ret': ret, 'sent': [m.fc[SN.ACTIVE]] + [fw.i32(o) for o in range(SN.SLOTS, SN.STRINGS, 4)],
            'tables': [None if strings.get(i) is None else [None if x is None else x.hex() for x in strings[i]]
                       for i in range(SN.N_SLOTS)],
            'calls': list(calls), 'gl': g.gl, 'java': _model_java_log(font), 'font': font.state(), 'null': 0}


MODELS = {'utf8': model_utf8, 'font': model_font, 'gfx': model_text, 'game': model_text,
          'field': model_field, 'script': model_script}


def model_vector(case) -> dict:
    """The models' output for one vector (the shape of ``case['expect']``, plus ``null``)."""
    return MODELS[case['case']](case)


#: output values longer than this (JSON characters) are stored as their digest
DIGEST_OVER = 16000


def digest(v) -> dict:
    raw = json.dumps(v, separators=(',', ':')).encode()
    return {'sha256': hashlib.sha256(raw).hexdigest(), 'n': len(v)}


def _is_digest(v) -> bool:
    return isinstance(v, dict) and set(v) == {'sha256', 'n'}


def compact(out: dict) -> dict:
    """An output as the fixture stores it: a value over :data:`DIGEST_OVER` JSON characters (a
    long GL list, the font state) becomes ``{'sha256', 'n'}`` of its canonical JSON."""
    return {k: digest(v) if isinstance(v, (list, dict)) and
            len(json.dumps(v, separators=(',', ':'))) > DIGEST_OVER else v for k, v in out.items()}


def replay(vec):
    """(model output == ``vec['expect']``, the model output)."""
    got = {k: v for k, v in model_vector(vec).items() if k != 'null'}
    got = json.loads(json.dumps(got))
    for k, v in vec['expect'].items():
        if _is_digest(v) and k in got and not _is_digest(got[k]):
            got[k] = digest(got[k])
    return got == vec['expect'], got


__all__ = ['SCHEMA', 'FAMILIES', 'SynthFont', 'model_vector', 'replay', 'compact', 'digest']

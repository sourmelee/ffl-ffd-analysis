"""``MtxFont`` — the Android engine's text renderer, as ``libjniproxy.so`` runs it.

Reference model, ARM-verified by ``tools/text_oracle.py`` (``docs/formats/text_layout.md``).
The engine has no font of its own: each glyph is drawn by Java (JNI ``drawFont``) into a
square bitmap and copied into one alpha texture, the **atlas**, which holds 200 glyphs; text is
drawn as two textured triangles per glyph from that atlas.  Widths are design units: the sum
of ceil(w / scale) (``fcvtps``).

**Strings** are UTF-8 (``GetUTF8Size`` / ``GetUTF8Char``); a character is handled as its UTF-8
bytes **packed little-endian into an int** ("あ" E3 81 82 → 0x8281E3), not as a code point —
which is also the string handed to Java (``NewStringUTF`` of the int's bytes).  The checks for
U+3000 (0x3000) can therefore never match.

**The glyph cache** (``+0xb0``: 200 nodes of 0x28 bytes — char, size, width, height, atlas cell,
uploaded flag, prev / next) is an LRU list (``+0xb8`` most recent, ``+0xc0`` least) with a free
list (``+0xc8``; the nodes are chained 199 → 0, so the first glyph takes cell 199).  A glyph is
keyed by (char, current size).  ``GetUniCharGlyph`` moves a hit to the front; a miss is
**queued** (``+0x150`` chars, ``+0x470`` sizes, ``+0x790`` count, at most 200, no duplicates)
and returns NULL.  ``CreateUniCharGlyph`` (from ``Sync`` or ``CheckStringGlyphEnable``) calls
Java, takes a free node or evicts the oldest, copies the bitmap's alpha into the glyph's atlas
cell and puts it at the front — and leaves the font at the queued size (``SetSize``).  The atlas
reaches GL only in ``Sync(true)`` (``glTexImage2D`` of the whole atlas), which marks every
cached glyph uploaded; **``DrawString`` draws nothing while any glyph of the string is not yet
uploaded** (it still returns the width), so new text appears one ``Sync`` later.

Sizes: ``Create(size)`` asks Java ``getFontHeight(size · scale)``; ``ratio`` (+0x20) = that
pixel size over the height; the cell (+4) = ceil(max(px, ratio · px)); ``SetSize`` sets the view
size (+0xc) = ratio · size · scale and looks the height (+8) up in an 8-entry cache (+0xf0) or
asks Java.  ``scale`` (+0xe8) is the App's screen ratio: glyphs are drawn in physical pixels,
widths are returned in design units (the sum of ceil(w / scale)).

Not modelled (undefined in the original): lead bytes 0xF8..0xFB (``GetUTF8Char`` copies 5 bytes
into a 4-byte local), a Java bitmap larger than the cell (it overruns the scratch buffer).
"""

from __future__ import annotations

import struct
from typing import Callable, List, Optional, Sequence, Tuple

from ffd.effects.keyframe import f32, trunc_i32
from ffd.images.graphics3d import _arr, _div, max_f, min_f

GL_TEXTURE_2D, GL_ALPHA, GL_UNSIGNED_BYTE, GL_FLOAT, GL_TRIANGLES = 0xde1, 0x1906, 0x1401, 0x1406, 4
GL_NEAREST, GL_CLAMP_TO_EDGE = 0x2600, 0x812f
GL_TEX_MIN, GL_TEX_MAG, GL_WRAP_S, GL_WRAP_T = 0x2801, 0x2800, 0x2802, 0x2803
GL_VERTEX_ARRAY, GL_COLOR_ARRAY, GL_TEXTURE_COORD_ARRAY = 0x8074, 0x8076, 0x8078
N_GLYPHS, QUEUE_MAX, H_SLOTS = 200, 200, 8
SKIP_QUAD = 0x100000480          # chars 7, 10 and 32: advance, no quad
LANG_NONE = 8                    # language type 8: no leading-space skip


def _s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def _sdiv(a: int, b: int) -> int:
    if b == 0:
        return 0
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


def ceil_i32(x: float) -> int:
    """``fcvtps``: to a signed 32-bit int rounding toward +inf (saturating, NaN → 0)."""
    import math
    if x != x:
        return 0
    if x >= 2 ** 31:
        return 2 ** 31 - 1
    if x <= -2 ** 31:
        return -2 ** 31
    return int(math.ceil(x))


def _ceil_f(x: float) -> float:
    """``frintp``: round toward +inf, staying a float."""
    import math
    if x != x or math.isinf(x):
        return x
    return f32(float(math.ceil(x)))


def upper2pow(n: int) -> int:
    """``calcUpper2Pow``: the smallest power of two ≥ n, at least 2 (it starts at 2); past
    2^30 the 32-bit doubling wraps to 0 and never ends."""
    if n > 1 << 30:
        raise RuntimeError('calcUpper2Pow: no 32-bit power of two above 2^30 (endless loop)')
    p = 2
    while p < n:
        p <<= 1
    return p


# ===================================================================== UTF-8 ===
def utf8_size(s: bytes, i: int) -> int:
    """``GetUTF8Size`` (−1 for NULL; 0 for 0xFE / 0xFF)."""
    if i is None:
        return -1
    b = s[i] if i < len(s) else 0
    if b < 0x80:
        return 1
    if (b + 0x3e) & 0xff < 0x1e:
        return 2
    if b & 0xf0 == 0xe0:
        return 3
    if b < 0xf8:
        return 4
    if b < 0xfc:
        return 5
    return 6 if b < 0xfe else 0


def utf8_char(s: bytes, i: int) -> int:
    """``GetUTF8Char``: the char's bytes packed little-endian (−1 for NULL and lead bytes
    ≥ 0xFC)."""
    if i is None:
        return -1
    b = s[i] if i < len(s) else 0
    if b < 0x80:
        n = 1
    elif (b + 0x3e) & 0xff < 0x1e:
        n = 2
    elif b & 0xf0 == 0xe0:
        n = 3
    elif b < 0xf8:
        n = 4
    elif b < 0xfc:
        raise ValueError('lead byte 0xF8..0xFB: GetUTF8Char copies 5 bytes into an int (undefined)')
    else:
        return -1
    raw = (s[i:i + n] + bytes(4))[:4]
    return _s32(struct.unpack('<I', raw)[0])


def _step(b: int) -> Optional[int]:
    if b < 0x80:
        return 1
    if (b + 0x3e) & 0xff < 0x1e:
        return 2
    if b & 0xf0 == 0xe0:
        return 3
    if b < 0xf8:
        return 4
    if b < 0xfc:
        return 5
    return 6 if b < 0xfe else None


def pointer_of_index(s: bytes, i: int, n: int) -> Optional[int]:
    """``PointerOfIndex_MLS(p, n)``: n chars on (None for 0xFE / 0xFF)."""
    if i is None:
        return None
    while True:
        b = s[i] if i < len(s) else 0
        st = _step(b)
        if st is None:
            return None
        if n == 0:
            return i
        i += st
        n -= 1


def length_mls(s: Optional[bytes], i: int = 0) -> int:
    """``Length_MLS(p)``: the chars up to the terminator (stepping by lead bytes, so a lead
    byte that claims more bytes than are left reads past it); a 0xFE / 0xFF lead ends it."""
    if s is None or _byte(s, i) == 0:
        return 0
    n = 0
    while True:
        st = _step(_byte(s, i))
        if st is None:
            return n
        i += st
        n += 1
        if _byte(s, i) == 0:
            return n


def char_at(s: bytes, i: int, n: int) -> int:
    """``CharAt_MLS(p, n)``: the packed char n chars on."""
    j = pointer_of_index(s, i, n)
    return -1 if j is None else utf8_char(s, j)


def _byte(s: bytes, i) -> int:
    if i is None:
        raise ValueError('NULL dereference')
    return s[i] if i < len(s) else 0


def calc_word_end(s: bytes, i: int, lang: int) -> Optional[int]:
    """``CalcWordEnd(p, lang)``: the end of the word at *i* — one char for language types 0,
    6, 7, 8 (one char per word), else (1..5 and anything above 8 unsigned) up to the next space
    / newline / end, a hyphen ending the word after it; type 2 (French) keeps «, », ! ? : ;
    after a space with the word."""
    if i is None or _byte(s, i) == 0:
        return None
    if (lang & 0xFFFFFFFF) > 8 or 1 <= lang <= 5:              # unsigned: negative types too
        if lang == 2 and char_at(s, i, 1) == 0x20 and utf8_char(s, i) == 0xabc2:
            i = pointer_of_index(s, i, 2)
        c = utf8_char(s, i)
        if c != 10 and c != 0x20:
            i = pointer_of_index(s, i, 1)
            while True:
                while True:
                    c = utf8_char(s, i)
                    if c in (-1, 0, 0x20, 10):
                        break
                    i = pointer_of_index(s, i, 1)
                    if utf8_char(s, i) == 0x2d:
                        return pointer_of_index(s, i, 1)
                if lang != 2 or utf8_char(s, i) != 0x20:
                    return i
                nxt = char_at(s, i, 1)
                if nxt == 0:
                    return i
                u = nxt & 0xFFFFFFFF
                if not ((u <= 0x3f and (1 << u) & 0x8c00002200000000) or u == 0xbbc2):
                    return i
                i = pointer_of_index(s, i, 2)
    return pointer_of_index(s, i, 1)


# ===================================================================== glyphs ===
class Glyph:
    """A cache node: [0] char, [1] size, [2] w, [3] h, [4] atlas cell, +0x14 uploaded."""
    __slots__ = ('ch', 'size', 'w', 'h', 'cell', 'up', 'prev', 'next')

    def __init__(self, cell: int):
        self.ch = self.size = self.w = self.h = 0
        self.cell = cell
        self.up = 0
        self.prev: Optional[Glyph] = None
        self.next: Optional[Glyph] = None


FontHeight = Callable[[float], int]
DrawFont = Callable[[bytes, int, float, int], Sequence[int]]


class GLSink:
    """Where the font's GL calls go: a ``Graphics3D`` (its ``gl`` list, client shadow and
    ``_draw``), or any object with the same three."""


class MtxFont:
    def __init__(self, font_height: FontHeight, draw_font: DrawFont, scale: float = 1.0,
                 tex_name: int = 0, gl=None):
        self.font_height, self.draw_font = font_height, draw_font
        self.gl = gl            # the GL sink (a Graphics3D): every routine binds the atlas
        self.size0 = 0.0        # +0x00
        self.cell = 0.0         # +0x04
        self.height = 0         # +0x08
        self.view = 0.0         # +0x0c
        self.size = 0.0         # +0x10
        self.cols = 0           # +0x14
        self.tex_w = 0          # +0x18
        self.tex_h = 0          # +0x1c (Init: 1.0f's bits; Create sets it)
        self.ratio = 1.0        # +0x20
        self.n_glyphs = N_GLYPHS  # +0x24
        self.tex_name = tex_name  # +0x2c
        self.lang = 0           # +0xa0
        self.atlas: Optional[bytearray] = None   # +0xa8
        self.nodes: List[Glyph] = []             # +0xb0
        self.head: Optional[Glyph] = None        # +0xb8
        self.tail: Optional[Glyph] = None        # +0xc0
        self.free: Optional[Glyph] = None        # +0xc8
        self.view_i = 0         # +0xd8
        self.scale = f32(scale)  # +0xe8
        self.shadow = 0         # +0xec
        self.hcache: List[List] = [[0, 0.0, 0.0] for _ in range(H_SLOTS)]   # +0xf0 (valid, size, h)
        self.queue: List[Tuple[int, int]] = []   # +0x150 / +0x470 / +0x790
        self.dirty = 0          # +0x794
        self.java: List[list] = []                # the JNI calls, in order

    # ----------------------------------------------------------------- sizes ---
    def _font_height(self, size: float) -> int:
        self.java.append(['getFontHeight', struct.pack('<f', f32(size)).hex()])
        return _s32(self.font_height(f32(size)))

    def create(self, size: int) -> bool:
        """``MtxFont::Create(size)`` (the texture name is the harness's)."""
        gl = self.gl
        px = f32(self.scale * float(size))
        pxi = f32(float(trunc_i32(px)))
        h = self._font_height(pxi)
        self.size0 = f32(float(size))
        self.ratio = f32(pxi / float(h)) if h else (float('inf') if pxi > 0 else float('nan'))
        self.cell = _ceil_f(max_f(pxi, f32(self.ratio * pxi)))                 # frintp
        self.set_size(size)
        self.n_glyphs = N_GLYPHS
        tw = upper2pow(trunc_i32(f32(self.cell * 15.0)))
        cols = trunc_i32(_div(f32(float(tw)), self.cell))
        rows = _sdiv(self.n_glyphs, cols)
        if self.n_glyphs != rows * cols and self.n_glyphs - rows * cols > 0:
            rows += 1
        self.cols, self.tex_w = cols, tw
        self.tex_h = upper2pow(trunc_i32(f32(self.cell * float(rows))))
        self.nodes = [Glyph(k) for k in range(self.n_glyphs)]
        self.head = self.tail = None
        prev = None
        for g in self.nodes:
            g.next = prev
            prev = g
        self.free = prev
        self.atlas = bytearray(self.tex_w * self.tex_h)
        if gl is not None:
            gl._call('glGenTextures', 1)                 # MtxTexture::CreateTexture → Gen
            gl._call('glBindTexture', GL_TEXTURE_2D, self.tex_name)
            for p, v in ((GL_TEX_MIN, GL_NEAREST), (GL_TEX_MAG, GL_NEAREST),
                         (GL_WRAP_S, GL_CLAMP_TO_EDGE), (GL_WRAP_T, GL_CLAMP_TO_EDGE)):
                gl._call('glTexParameteri', GL_TEXTURE_2D, p, v)
            gl._call('glTexImage2D', GL_TEXTURE_2D, 0, GL_ALPHA, self.tex_w, self.tex_h, 0, GL_ALPHA,
                     GL_UNSIGNED_BYTE, _atlas_id(self.atlas))
        return True

    def set_size(self, size: int) -> None:
        """``SetSize(size, _)``: the view size and the font height (8-entry cache)."""
        self.size = f32(float(size))
        v = f32(f32(self.ratio * float(size)) * self.scale)
        self.view = v
        self.view_i = trunc_i32(v)
        fv = f32(float(self.view_i))
        for slot in self.hcache:
            if slot[0] and slot[1] == fv:
                self.height = trunc_i32(slot[2])
                return
        h = self._font_height(self.view)
        self.height = h
        for slot in self.hcache:
            if not slot[0]:
                slot[0], slot[1], slot[2] = 1, f32(float(self.view_i)), f32(float(h))
                return

    def set_language_type(self, lang: int) -> None:
        self.lang = _s32(lang)

    # ---------------------------------------------------------------- glyphs ---
    def get_uni_char_glyph(self, ch: int) -> Optional[Glyph]:
        """``GetUniCharGlyph``: a hit moves to the front; a miss is queued (NULL)."""
        size = self.size
        head = self.head
        g = head
        while g is not None:
            if g.ch == ch and size == f32(float(g.size)):
                if g is head:
                    head = g.next
                    self.head = head
                prev, tail = g.prev, self.tail
                if g is tail:
                    self.tail = prev
                    tail = prev
                nxt = g.next
                if nxt is not None:
                    nxt.prev = prev
                    g.next = None
                if prev is not None:
                    prev.next = nxt
                    g.prev = None
                if tail is None:
                    self.tail = g
                if head is not None:
                    head.prev = g
                self.head = g
                g.prev = None
                g.next = head
                return g
            g = g.next
        if len(self.queue) > QUEUE_MAX - 1:
            return None
        for qc, qs in self.queue:
            if qc == ch and size == f32(float(qs)):
                return None
        self.queue.append((ch, trunc_i32(size)))
        return None

    def get_uni_char_width(self, ch: int) -> int:
        g = self.get_uni_char_glyph(ch)
        return 0 if g is None else g.w

    def create_uni_char_glyph(self, ch: int, size: int) -> Glyph:
        """``CreateUniCharGlyph(ch, size)``."""
        g = self.get_uni_char_glyph(ch)
        if g is not None:
            return g
        self.set_size(size)
        cell = trunc_i32(self.cell)
        alpha = bytearray(max(0, cell) * max(0, cell))    # the scratch's alpha bytes (RGB is white)
        g = self.free
        if g is None:
            g = self.tail
            self.tail = g.prev
            g.prev.next = None
        else:
            self.free = g.next
        g.w = g.h = 0
        g.prev = g.next = None
        g.up = 0
        g.ch, g.size = ch, trunc_i32(self.size)
        g.w = trunc_i32(min_f(f32(float(self.view_i)), self.cell))
        g.h = trunc_i32(min_f(f32(float(self.view_i)), self.cell))
        text = struct.pack('<i', ch).split(b'\0', 1)[0]
        self.java.append(['drawFont', text.hex(), cell, struct.pack('<f', self.view).hex(), 0])
        arr = [_s32(v) for v in self.draw_font(text, cell, self.view, 0)]
        g.w = min(trunc_i32(f32(float(arr[0]))), cell)
        g.h = min(trunc_i32(f32(float(arr[1]))), cell)
        if ch in (0x3000, 0x20):
            g.w = trunc_i32(max_f(f32(float(g.w)), f32(self.view * 0.5)))
        n = arr[1]
        for r in range(max(0, n)):                  # row r at r · cell (a wider bitmap runs on)
            alpha[r * cell:r * cell + n] = bytes((v >> 24) & 0xff for v in arr[2 + r * n:2 + r * n + n])
        if cell > 0:
            row = _sdiv(g.cell, self.cols)
            x0 = (g.cell - row * self.cols) * cell
            for r in range(cell):
                base = (r + row * cell) * self.tex_w + x0
                self.atlas[base:base + cell] = alpha[r * cell:(r + 1) * cell]
        if self.tail is None:
            self.tail = g
        if self.head is not None:
            self.head.prev = g
        g.prev = None
        g.next = self.head
        self.head = g
        return g

    def _create_queued(self) -> None:
        """Create every queued glyph — the loop re-reads the count, so a glyph a creation
        queues on the way (its char at the size the font is at now) is created too."""
        k = 0
        while k < len(self.queue):
            ch, size = self.queue[k]
            self.create_uni_char_glyph(ch, size)
            k += 1
        self.queue = []

    def sync(self, upload: bool) -> None:
        """``Sync(upload)``: create the queued glyphs; with *upload* (and a change) the atlas
        goes to GL and every cached glyph is marked uploaded."""
        gl = self.gl
        if not self.queue:
            if not self.dirty:
                return
        else:
            self._create_queued()
            self.dirty = 1
        if upload:
            if gl is not None:
                gl._call('glEnable', GL_TEXTURE_2D)
                gl._call('glBindTexture', GL_TEXTURE_2D, self.tex_name)
                gl._call('glBindTexture', GL_TEXTURE_2D, self.tex_name)
                for p, v in ((GL_TEX_MIN, GL_NEAREST), (GL_TEX_MAG, GL_NEAREST),
                             (GL_WRAP_S, GL_CLAMP_TO_EDGE), (GL_WRAP_T, GL_CLAMP_TO_EDGE)):
                    gl._call('glTexParameteri', GL_TEXTURE_2D, p, v)
                gl._call('glTexImage2D', GL_TEXTURE_2D, 0, GL_ALPHA, self.tex_w, self.tex_h, 0,
                         GL_ALPHA, GL_UNSIGNED_BYTE, _atlas_id(self.atlas))
                gl._call('glDisable', GL_TEXTURE_2D)
            g = self.head
            while g is not None:
                g.up = 1
                g = g.next
            self.dirty = 0

    def check_string_glyph_enable(self, s: bytes, n: int, create: bool = True) -> int:
        """``CheckStringGlyphEnable(s, n, create)``: 1 when every glyph is cached, or (with
        *create*) after creating the queued ones at once."""
        if not s or s[0] == 0:
            return 1
        ok = 1
        i = 0
        res = ok
        while True:
            res = ok
            if n <= i:
                break
            k = utf8_size(s, i)
            if k < 1:
                break
            c = utf8_char(s, i)
            if c == -1:
                break
            g = self.get_uni_char_glyph(c)
            i += k
            res = ok if g is not None else 0
            ok = res
            if _byte(s, i) == 0:
                break
        if res:
            return res
        if not create:
            return 0
        if self.queue:
            self._create_queued()
            self.dirty = 1
        return 1

    # ----------------------------------------------------------------- draw ---
    def draw_string(self, s: bytes, x: int, y: int, colour: int, draw: bool) -> int:
        """``DrawString(s, x, y, colour, draw)``: the width in design units; with *draw* the
        quads at (x, y) in the current GL matrices (a shadow first when +0xec is set)."""
        gl = self.gl
        s = bytes(s).split(b'\0', 1)[0] + b'\0'
        n = len(s) - 1
        self.check_string_glyph_enable(s, n, True)
        if gl is not None:
            gl._call('glEnable', GL_TEXTURE_2D)
            gl._call('glBindTexture', GL_TEXTURE_2D, self.tex_name)
        width = 0
        verts: List[float] = []
        uvs: List[float] = []
        all_up = True
        nq = 0
        if s[0] != 0:
            inv_w = f32(1.0 / float(self.tex_w)) if self.tex_w else float('inf')
            inv_h = f32(1.0 / float(self.tex_h)) if self.tex_h else float('inf')
            pen = 0
            i = 0
            while True:
                if n <= i:
                    break
                k = utf8_size(s, i)
                c = utf8_char(s, i)
                g = self.get_uni_char_glyph(c)
                if g is None:
                    return width
                up = g.up
                x0 = f32(float(pen))
                fw = f32(float(g.w))
                uc = c & 0xFFFFFFFF
                if draw and (uc > 0x20 or not (1 << (uc & 0x3f)) & SKIP_QUAD):
                    h = f32(float(g.h))
                    row = _sdiv(g.cell, self.cols)
                    px = trunc_i32(f32(self.cell * f32(float(g.cell - row * self.cols))))
                    py = trunc_i32(f32(self.cell * f32(float(row))))
                    x1 = f32(x0 + fw)
                    verts += [x0, 0.0, x0, h, x1, 0.0, x1, 0.0, x0, h, x1, h]
                    u0 = f32(inv_w * f32(float(px)))
                    u1 = f32(inv_w * f32(float(g.w + px)))
                    v0 = f32(inv_h * f32(float(py)))
                    v1 = f32(inv_h * f32(float(g.h + py)))
                    uvs += [u0, v0, u0, v1, u1, v0, u1, v0, u0, v1, u1, v1]
                    nq += 1
                i += k
                all_up = bool(up) and all_up
                pen = trunc_i32(f32(x0 + fw))
                width = _s32(width + ceil_i32(f32(fw / self.scale)))     # fcvtps: rounded up
                if _byte(s, i) == 0:
                    break
        if draw and gl is not None:
            if all_up:
                c = colour & 0xFFFFFFFF
                r, gg, b, a = (f32(float(c >> 24) / 255.0), f32(float(c >> 16 & 0xff) / 255.0),
                               f32(float(c >> 8 & 0xff) / 255.0), f32(float(c & 0xff) / 255.0))
                gl._call('glPushMatrix')
                gl._call('glTranslatef', _arr([f32(float(x)), f32(float(y)), 0.0]))
                gl._pointer('glVertexPointer', GL_VERTEX_ARRAY, 2, GL_FLOAT, verts)
                gl._enable_client(GL_VERTEX_ARRAY)
                gl._disable_client(GL_COLOR_ARRAY)
                gl._pointer('glTexCoordPointer', GL_TEXTURE_COORD_ARRAY, 2, GL_FLOAT, uvs)
                gl._enable_client(GL_TEXTURE_COORD_ARRAY)
                if self.shadow:
                    gl._call('glColor4f', _arr([f32(r * f32(0.2)), f32(gg * f32(0.2)),
                                                f32(b * f32(0.2)), f32(a * f32(0.8))]))
                    gl._call('glPushMatrix')
                    gl._call('glTranslatef', _arr([1.0, 1.0, 0.0]))
                    gl._draw(GL_TRIANGLES, nq * 6)
                    gl._call('glPopMatrix')
                gl._call('glColor4f', _arr([r, gg, b, a]))
                gl._draw(GL_TRIANGLES, nq * 6)
                gl._disable_client(GL_TEXTURE_COORD_ARRAY)
                gl._disable_client(GL_COLOR_ARRAY)
                gl._call('glPopMatrix')
        if gl is not None:
            gl._call('glDisable', GL_TEXTURE_2D)
        return width

    def get_string_width(self, s: bytes) -> int:
        return self.draw_string(s, 0, 0, 0, False)

    def draw_string_r(self, s: Optional[bytes], x: int, y: int, colour: int, draw: bool,
                      max_w: int, want_lines: bool = False):
        """``DrawStringR(s, x, y, colour, draw, &w, &h, max_w, &lines, out)``: word-wrapped
        lines (newlines, *max_w* in design units, the language's word rule) drawn at
        y + scale·(int)size·i + 2·max(0, i − 1); returns (w, h, lines, the line strings).  A
        word wider than *max_w* never ends, and one right after skipped leading spaces copies
        a negative length (both ``RuntimeError``: the game hangs or crashes)."""
        gl = self.gl
        w = h = nlines = 0
        out: List[bytes] = []
        if s is None or not s or s[0] == 0:
            return w, h, (0 if want_lines else None), out
        s = bytes(s).split(b'\0', 1)[0] + b'\0'
        if not self.check_string_glyph_enable(s, len(s) - 1, True):
            return w, h, None, out
        size_f, scale = self.size, self.scale
        if gl is not None:
            gl._call('glEnable', GL_TEXTURE_2D)
            gl._call('glBindTexture', GL_TEXTURE_2D, self.tex_name)
        lang = self.lang
        cur = 0          # param_10
        line = 0         # pbVar9
        seen = set()
        while True:
            start = cur
            if max_w >= 0 and lang != LANG_NONE and line == cur:
                c = utf8_char(s, cur)
                line = cur
                while c == 0x20:
                    line = pointer_of_index(s, line, 1)
                    c = utf8_char(s, line)
                start = line
            key = (line, cur)
            end = calc_word_end(s, start, lang)
            if end is None or end == start:
                break
            nb = end - line
            if nb < 1:
                break
            emit = None
            if utf8_char(s, line) == 10:
                end = pointer_of_index(s, line, 1)
                emit = (nb, end)
            else:
                if max_w > 0:
                    wd = self.draw_string(s[line:line + nb], 0, 0, 0, False)
                    if max_w < wd:
                        emit = (cur - line, cur)
                if emit is None:
                    if utf8_char(s, end) == 10:
                        emit = (nb, pointer_of_index(s, end, 1))
                    else:
                        cur = end
                        if utf8_char(s, end) == 0:
                            emit = (nb, end)
            if emit is not None:
                nb, end = emit
                if nb < 0:
                    raise RuntimeError('DrawStringR: the line before an over-wide word starts '
                                       'after it (skipped spaces): a negative memcpy')
                if key in seen:
                    raise RuntimeError('DrawStringR: a word wider than the line never ends')
                seen.add(key)
                buf = s[line:line + max(0, nb)].split(b'\0', 1)[0]
                yy = f32(f32(f32(float(y)) + f32(f32(scale * f32(float(trunc_i32(size_f))))
                                                  * f32(float(nlines))))
                         + f32(float(max(0, nlines - 1) << 1)))
                lw = self.draw_string(buf, x, trunc_i32(yy), colour, draw)
                out.append(buf)
                w = max(w, lw)
                nlines += 1
                if gl is not None:
                    gl._call('glEnable', GL_TEXTURE_2D)
                    gl._call('glBindTexture', GL_TEXTURE_2D, self.tex_name)
                line = cur = end
            if _byte(s, line) == 0:
                break
        if gl is not None:
            gl._call('glDisable', GL_TEXTURE_2D)
        h = _s32(nlines * trunc_i32(self.size) + max(0, nlines - 1) * 2)
        return w, h, (nlines if want_lines else None), out

    def get_string_size_r(self, s: Optional[bytes], max_w: int, want_lines: bool = False):
        return self.draw_string_r(s, 0, 0, 0, False, max_w, want_lines)

    # ----------------------------------------------------------------- state ---
    def state(self) -> dict:
        """What a check compares: the scalar fields, the height cache, the queue, the LRU list
        (most recent first) and the free list, every node, the atlas digest."""
        order, g = [], self.head
        while g is not None:
            order.append(g.cell)
            g = g.next
        free, g = [], self.free
        while g is not None and len(free) <= N_GLYPHS:
            free.append(g.cell)
            g = g.next
        return {'f': [_arr([self.size0, self.cell]), self.height, _arr([self.view, self.size]),
                      self.cols, self.tex_w, self.tex_h, _arr([self.ratio]), self.n_glyphs,
                      self.lang, self.view_i, _arr([self.scale]), self.shadow, self.dirty],
                'hcache': [[v[0], _arr([v[1], v[2]])] for v in self.hcache],
                'queue': [list(q) for q in self.queue],
                'lru': order, 'free': free,
                'nodes': [[n.ch, n.size, n.w, n.h, n.up] for n in self.nodes],
                'atlas': _atlas_id(self.atlas)}


def _atlas_id(a: Optional[bytearray]) -> Optional[str]:
    if a is None:
        return None
    import hashlib
    return hashlib.sha256(bytes(a)).hexdigest()[:32]


__all__ = ['MtxFont', 'Glyph', 'utf8_size', 'utf8_char', 'pointer_of_index', 'char_at', 'length_mls',
           'calc_word_end', 'upper2pow', 'N_GLYPHS']

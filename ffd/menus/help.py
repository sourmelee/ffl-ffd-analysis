"""The Help screen — reference models of the original Android routines, checked byte-for-byte by
``tools/help_oracle.py``.

The Help screen is MenuClass mode 11.  Event op 0x76 (``ShowHelpDialog``) opens it through
``SetHelpDialog(column, page, top)`` and the field's pause mode 0x30004 (``MenuInit(11)``); the
title screen through ``SetHelpDialog()`` + ``MenuInit(11)``; the Config screen by setting the
menu mode to 11 (the help then starts from state 0 and returns to Config).  Spec:
``docs/formats/help.md``.

The model works on the **MenuClass image** (``World.m``, the MenuClass at GameClass + 0x34460;
pointer fields excluded) plus the GameClass data the routines read, kept structured:

* the help text: the strings of ``system_message.msd`` section 3 in the game's language
  (``World.lines``, GameClass +0x4de18) and the per-column line ranges of section 14
  (``World.ranges``, s16 first / last line per column; GameClass +0x4de30 = the column count,
  +0x4de34 = count − 1, the column drawn in the small font);
* the help table ``GameClass::LoadHelp`` builds (``World.help``, GameClass +0x7bfd0): per column
  the title, the body lines and a one-byte terminator (``END``), and the count of those entries;
* ``layout.dat`` (``World.layout``, read through ``GameClass::GetLayoutDataParam``).

Every call outside the screen is recorded in ``World.calls`` (sounds, keys, the touch panel,
draw calls, debug prints, the JNI call of the privacy-policy column).

Routines (``MenuClass::`` unless noted):

* the data: ``GameClass::LoadHelp`` :func:`load_help`, ``InitHelpInfo`` and the getters
  (:func:`get_help_column_count`, :func:`get_help_page_count`, :func:`get_help_total_line_count`,
  :func:`get_help_line_count`, :func:`get_help_message_column`, :func:`get_help_message_line`);
* opening: :func:`init_help_info`, :func:`set_help` (``SetHelp(c, p, ret, top)`` and
  ``SetHelpDialog(c, p, top)``), :func:`set_help_default` (``SetHelpDialog()`` / ``SetHelp()``),
  :func:`help_func_start`;
* the frame: :func:`help_func` → :func:`help_func_column` / :func:`help_func_page`,
  :func:`help_func_page_return`; leaving: :func:`init_help_return` (``InitHelpReturn`` and
  ``InitMenuMode(12)``), :func:`init_menu_mode`;
* the touch layer the screen runs on: :func:`reset_widget` (``ResetWidget``, the help case),
  :func:`add_widget`, :func:`move_widget` (``MoveWidget``: hit tests, taps, the scrolling list,
  inertia, the scroll bar) and ``GameClass::GetLayoutDataParam`` :func:`layout_param`;
* drawing: :func:`draw_help`, :func:`draw_help_column`, :func:`draw_help_page`,
  :func:`draw_menu` (the help / Config cases and the fade);
* :func:`menu_func` — one ``MenuClass::MenuFunc`` frame in the help / Config modes.

Retail text without the engine: :func:`parse_help_text` (``system_message.msd`` → lines and
ranges) and :func:`help_columns` (what ``LoadHelp`` keeps of each column).
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

# ------------------------------------------------------------- GameClass ---
GC_LANG = 0xc                               # message language (0 ja, 1 en, …)
GC_HELP_TEXT = 0x4de18                      # MyLocalStringArray: system_message.msd §3
GC_COLUMNS = 0x4de30                        # int: columns (§14 count)
GC_LAST = 0x4de34                           # int: columns − 1 (drawn in the small font)
GC_RANGES = 0x4de38                         # s16 (first, last) line per column (§14)
GC_LAYOUT = 0x4de60                         # layout.dat
GC_GFX = 0x172f8                            # GameClass's MtxGraphics3D* (DrawBorderWindow)
GC_HELP = 0x7bfd0                           # int count; +8 int* counts; +0x10 char** columns[]
MENU = 0x34460                              # MenuClass
HELP_TEXT_SECTION, HELP_RANGE_SECTION = 3, 14   # system_message.msd sections (word 3 / 14 of the TOC)
LANGUAGES = 6

# ------------------------------------------------------------- MenuClass ---
MN_CLOSED = 0x2                             # u8: MenuFunc's result (the menu has faded out)
MN_PHASE, MN_PHASE_T = 0x4, 0x8             # 0 fade in, 1 running, 2 fade out; frames in phase
MN_CUR_MODE, MN_MODE, MN_TIME = 0x10, 0x14, 0x18
MN_SEL0, MN_CUR = 0x24, 0x28                # Config: cursor (+0x28 = 2 is its Help row)
MN_FLAG34 = 0x34
MN_STATE, MN_FOLLOW = 0x40, 0x44
MN_DIALOG = 0x303                           # u8: a dialog is left on screen
MN_ANIMS, N_ANIMS = 0x748, 24               # MtxAnmCtrl* (excluded from the image)
ANIM_TIME = 0x88                            # MtxAnmCtrl: float time MenuFunc writes
H_STATE, H_NEXT = 0x888, 0x88c              # 0 restart, 1 column list, 2 page; next state
H_COLUMN, H_PAGE = 0x890, 0x894
H_RETURN, H_TOP_START, H_TOP = 0x898, 0x89c, 0x8a0
W_TABLE, W_COUNT, W_SIZE = 0x8a4, 32, 0x18  # touch widgets: id, x, y, w, h, flags (ints)
W_ROW = 8                                   # widget flag: a row of the scrolling list
T_PRESS, T_TAP, T_DOWN, T_HELD = 0xba4, 0xba8, 0xbac, 0xbb0
T_HOLD, T_HIT, T_POS, T_START, T_WAS = 0xbb4, 0xbb8, 0xbbc, 0xbc4, 0xbcc
MN_SLIDE = 0xbd0
L_SCROLL, L_ROWS, L_REC, L_TOP = 0xbe4, 0xbe8, 0xbec, 0xbf0
L_ROW_H, L_VIEW_H, L_ID_STEP, L_FLAGS = 0xbf4, 0xbf8, 0xbfc, 0xc00
L_SAVED, L_VEL = 0xc04, 0xc08               # the column list's scroll; the velocity (float)
L_BAR, L_EDGE = 0x10000, 0x20000            # L_FLAGS: scroll-bar drag; edge auto-scroll
MN_WIDGETS = (0xc10, 0xc18, 0xc20)          # MenuWidget* (excluded from the image)
MENU_SIZE = 0xc28
#: MenuClass bytes that hold pointers (not part of the image)
POINTER_RANGES = ((MN_ANIMS, MN_ANIMS + 8 * N_ANIMS), (0xc10, MENU_SIZE))

# ---------------------------------------------------------------- values ---
MODE_CONFIG, MODE_HELP, MODE_HELP_RETURN = 8, 11, 12
STATE_START, STATE_COLUMNS, STATE_PAGE = 0, 1, 2
RETURN_NONE, RETURN_CONFIG = -1, 8
LINES_PER_PAGE = 17
COLUMN_ROWS = 8                             # column rows drawn / given widgets
COLUMN_PRIVACY = 14                         # deciding it opens the privacy policy (JNI webTo)
PRIVACY_URL = 'http://www.jp.square-enix.com/privacy/'
ROW_ID, B_BACK = 20000, 0x186               # widget ids: column row k = 20000 + k; Back
LO_FRAME, LO_LIST, LO_ROW_TEXT, LO_ROW_CURSOR, LO_TITLE, LO_LINE = 0x179, 0x17a, 0x17b, 0x17c, 0x17e, 0x17f
COL_ROW_H, LINE_ROW_H, ROW_W = 44, 24, 588
SCREEN_W, SCREEN_H = 640, 384
FONT_SMALL, FONT_NORMAL = 12, 16
FADE_FRAMES = 5
K_OK, K_CANCEL, K_ANY = 0x100020, 0x400000, -1
K_UP, K_UPDOWN = 0x20004, 0xa0104
K_LEFT, K_PAGE = 0x10010, 0x150070
SE_OK = 1
END = -1                                    # a column's terminator (LoadHelp's _MALLOC(1))
VEL_DECAY = 0x3f666666                      # 0.9f
LOG_FORMAT = 'SetHelp column=%d page=%d return=%d topStart=%d'

SCHEMA = 'fforacle.menus.help/1'
FAMILIES = ('load', 'get', 'set', 'func', 'reset', 'return', 'touch', 'draw', 'frame')


# ---------------------------------------------------------------- C ints ---
def s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - 0x1_0000_0000 if v & 0x8000_0000 else v


def sdiv(a: int, b: int) -> int:
    """AArch64 ``sdiv``: truncates; ÷ 0 = 0; INT_MIN ÷ −1 = INT_MIN."""
    a, b = s32(a), s32(b)
    if b == 0:
        return 0
    q = abs(a) // abs(b)
    return s32(q if (a >= 0) == (b >= 0) else -q)


def srem(a: int, b: int) -> int:
    """``a − (a / b)·b`` as ``sdiv`` + ``msub`` compute it (÷ 0 leaves *a*)."""
    return s32(a - sdiv(a, b) * b)


# ---------------------------------------------------------------- floats ---
def f32(x: float) -> float:
    """Round to binary32 (overflow → ±inf)."""
    try:
        return struct.unpack('<f', struct.pack('<f', x))[0]
    except OverflowError:
        return math.copysign(math.inf, x)


def fbits(x: float) -> int:
    return struct.unpack('<I', struct.pack('<f', f32(x)))[0]


def ffrom(bits: int) -> float:
    return struct.unpack('<f', struct.pack('<I', bits & 0xFFFFFFFF))[0]


def scvtf(v: int) -> float:
    return f32(float(s32(v)))


def fdiv(a: float, b: float) -> float:
    """binary32 ``fdiv`` (x / 0 = ±inf, 0 / 0 and NaN operands = NaN)."""
    if b == 0.0:
        if a != a or a == 0.0:
            return math.nan
        return math.copysign(math.inf, a) * math.copysign(1.0, b)
    return f32(a / b)


def fcvtzs(x: float) -> int:
    """float → int32, truncating, saturating; NaN → 0."""
    if x != x:
        return 0
    if x >= 2147483648.0:
        return 0x7FFFFFFF
    if x < -2147483648.0:
        return -0x80000000
    return int(x)


# ============================================================ the help data ===
@dataclass
class HelpInfo:
    """``GameClass`` +0x7bfd0: the column count, then per column the number of entries and the
    entries (line indices into ``World.lines``, ``END`` for the terminator).  ``None`` for a
    column ``LoadHelp`` skipped (its two words are left as ``_MALLOC`` returned them); ``counts``
    / ``columns`` ``None`` for a NULL array."""
    count: int = 0
    counts: Optional[List[Optional[int]]] = None
    columns: Optional[List[Optional[List[int]]]] = None

    def to_json(self) -> dict:
        return {'count': self.count, 'counts': self.counts, 'columns': self.columns}

    @classmethod
    def from_json(cls, d) -> 'HelpInfo':
        if d is None:
            return cls()
        return cls(d['count'], None if d['counts'] is None else list(d['counts']),
                   None if d['columns'] is None else [None if c is None else list(c)
                                                      for c in d['columns']])


def _nonempty(s) -> bool:
    """``LoadHelp``'s test: the string's first byte is not 0."""
    if isinstance(s, (bytes, bytearray)):
        return len(s) > 0 and s[0] != 0
    return len(s) > 0 and s[0] != '\0'


def column_entries(lines: Sequence, first: int, last: int) -> Optional[List[int]]:
    """What ``LoadHelp`` keeps of one column (``None``: the column is skipped).

    From the range's last line down to its first, the first non-empty line ends the column (all
    empty: the column has only its terminator).  A range that ends before it starts is taken
    as it is: one line short (``last = first − 1``) gives a terminator-only column, two short
    skips the column.  (Ranges three or more short make the original write before its array;
    no retail range does.)"""
    end = last
    if last >= first:
        end = first - 1
        for j in range(last, first - 1, -1):
            if _nonempty(lines[j]):
                end = j
                break
    k = s32(end - first)
    if s32(k + 2) == 0:
        return None
    if k < -2:
        raise ValueError(f'help range ({first}, {last}) writes before its array')
    return [first + t for t in range(k + 1)] + [END]


def load_help(w: 'World') -> int:
    """``GameClass::LoadHelp`` (called by ``SettingMessageData`` once the messages are loaded)."""
    w.call('App::setMemoryListType', 3)
    n = w.n_columns
    w.call('_MALLOC', s32(4 * n))
    w.call('_MALLOC', s32(8 * n))
    counts: List[Optional[int]] = [None] * max(n, 0)
    cols: List[Optional[List[int]]] = [None] * max(n, 0)
    for i in range(n):
        first, last = w.ranges[i]
        ent = column_entries(w.lines, first, last)
        if ent is None:
            continue
        counts[i] = len(ent)
        w.call('_MALLOC', s32(8 * len(ent)))
        w.call('_MALLOC', 1)
        cols[i] = ent
    w.help = HelpInfo(n, counts, cols)
    w.call('App::resetMemoryListType')
    return 1


def gc_init_help_info(w: 'World') -> None:
    """``GameClass::InitHelpInfo`` (nothing calls it): count 0, both arrays NULL (not freed)."""
    w.help = HelpInfo(0, None, None)


def get_help_column_count(w: 'World') -> int:
    return w.help.count


def get_help_page_count(w: 'World', col: int) -> int:
    """(entries + 15) / 17 — with the terminator, a column of 17 body lines has 2 pages."""
    return sdiv(w.help.counts[col] + 15, LINES_PER_PAGE)


def get_help_total_line_count(w: 'World', col: int) -> int:
    """entries − 1: the title and the body lines (the terminator not counted)."""
    return s32(w.help.counts[col] - 1)


def get_help_line_count(w: 'World', col: int, page: int) -> int:
    """Lines on *page*: entries − 1 − 17·page, clamped to 1..17."""
    return min(max(s32(w.help.counts[col] + ~s32(LINES_PER_PAGE * page)), 1), LINES_PER_PAGE)


def get_help_message_column(w: 'World', col: int) -> Optional[int]:
    """The column's title (its first entry), ``None`` (NULL) from column ``count`` on."""
    if w.help.count > col:
        return w.help.columns[col][0]
    return None


def get_help_message_line(w: 'World', col: int, page: int, line: int) -> Optional[int]:
    """Entry 17·page + line + 1 while 17·page + line < entries − 1, else ``None``; the last
    line reachable is the terminator, and 17·page + line = −1 gives the title."""
    if w.help.count > col:
        idx = s32(LINES_PER_PAGE * page + line)
        if idx < s32(w.help.counts[col] - 1):
            return w.help.columns[col][idx + 1]
    return None


# ========================================================== the world ===
@dataclass
class Input:
    """One frame of input: ``KeyTrigger`` / ``KeyRepeat`` masks, the touch panel
    (``GetTouchInfo()`` +6 touching, +0x10 a new touch — MenuFunc's dialog dismissal — and
    ``MtxTouchPanel::GetPosition(0)``)."""
    trigger: int = 0
    repeat: int = 0
    touching: int = 0
    touch10: int = 0
    x: float = 0.0
    y: float = 0.0

    @classmethod
    def from_json(cls, d) -> 'Input':
        return cls(d.get('trigger', 0), d.get('repeat', 0), d.get('touching', 0),
                   d.get('touch10', 0), ffrom(d.get('x', 0)), ffrom(d.get('y', 0)))


class World:
    """The MenuClass image, the help data and the recorded calls."""

    def __init__(self, menu=None, lines=(), ranges=(), n_columns=0, last_column=0,
                 help_info=None, layout=b'', anims=(), widgets=(0, 0, 0), font=1,
                 native_reset=True):
        self.m = bytearray(menu) if menu is not None else bytearray(MENU_SIZE)
        self.lines = list(lines)
        self.ranges = [tuple(r) for r in ranges]
        self.n_columns = n_columns
        self.last_column = last_column
        self.help = help_info or HelpInfo()
        self.layout = bytes(layout)
        self.anims = sorted(anims)
        self.widgets = list(widgets)
        self.font = font
        self.native_reset = native_reset
        self.calls: List[list] = []
        self.inp = Input()

    def call(self, *c) -> None:
        self.calls.append(list(c))

    # ------------------------------------------------------------ image ---
    def r32(self, o: int) -> int:
        return struct.unpack_from('<i', self.m, o)[0]

    def w32(self, o: int, v: int) -> None:
        struct.pack_into('<I', self.m, o, v & 0xFFFFFFFF)

    def rf(self, o: int) -> float:
        return struct.unpack_from('<f', self.m, o)[0]

    def wf(self, o: int, v: float) -> None:
        struct.pack_into('<I', self.m, o, fbits(v))

    def zero(self, o: int, n: int) -> None:
        self.m[o:o + n] = bytes(n)

    # ------------------------------------------------------------- keys ---
    def key_trigger(self, mask: int) -> bool:
        self.call('KeyTrigger', s32(mask))
        return bool(self.inp.trigger & mask)

    def key_repeat(self, mask: int) -> bool:
        self.call('KeyRepeat', s32(mask))
        return bool(self.inp.repeat & mask)

    def se(self, n: int) -> None:
        self.call('ReserveSE', n)


# ======================================================== layout.dat ===
def layout_param(layout: bytes, rec: int, k: int) -> int:
    """``GameClass::GetLayoutDataParam(rec, k)``: k = 0 kind, 1 parameter, 2 x, 3 y, 4 u, 5 v,
    6 w, 7 h, 8 flags; the 16-bit fields sign-extended.  −1 for rec < 0, rec ≥ the file's
    count (BE s16) or k > 8."""
    if s32(rec) < 0:
        return -1
    count = struct.unpack_from('>h', layout, 0)[0] if len(layout) >= 2 else 0
    if count <= rec or not 0 <= k <= 8:
        return -1
    base = 2 + 14 * rec
    if k in (0, 4, 5, 8):
        return layout[base + {0: 0, 4: 7, 5: 8, 8: 13}[k]]
    return struct.unpack_from('>h', layout, base + {1: 1, 2: 3, 3: 5, 6: 9, 7: 11}[k])[0]


# ============================================================== opening ===
def init_help_info(w: World) -> None:
    """``MenuClass::InitHelpInfo`` (nothing calls it): all zero, top-start set."""
    w.zero(H_STATE, H_TOP + 4 - H_STATE)
    w.w32(H_TOP_START, 1)


def _log(w: World, col: int, page: int, ret: int, top: int) -> None:
    w.call('_sprintf', LOG_FORMAT, s32(col), s32(page), s32(ret), top)


def set_help(w: World, col: int, page: int, ret: int = RETURN_NONE, top: int = 1) -> None:
    """``SetHelp(column, page, return, topStart)``; ``SetHelpDialog(column, page, topStart)`` is
    the same with return −1 (op 0x76).  topStart (bit 0) opens the column list, else the page of
    *column* (state 2; the list's top row column − 6, at least 0).  The page is stored but the
    page view ignores it (it draws from the list's scroll, which ``ResetWidget`` zeroes)."""
    top &= 1
    _log(w, col, page, ret, top)
    w.zero(H_STATE, 0x10)
    w.zero(H_RETURN, 8)
    w.w32(H_TOP, 0)
    w.w32(H_RETURN, ret)
    if top:
        w.w32(H_STATE, STATE_COLUMNS)
        w.w32(H_TOP_START, 1)
        w.w32(H_TOP, 0)
    else:
        w.w32(H_COLUMN, col)
        w.w32(H_PAGE, page)
        w.w32(H_STATE, STATE_PAGE)
        w.w32(H_TOP_START, 0)
        w.w32(H_TOP, max(s32(col - 6), 0))
    _reset_widget_call(w, 1, 1)
    w.w32(H_NEXT, w.r32(H_STATE))


def set_help_dialog(w: World, col: int, page: int, top: int) -> None:
    set_help(w, col, page, RETURN_NONE, top)


def set_help_default(w: World, ret: int = RETURN_NONE) -> None:
    """``SetHelpDialog()`` (return −1: the title screen) and ``SetHelp()`` (return 8: Config):
    the column list from column 0."""
    _log(w, 0, 0, ret, 1)
    w.w32(H_TOP, 0)
    w.zero(H_STATE, 0x10)
    w.w32(H_STATE, STATE_COLUMNS)
    w.w32(H_RETURN, ret)
    w.w32(H_TOP_START, 1)
    w.w32(H_TOP, 0)
    _reset_widget_call(w, 1, 1)
    w.w32(H_NEXT, w.r32(H_STATE))


def help_func_start(w: World) -> int:
    """``HelpFuncStart`` (= ``HelpFunc`` state 0): ``SetHelp()``; returns 0."""
    set_help_default(w, RETURN_CONFIG)
    return 0


# ================================================================ frame ===
def help_func(w: World) -> int:
    """One frame of the Help screen (``MenuFunc`` mode 11).  A pending state (+0x88c) is taken
    first with the page reset to 0 and the widgets rebuilt.  Returns 1 when the screen closes."""
    w.call('ReserveSoft', 0, 1)
    state, nxt = w.r32(H_STATE), w.r32(H_NEXT)
    if state != nxt:
        w.w32(H_STATE, nxt)
        w.w32(H_PAGE, 0)
        _reset_widget_call(w, 1, 1)
        state = w.r32(H_STATE)
    if state == STATE_PAGE:
        return help_func_page(w)
    if state == STATE_COLUMNS:
        return help_func_column(w)
    if state != STATE_START:
        return 1
    return help_func_start(w)


def help_func_column(w: World) -> int:
    """The column list: OK (or a tap on the selected row) opens the column's page — column 14
    opens the privacy policy in the browser instead and stays; up / down wrap through the
    columns; Cancel / Back closes (return −1) or goes back to the return mode (+0x14 = 12);
    touching a row selects its column."""
    col = w.r32(H_COLUMN)
    if w.key_trigger(K_OK) or w.r32(T_TAP) == s32(col + ROW_ID):
        if col == COLUMN_PRIVACY:
            w.call('GetStaticMethodID', 'webTo', '(Ljava/lang/String;)V')
            w.call('NewStringUTF', PRIVACY_URL)
            w.call('CallStaticVoidMethod', 'webTo')
        else:
            w.w32(H_NEXT, STATE_PAGE)
        w.se(SE_OK)
        return 0
    if w.key_repeat(K_UPDOWN):
        d = -1 if w.key_repeat(K_UP) else 1
        n = get_help_column_count(w)
        w.w32(H_COLUMN, srem(s32(n + d + w.r32(H_COLUMN)), n))
        w.se(SE_OK)
        return 0
    if w.key_trigger(K_CANCEL) or w.r32(T_TAP) == B_BACK:
        w.se(SE_OK)
        w.w32(H_NEXT, STATE_START)
        if w.r32(H_RETURN) == RETURN_NONE:
            return 1
        w.w32(0x14, MODE_HELP_RETURN)
        return 0
    down = w.r32(T_DOWN)
    if down >= ROW_ID:
        w.w32(H_COLUMN, s32(down - ROW_ID))
    return 0


def _leave_page(w: World) -> int:
    w.se(SE_OK)
    top = w.r32(H_TOP_START) & 1
    w.w32(H_NEXT, top)
    return int(top == 0)


def help_func_page(w: World) -> int:
    """A column's page: left / right step the page index (wrapping, only with 2+ pages); OK on
    the last page, Cancel or Back leave — to the column list when opened from it, else the
    screen closes (returns 1).  The index changes nothing on screen: the lines are drawn from
    the list's scroll."""
    if w.key_repeat(K_PAGE):
        d = -1 if w.key_repeat(K_LEFT) else 1
        col = w.r32(H_COLUMN)
        pages = get_help_page_count(w, col)
        if w.key_repeat(K_OK) and s32(w.r32(H_PAGE) + d) == pages:
            return _leave_page(w)
        if get_help_page_count(w, col) >= 2:
            w.w32(H_PAGE, srem(s32(pages + d + w.r32(H_PAGE)), pages))
            w.se(SE_OK)
        return 0
    if w.key_trigger(K_CANCEL) or w.r32(T_TAP) == B_BACK:
        return _leave_page(w)
    return 0


def help_func_page_return(w: World) -> int:
    """``HelpFuncPageReturn`` (nothing calls it; ``HelpFuncPage`` inlines it)."""
    return _leave_page(w)


# ============================================================== leaving ===
def init_menu_mode(w: World, mode: int, reset: int = 0, fade: int = 0) -> int:
    """``MenuClass::InitMenuMode`` for the modes the Help screen goes through: 11 (help),
    12 (back from help: :func:`init_help_return`), 8 (Config), 9, 14 and the out-of-range
    ones (the return −1)."""
    w.call('App::setMemoryListType', 6)
    w.zero(L_SAVED, 8)
    w.zero(L_SCROLL, 8)
    mode = s32(mode)
    if mode == MODE_CONFIG:
        w.w32(MN_SEL0, 0)
        w.w32(MN_CUR, 0)
    elif mode == 9:
        w.w32(MN_FLAG34, 1)
    elif mode == MODE_HELP_RETURN:
        init_help_return(w)
    elif not (mode in (MODE_HELP, 14) or mode & 0xFFFFFFFF > 16):
        raise NotImplementedError(f'InitMenuMode({mode}) is outside the Help screen')
    w.w32(MN_STATE, 0)
    _reset_widget_call(w, 1, 1)
    w.call('App::resetMemoryListType')
    if fade & 1:
        w.w32(MN_PHASE, 0)
        w.w32(MN_PHASE_T, 0)
    w.w32(MN_TIME, 0)
    return 1


def init_help_return(w: World) -> None:
    """``InitHelpReturn`` = ``InitMenuMode(12)``'s body: the mode becomes the return mode (its
    ``InitMenuMode`` runs), the follow-up state is taken, and coming back to Config puts its
    cursor on row 2 (Help)."""
    ret = w.r32(H_RETURN)
    w.w32(MN_MODE, ret)
    w.w32(MN_TIME, 0)
    w.w32(MN_CUR_MODE, ret)
    init_menu_mode(w, ret, 0, 0)
    follow = w.r32(MN_FOLLOW)
    if follow >= 0:
        w.w32(MN_STATE, follow)
        _reset_widget_call(w, 1, 1)
    w.w32(MN_FOLLOW, -1)
    w.call('SetRemainDialog', 0)
    if w.r32(H_RETURN) == RETURN_CONFIG:
        w.w32(MN_CUR, 2)


# ========================================================= touch layer ===
def _reset_widget_call(w: World, a: int, b: int) -> None:
    if w.native_reset:
        reset_widget(w, a, b)
    else:
        w.call('ResetWidget', a, b)


def _free_widget(w: World) -> Optional[int]:
    for i in range(W_COUNT):
        o = W_TABLE + W_SIZE * i
        if w.r32(o) == 0:
            return o
    return None


def add_widget(w: World, wid: int, flags: int) -> None:
    """``MenuClass::AddWidget(id, flags)``: the layout record *id*'s x, y, w, h into the first
    free entry (none free: nothing)."""
    vals = [layout_param(w.layout, wid, k) for k in (2, 3, 6, 7)]
    o = _free_widget(w)
    if o is not None:
        for k, v in enumerate((wid, *vals, flags)):
            w.w32(o + 4 * k, v)


def reset_widget(w: World, a: int, b: int) -> None:
    """``MenuClass::ResetWidget(a, b)`` for the help mode (and the modes that add nothing):
    the widget table cleared, with *b* the touch state too; the three list widgets' selections
    reset; then in mode 11 the column rows (8 rows of 588 × 44 under layout record 0x179, ids
    20000 + row, the scrolling list of the columns with the saved scroll) or the page (rows
    of 24, the total line count, scroll 0, the column list's scroll saved), and Back (0x186)."""
    w.zero(W_TABLE, W_COUNT * W_SIZE)
    if b & 1:
        w.w32(L_VEL, 0)
        w.m[T_WAS] = 0
        w.zero(T_HOLD, 4)
        w.zero(L_ROW_H, 16)
        w.zero(T_PRESS, 16)
        w.zero(L_REC, 8)
    for k in range(3):
        if w.widgets[k]:
            w.call('MenuWidget::ResetSelectState', k)
        w.call('InitMenuItemCtrlSelectParam', k)
    mode = w.r32(MN_CUR_MODE)
    if mode & 0xFFFFFFFF > 15 or mode in (9, 10, 12, 14):
        return
    if mode != MODE_HELP:
        raise NotImplementedError(f'ResetWidget in mode {mode} is outside the Help screen')
    state = w.r32(H_STATE)
    lp = lambda k: layout_param(w.layout, LO_FRAME, k)       # noqa: E731
    if state == STATE_PAGE:
        w.w32(L_REC, LO_FRAME)
        w.w32(L_TOP, s32(lp(3) + 2))
        h = lp(7)
        w.w32(L_ROW_H, LINE_ROW_H)
        w.w32(L_SAVED, w.r32(L_SCROLL))
        w.w32(L_VIEW_H, s32(h - 4))
        w.w32(L_ID_STEP, 1)
        w.w32(L_FLAGS, L_BAR)
        w.w32(L_ROWS, get_help_total_line_count(w, w.r32(H_COLUMN)))
        w.w32(L_SCROLL, 0)
    elif state == STATE_COLUMNS:
        x, y = lp(2), lp(3)
        lp(6)
        lp(7)
        for k in range(COLUMN_ROWS):
            o = _free_widget(w)
            if o is not None:
                for j, v in enumerate((ROW_ID + k, s32(x + 2), s32(COL_ROW_H * k + y + 2),
                                       ROW_W, COL_ROW_H, W_ROW)):
                    w.w32(o + 4 * j, v)
        w.w32(L_REC, LO_FRAME)
        w.w32(L_TOP, s32(lp(3) + 2))
        w.w32(L_VIEW_H, s32(lp(7) - 4))
        w.w32(L_ROW_H, COL_ROW_H)
        w.w32(L_ID_STEP, 1)
        w.w32(L_FLAGS, L_BAR)
        w.w32(L_ROWS, get_help_column_count(w))
        w.w32(L_SCROLL, w.r32(L_SAVED))
    add_widget(w, B_BACK, 3)


def _hit(w: World, x: float, y: float) -> int:
    """The widget under (x, y): the first entry (in table order, up to the first free one)
    whose rectangle holds the point; list rows move with the scroll, their id is advanced by
    the rows scrolled past, and they cannot be hit with the finger outside the list's view."""
    top, view, scroll, rowh = w.r32(L_TOP), w.r32(L_VIEW_H), w.r32(L_SCROLL), w.r32(L_ROW_H)
    past = sdiv(scroll, rowh)
    outside = y < scvtf(top) or y >= scvtf(s32(view + top))
    for i in range(W_COUNT):
        o = W_TABLE + W_SIZE * i
        wid = w.r32(o)
        if wid == 0:
            return 0
        flags = w.r32(o + 0x14)
        ex, ey = w.r32(o + 4), w.r32(o + 8)
        if flags & W_ROW:
            if outside:
                continue
            ey = s32(ey + s32(past * rowh - scroll))
        if x < scvtf(ex):
            continue
        if not (x < scvtf(s32(w.r32(o + 0xc) + ex)) and y >= scvtf(ey)):
            continue
        if y >= scvtf(s32(w.r32(o + 0x10) + ey)):
            continue
        if not flags & W_ROW:
            return wid
        hit = s32(wid + w.r32(L_ID_STEP) * past)
        was = w.m[T_WAS]
        if was:
            y0 = w.rf(T_START + 4)
            if y < f32(y0 - 4.0) or y > f32(y0 + 4.0):
                if not (w.r32(L_FLAGS) >> 17) & 1:
                    hit = 0
        if w.rf(L_VEL) != 0.0 and not was:
            hit = 0
        return hit
    return 0


def move_widget(w: World) -> None:
    """``MenuClass::MoveWidget`` — the touch layer of every menu screen, run each frame before
    the screen's routine.

    * +0xba8 (tap) is the pressed widget on the frame the finger lifts; +0xbac (down) the
      widget under the finger on the frame it lands; +0xba4 the pressed widget (lost when the
      finger leaves it), +0xbb0 the press on its first frame and from the 11th held frame on.
    * A list row moved more than 4 px from where the touch started is no longer hit; a new
      touch while the list still coasts hits nothing.
    * Scrolling: the list follows the finger (velocity = this frame's y − last frame's y, kept
      ×0.9 per frame after the lift and dropped below 1); a touch that started in the 48 px
      strip at the layout record's right edge drags the list like a scroll bar; the scroll is
      clamped to 0 .. rows · row height − view height.  Nothing scrolls while a slide (+0xbd0
      2..5) runs."""
    inp = w.inp
    w.call('GetTouchInfo')
    touching = inp.touching & 0xFF
    w.w32(T_HELD, 0)
    w.zero(T_TAP, 8)
    if (w.r32(MN_SLIDE) - 2) & 0xFFFFFFFF <= 3:
        w.m[T_WAS] = 0
        w.w32(L_VEL, 0)
        w.w32(T_HOLD, 0)
        w.w32(T_PRESS, 0)
        return
    if touching:
        w.call('MtxTouchPanel::GetPosition', 0)
        x, y = f32(inp.x), f32(inp.y)
        hit = _hit(w, x, y)
        if w.m[T_WAS]:
            w.w32(T_HIT, hit)
            w.wf(L_VEL, f32(y - w.rf(T_POS + 4)))
            p = w.r32(T_PRESS)
            if p != 0 and p != hit:
                w.w32(T_PRESS, 0)
                w.w32(T_HOLD, 0)
            elif p == 0:
                w.w32(T_HOLD, 0)
            else:
                c = w.r32(T_HOLD)
                w.w32(T_HOLD, s32(c + 1))
                if c >= 10:
                    w.w32(T_HELD, p)
        else:
            w.w32(T_DOWN, hit)
            w.w32(T_PRESS, hit)
            w.w32(T_HELD, hit)
            w.w32(T_HOLD, 1)
            w.wf(T_START, x)
            w.wf(T_START + 4, y)
            w.w32(L_VEL, 0)
        w.wf(T_POS, x)
        w.wf(T_POS + 4, y)
    else:
        v = f32(w.rf(L_VEL) * ffrom(VEL_DECAY))
        if v < 1.0 and v > -1.0:
            v = 0.0
        w.wf(L_VEL, v)
        if w.m[T_WAS]:
            w.w32(T_TAP, w.r32(T_PRESS))
        w.w32(T_HOLD, 0)
        w.w32(T_PRESS, 0)
    if w.r32(L_ROW_H) != 0:
        _scroll(w, touching)
    w.m[T_WAS] = touching


def _scroll(w: World, touching: int) -> None:
    flags = w.r32(L_FLAGS)
    if flags & L_EDGE:
        top, py = w.r32(L_TOP), w.rf(T_POS + 4)
        if py < scvtf(top):
            w.w32(L_SCROLL, s32(w.r32(L_SCROLL) - 8))
        lim = scvtf(s32(w.r32(L_VIEW_H) + top))
        if not (py < lim or py != py):              # b.lt: an unordered compare counts as less
            w.w32(L_SCROLL, s32(w.r32(L_SCROLL) + 8))
    else:
        w.w32(L_SCROLL, fcvtzs(f32(scvtf(w.r32(L_SCROLL)) - w.rf(L_VEL))))
        if touching and flags & L_BAR:
            rec = w.r32(L_REC)
            lx, lw = layout_param(w.layout, rec, 2), layout_param(w.layout, rec, 6)
            right = s32(lw + lx)
            ly, lh = layout_param(w.layout, rec, 3), layout_param(w.layout, rec, 7)
            sx, sy = w.rf(T_START), w.rf(T_START + 4)
            if (sx >= scvtf(s32(right - 48)) and sx < scvtf(right)
                    and sy >= scvtf(ly) and sy < scvtf(s32(lh + ly))):
                v = f32(w.rf(T_POS + 4) - scvtf(ly))
                v = f32(v + -24.0)
                v = f32(v * scvtf(w.r32(L_ROWS)))
                v = f32(v * scvtf(w.r32(L_ROW_H)))
                v = fdiv(v, scvtf(s32(lh - 48)))
                v = f32(v - scvtf(sdiv(w.r32(L_VIEW_H), 2)))
                w.w32(L_SCROLL, fcvtzs(v))
    mx = s32(w.r32(L_ROW_H) * w.r32(L_ROWS) - w.r32(L_VIEW_H))
    s = w.r32(L_SCROLL)
    if s > mx:
        s = mx
        w.w32(L_SCROLL, mx)
        w.w32(L_VEL, 0)
    if s < 0:
        w.w32(L_SCROLL, 0)
        w.w32(L_VEL, 0)


# ============================================================== drawing ===
def draw_help(w: World) -> None:
    """``DrawHelp``: state 0 / 1 the column list, 2 the page (``DrawMenu`` does the same)."""
    state = w.r32(H_STATE) & 0xFFFFFFFF
    if state < 2:
        draw_help_column(w)
    elif state == 2:
        draw_help_page(w)


def _frame(w: World) -> None:
    w.call('DrawMenuBG')
    w.call('DrawLayoutData', LO_FRAME, 0, 0)
    w.call('SetColor', -1)
    w.call('DrawWidget')


def draw_help_column(w: World) -> None:
    """The column list: 8 bordered rows (588 × 44) from the first row scrolled to, moved up by
    the scroll's remainder, each with its column's title (layout 0x17b), the selected column's
    cursor (0x17c); clipped to the list's view."""
    _frame(w)
    w.call('DrawLayoutData', LO_LIST, 0, 0)
    w.call('SetScissor', 0, w.r32(L_TOP), SCREEN_W, w.r32(L_VIEW_H))
    x = s32(layout_param(w.layout, LO_FRAME, 2) + 2)
    y = s32(layout_param(w.layout, LO_FRAME, 3) + 2)
    for k in range(COLUMN_ROWS):
        scroll, rowh = w.r32(L_SCROLL), w.r32(L_ROW_H)
        col = s32(k + sdiv(scroll, rowh))
        title = get_help_message_column(w, col)
        r = srem(scroll, rowh)
        dy = s32(COL_ROW_H * k - r)
        w.call('DrawBorderWindow', x, s32(s32(y + COL_ROW_H * k) - r), ROW_W, COL_ROW_H, 255, 0, 0, 0)
        w.call('SetUserMessage', 0, title)
        w.call('SetColor', -1)
        w.call('DrawLayoutData', LO_ROW_TEXT, 0x20, s32(dy + 8))
        if col == w.r32(H_COLUMN):
            w.call('DrawLayoutData', LO_ROW_CURSOR, 0, dy)
    w.call('ResetScissor')


def draw_help_page(w: World) -> None:
    """A column's page: the title (0x17e), then the lines from the first one scrolled to —
    view height / row height + 2 rows of 24 px from y = 4, moved up by the scroll's remainder,
    each line through layout 0x17f; the last column (the licence text) in the 12-px font."""
    _frame(w)
    col = w.r32(H_COLUMN)
    w.call('SetUserMessage', 0, get_help_message_column(w, col))
    w.call('DrawLayoutData', LO_TITLE, 0, 0)
    small = col == w.last_column and w.font
    if small:
        w.call('MtxFont::SetSize', FONT_SMALL, 0)
    w.call('SetScissor', 0, w.r32(L_TOP), SCREEN_W, w.r32(L_VIEW_H))
    if sdiv(w.r32(L_VIEW_H), w.r32(L_ROW_H)) >= -1:
        i, y = 0, 4
        while True:
            if i < w.r32(L_ROWS):
                scroll, rowh = w.r32(L_SCROLL), w.r32(L_ROW_H)
                past = sdiv(scroll, rowh)
                w.call('SetUserMessage', 0, get_help_message_line(w, col, 0, s32(i + past)))
                w.call('DrawLayoutData', LO_LINE, 0x20, s32(y + s32(past * rowh - scroll)))
            n = sdiv(w.r32(L_VIEW_H), w.r32(L_ROW_H))
            last = i
            i, y = i + 1, y + LINE_ROW_H
            if last > n:
                break
    w.call('ResetScissor')
    if small:
        w.call('MtxFont::SetSize', FONT_NORMAL, 0)


def get_color(r: int, g: int, b: int, a: int) -> int:
    """``GameClass::GetColor`` → 0xRRGGBBAA."""
    return (r << 24 | g << 16 | b << 8 | a) & 0xFFFFFFFF


def draw_menu(w: World) -> None:
    """``MenuClass::DrawMenu`` in the help / Config modes: the screen, then while fading
    (phase 0: 5 − frames, phase 2: frames, at most 5) a black 640 × 384 rectangle of alpha
    51 per step."""
    mode = w.r32(MN_CUR_MODE)
    if mode == MODE_HELP:
        state = w.r32(H_STATE) & 0xFFFFFFFF
        if state < 2:
            draw_help_column(w)
        elif state == 2:
            draw_help_page(w)
    elif mode == MODE_CONFIG:
        w.call('DrawConfig')
    elif not (mode in (MODE_HELP_RETURN, 14) or mode & 0xFFFFFFFF > 16):
        raise NotImplementedError(f'DrawMenu in mode {mode} is outside the Help screen')
    phase = w.r32(MN_PHASE)
    if phase == 2:
        a = min(FADE_FRAMES, w.r32(MN_PHASE_T))
    elif phase == 0:
        a = max(0, s32(FADE_FRAMES - w.r32(MN_PHASE_T)))
    else:
        return
    if a >= 1:
        w.call('FillRect', 0, 0, SCREEN_W, SCREEN_H, get_color(0, 0, 0, s32(a * 51)))


# ============================================================ MenuFunc ===
def menu_func(w: World) -> int:
    """One ``MenuClass::MenuFunc`` frame in the help / Config modes: a requested mode (+0x14)
    is entered first (``InitMenuMode``); the fade in (5 frames), the screen (``MoveWidget``,
    a dialog left on screen eats the frame until Cancel / a touch / any key, then mode 11 →
    ``HelpFunc``, mode 8 → ``ConfigFunc``), the menu animations' time, the fade out; returns
    1 once the fade out is over."""
    w.m[MN_CLOSED] = 0
    cur, req = w.r32(MN_CUR_MODE), w.r32(MN_MODE)
    if req != cur:
        w.w32(MN_TIME, 0)
        w.w32(MN_CUR_MODE, req)
        init_menu_mode(w, req, 0, 0)
        follow = w.r32(MN_FOLLOW)
        if follow >= 0:
            w.w32(MN_STATE, follow)
            _reset_widget_call(w, 1, 1)
        w.w32(MN_FOLLOW, -1)
        w.call('SetRemainDialog', 0)
    phase = w.r32(MN_PHASE)
    if phase == 2:
        if w.r32(MN_PHASE_T) >= FADE_FRAMES:
            w.m[MN_CLOSED] = 1
    elif phase == 1:
        move_widget(w)
        if w.m[MN_DIALOG]:
            w.call('ReserveSoft', 0, 1)
            if w.key_trigger(K_CANCEL) or _touch10(w) or w.key_trigger(K_ANY):
                w.se(SE_OK)
                _reset_widget_call(w, 1, 1)
                w.m[MN_DIALOG] = 0
            return 0
        mode = w.r32(MN_CUR_MODE)
        r = 0
        if mode == MODE_HELP:
            r = help_func(w)
        elif mode == MODE_CONFIG:
            w.call('ConfigFunc')
        elif not (mode in (MODE_HELP_RETURN, 14) or mode & 0xFFFFFFFF > 16):
            raise NotImplementedError(f'MenuFunc in mode {mode} is outside the Help screen')
        t = w.r32(MN_TIME)
        for k in w.anims:
            w.call('MtxAnmCtrl::Exec', k, fbits(scvtf(t)))
        if r & 1:
            w.w32(MN_PHASE, 2)
            w.w32(MN_PHASE_T, 0)
    elif phase == 0:
        if w.r32(MN_PHASE_T) >= FADE_FRAMES:
            w.w32(MN_PHASE, 1)
            w.w32(MN_PHASE_T, s32(w.r32(MN_PHASE_T) + 1))
    w.w32(MN_TIME, s32(w.r32(MN_TIME) + 1))
    w.w32(MN_PHASE_T, s32(w.r32(MN_PHASE_T) + 1))
    return int(w.m[MN_CLOSED] != 0)


def _touch10(w: World) -> bool:
    w.call('GetTouchInfo')
    return bool(w.inp.touch10 & 0xFF)


# ===================================================== retail text ===
def _toc(data: bytes) -> List[int]:
    offs = []
    for i in range(0, min(len(data), 4 * 32), 4):
        v = struct.unpack_from('<I', data, i)[0]
        if v > len(data):
            break
        offs.append(v)
        if v == len(data):
            break
    return offs


def parse_help_text(data: bytes, lang: int = 1) -> Tuple[List[bytes], List[Tuple[int, int]]]:
    """``system_message.msd`` → (the help strings in *lang*, the column ranges) as
    ``GameClass::LoadMessageData`` loads them: section 3 is ``LoadMessageData_UTF8(…, lang, 1,
    6)`` (u16-BE count, then per record six languages of one u16-BE-length UTF-8 string + NUL);
    section 14 is a u16-BE column count and that many (first, last) u16-BE pairs, read back
    as s16."""
    toc = _toc(data)
    p = toc[HELP_TEXT_SECTION]
    n = struct.unpack_from('>h', data, p)[0]
    p += 2
    lines = []
    for _ in range(max(n, 0)):
        for li in range(LANGUAGES):
            ln = struct.unpack_from('>h', data, p)[0]
            if li == lang:
                lines.append(bytes(data[p + 2:p + 2 + max(ln, 0)]))
            p += ln + 3
    q = toc[HELP_RANGE_SECTION]
    cols = struct.unpack_from('>h', data, q)[0]
    vals = struct.unpack_from(f'>{2 * max(cols, 0)}h', data, q + 2)
    return lines, [(vals[2 * i], vals[2 * i + 1]) for i in range(max(cols, 0))]


@dataclass
class Column:
    """One help column as the screen shows it: the title, the body lines (empty lines kept
    except at the end) and whether it is the small-font column."""
    title: str
    lines: List[str] = field(default_factory=list)
    small: bool = False


def help_columns(lines: Sequence[bytes], ranges: Sequence[Tuple[int, int]]) -> List[Optional[Column]]:
    """The columns ``LoadHelp`` builds, decoded (``None`` for a skipped column)."""
    out: List[Optional[Column]] = []
    for i, (first, last) in enumerate(ranges):
        ent = column_entries(lines, first, last)
        if ent is None:
            out.append(None)
            continue
        txt = [lines[e].decode('utf-8', 'replace') if e != END else '' for e in ent[:-1]]
        out.append(Column(txt[0] if txt else '', txt[1:], i == len(ranges) - 1))
    return out

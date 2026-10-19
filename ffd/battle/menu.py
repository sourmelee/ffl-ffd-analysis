"""The battle command menu and target selection — reference models of the original Android
routines, checked byte-for-byte by ``tools/btlmenu_oracle.py``.

The Android build drives the battle menus by touch (``JobsMenuListControl`` lists inside
``MenuWidget`` containers, taps on the battle sprites, swipes).  The models keep every
decision the routines make — which entries a list holds and which are enabled, where the
cursor starts, which target a tap / swipe / button selects, what is recorded in the actor
and remembered for the next turn, how the menu passes between waiting party members — and
treat the widget layer as an interface: the calls into it are recorded (``World.hooks``)
with their arguments, and its per-frame results (``MenuWidget`` +0x18 / +0x40 / +0x44 /
+0x48, the touch-panel answers) are inputs.

The model works on a synthetic address space (shared with the oracle) so the pointer
fields of the original — the menu actor, the target actor, the menu queue, the widgets'
item arrays — are compared as they are:

=================  ==========================================================
GameClass          :data:`GC_ADDR` (:class:`ffd.menus.use.UseWorld` image)
BattleClass        :data:`BC_ADDR`, :data:`BC_SIZE` bytes, actors at +0x1a8 + 0x840·slot
MtxObjCtrl         :data:`OBJ_ADDR` + 0x100·slot (the sprite object each actor +0x648 points at)
list controls      :data:`LIST_ADDR` + 0x120·i (``*(BC+0x6e50)``), item arrays at
                   :func:`items_addr` (i)
menu widgets       :data:`WIDGET_ADDR` + 0x50·i (``*(BC+0x6e70)``)
new objects        :data:`NEW_ADDR` (``operator new``: buttons, scroll bars)
touch info         :data:`TOUCH_ADDR` (``GetTouchInfo()``)
=================  ==========================================================

Routines (``BattleClass::`` unless noted; spec ``docs/formats/battle_menu.md``):

* Target selection: :func:`start_select_target`, :func:`init_target_cursor`,
  :func:`select_target_exec`, :func:`set_select_target`, :func:`change_target_one_or_all`,
  :func:`select_target_draw`, :func:`draw_target_cursor`, :func:`create_target_id_list`.
* The keypad-era routines nothing calls any more (no reference in the binary):
  :func:`move_player_target_cursor`, :func:`move_enemy_target_cursor`,
  :func:`get_cursor_move`, :func:`is_sele_target_enable`, :func:`is_target_mode_enable`,
  :func:`get_top_menu_queue`, :func:`get_menu_queue`, :func:`reset_menu_queue`,
  :func:`check_battle_menu_stop`, :func:`is_act_action_enable`,
  :func:`reset_menu_select_param`, :func:`update_menu_command_script`.
* The menu: :func:`start_battle_menu`, :func:`end_battle_menu`, :func:`battle_menu_exec`,
  :func:`set_btl_player_command`, :func:`battle_menu_main`, :func:`start_battle_menu_skill`,
  :func:`check_battle_menu_skill`, :func:`battle_menu_skill`, :func:`battle_menu_item`,
  :func:`select_item`, :func:`add_menu_queue`, :func:`is_menu_queue_setting`.
"""

from __future__ import annotations

import struct
from typing import List, Optional

from ..menus import use as U
from ..menus.equip import ITEM_SIZE, ITEMS, MEMBER_BASE, MEMBER_SIZE
from .cint import cdiv, s32

# ============================================================== layout ===
HEAP = 0x2000_0000
GC_ADDR = HEAP
BC_ADDR = HEAP + 0x50000
BC_SIZE = 0x8140
ACTOR_BASE, ACTOR_SIZE = 0x1a8, 0x840
OBJ_ADDR, OBJ_SIZE = HEAP + 0xC0000, 0x100
LIST_ADDR, LIST_SIZE, LISTS = HEAP + 0x1F4000, 0x120, 6
LIST_VT = HEAP + 0x1F4800                   # the list controls' vtable (slots +0x10, +0x70)
WIDGET_ADDR, WIDGET_SIZE, WIDGETS = HEAP + 0x1F5000, 0x50, 6
TOUCH_ADDR, TOUCH_SIZE = HEAP + 0x1F5800, 0x20
ENEMY_ADDR = HEAP + 0x1F6000                # GetEnemyData(id) → ENEMY_ADDR + 8·id
NEW_ADDR, NEW_SIZE = HEAP + 0x1F7000, 0x1000
ITEMS_ADDR, ITEMS_STRIDE = HEAP + 0x3A0000, 0x2000
ITEM_REC = 0x18                             # JobsMenuListItem
ENAME_BASE = 0x4E00_0000                    # the name pointer of monster id k: ENAME_BASE + k


def items_addr(i: int) -> int:
    """Where list control *i*'s item array lives (the u64 count header is 8 bytes before)."""
    return ITEMS_ADDR + ITEMS_STRIDE * i + 8


def actor_addr(slot: int) -> int:
    return BC_ADDR + ACTOR_BASE + ACTOR_SIZE * slot


def member_addr(idx: int) -> int:
    return GC_ADDR + MEMBER_BASE + MEMBER_SIZE * idx


def list_addr(i: int) -> int:
    return LIST_ADDR + LIST_SIZE * i


def widget_addr(i: int) -> int:
    return WIDGET_ADDR + WIDGET_SIZE * i


# ------------------------------------------------------- BattleClass ---
B_PHASE = 0x6dfc                            # 2 = battle running
B_MENU_ON = 0x6e0d                          # u8: a command menu is open
B_MENU_FRAMES = 0x6e10                      # frames the menu has been open
B_CMD_MODE = 0x6e14                         # the picked command's +0x1e (StartBattleMenuSkill)
B_STATE = 0x6e18                            # 0 opening, 1 commands, 2 spells, 3 items, 4 / 5 equipment
B_ACTOR = 0x6e20                            # BTLACT* whose menu is open
B_CMD = 0x6e28                              # the picked command
B_MEM_ON, B_MEM_CMD = 0x6e2c, 0x6e2d        # u8: cursor memory has this member's command / restore it
B_DELAY = 0x6e30                            # input dead frames
B_SWITCH = 0x6e34                           # u8: the menu may pass to the next waiting member
B_AUTO = 0x6e35                             # u8: Auto-battle
B_LISTS, B_MOVE_L, B_MOVE_R, B_WIDGETS = 0x6e50, 0x6e58, 0x6e60, 0x6e70
B_TOUCH_DOWN, B_TOUCH_DRAG, B_TOUCH_UP = 0x6e78, 0x6e79, 0x6e7a
B_CMD_N, B_CMDS, B_CMD_ON = 0x6e80, 0x6e84, 0x6f84
B_COLS, B_LIST_N, B_LIST, B_LIST_ON = 0x6fc4, 0x6fc8, 0x6fcc, 0x79cc
B_TGT_ON, B_TGT_CLASS, B_TGT_MODE, B_TGT_MODE0 = 0x7c4c, 0x7c50, 0x7c54, 0x7c58
B_TGT_ID, B_TGT_ACTOR, B_TGT_SETTLE = 0x7c5c, 0x7c60, 0x7c68
B_FRAME = 0x7dbc                            # battle-scene frame counter
B_START = 0x7de8                            # bit2: back attack (the layout is mirrored)
B_CONTROL = 0x7dec
B_ENEMY_TURNS = 0x7e80
B_MQ_HEAD, B_MQ_TAIL, B_MQ, B_MQ_TMP = 0x7fe8, 0x7fec, 0x7ff0, 0x80c8
MQ_LEN = 13

# ------------------------------------------------------------- BTLACT ---
A_PRESENT, A_SLOT, A_MEMBER, A_ID, A_SIDE = 0x0, 0x4, 0x8, 0x10, 0x14
A_MP = 0x38
A_STATUS, A_STATE, A_RESULT, A_ACT = 0xb4, 0xb8, 0xbc, 0xc0
A_STOP = 0x1b0
A_MENU_N, A_MENU, A_MENU_ON = 0x2b0, 0x2b4, 0x3b4
A_REC = 0x474                               # the menu record, 0x60 bytes
A_DEPTH, A_PICK, A_HAND, A_TMODE, A_TPTR, A_TID, A_KIND = 0x478, 0x47c, 0x48c, 0x490, 0x4a0, 0x4c0, 0x4d0
A_WAIT, A_SONG = 0x638, 0x500
A_X, A_Y, A_OBJ = 0x63c, 0x640, 0x648

# ------------------------------------------------------ MEMBER_STATUS ---
M_CHARA, M_HAND = 0x30, 0x33
M_LAST_CMD, M_LAST_KIND, M_LAST_N = 0x494, 0x498, 0x49c
M_LAST_PICK, M_LAST_HAND, M_LAST_MODE, M_LAST_SLOT, M_LAST_ID = 0x4a0, 0x4a8, 0x4ac, 0x4b4, 0x4bc
M_CASTABLE = 0x2b4

# ----------------------------------------------------------- GameClass ---
G_CURSOR_MEMORY = 0x1a158                   # config: 1 = remember the cursor
G_LIST_STYLE = 0x169d0                      # copied into the spell list (+0x18)
G_MKLIST_N, G_MKLIST = 0x17654, 0x1766c     # MakeListToCommand's output
G_KEYS = 0x185c0                            # i64 sort keys (QuickSort)
G_BAG_PTR = 0x25338                         # *(GC+0x25338): the bag's counts by item id

# ------------------------------------------------- list control / widget ---
L_ID, L_STYLE, L_ROWS, L_COLS, L_FLAGS_AC, L_FONT = 0x8, 0x18, 0xa4, 0xa8, 0xac, 0xb4
L_HEAD, L_HEAD_ID, L_COUNT, L_ITEMS, L_SEL, L_ALT = 0xb8, 0xbc, 0xc0, 0xc8, 0xf8, 0xe8
W_BUSY, W_EVENT, W_EVENT_ID, W_EVENT_INDEX = 0x18, 0x40, 0x44, 0x48
T_FLICK, T_FLICK_FRAMES, T_UP, T_PENDING = 0x6, 0x8, 0x10, 0x14

# ------------------------------------------------------------- inputs ---
K_BACK = 0x400000
K_SWITCH = 0x82
K_LEFT, K_RIGHT, K_UP, K_DOWN = 0x10010, 0x40040, 0x20004, 0x80100
EV_BACK, EV_SWITCH, EV_CMD, EV_SKILL, EV_TARGET = 2, 7, 3, 4, 5
BTN_ENEMIES, BTN_ALL_ENEMIES, BTN_ALLIES, BTN_ALL_ALLIES = -5, -4, -3, -2
TGT_EVERYONE, TGT_ALL_ENEMIES, TGT_ALL_ALLIES = -6, -4, -2
RECT_SCREEN = 10000
MSG_BACK, MSG_ALL, MSG_SWITCH, MSG_EVERYONE = 0x1b8, 0x1c6, 0x1c7, 0x70
MSG_EMPTY, MSG_EQUIP = 0x71, 0x1b
SE_CURSOR, SE_MENU = 1, 9

# target modes (BC+0x7c54; SetAtkTargetBuf's modes)
MODE_ALLY, MODE_ALLIES, MODE_ENEMY, MODE_ENEMIES, MODE_ALL, MODE_SELF, MODE_OTHERS = 0, 1, 4, 5, 8, 9, 11


def _f32(v: float) -> float:
    return struct.unpack('<f', struct.pack('<f', v))[0]


def _fbits(bits: int) -> float:
    return struct.unpack('<f', struct.pack('<I', bits & 0xFFFFFFFF))[0]


def _cvt(v: float, bits: int = 32) -> int:
    """FCVTZS: float → signed int (truncate, saturate, NaN → 0)."""
    if v != v:
        return 0
    hi = (1 << (bits - 1)) - 1
    if v >= hi:
        return hi
    if v <= -hi - 1:
        return -hi - 1
    return int(v)


def _crem(a: int, b: int) -> int:
    return s32(a - cdiv(a, b) * b) if b else a


class Input:
    """One frame of input: key masks (``KeyTrigger`` / ``KeyRepeat``), the touch-panel answers
    (``CalcMoveLength``, ``CalcMovePosition``, ``GetStartPosition``, the rectangle
    ``GetHitStartTouchRectID`` reports) and the answers of the callees the composite routines
    do not run (``SetAutoModeCommand``, the sub-menus, ``SelectTargetExec``)."""

    FIELDS = ('trigger', 'repeat', 'move_len', 'move_x', 'move_y', 'start_x', 'start_y',
              'hit_rect', 'auto', 'sub_ret')

    def __init__(self, trigger=0, repeat=0, move_len=0.0, move_x=0.0, move_y=0.0, start_x=0.0,
                 start_y=0.0, hit_rect=-1, auto=0, sub_ret=0):
        self.trigger, self.repeat = trigger, repeat
        self.move_len, self.move_x, self.move_y = _f32(move_len), _f32(move_x), _f32(move_y)
        self.start_x, self.start_y = _f32(start_x), _f32(start_y)
        self.hit_rect, self.auto, self.sub_ret = hit_rect, auto, sub_ret
        # auto: SetAutoModeCommand's answer; sub_ret: SelectTargetExec's (BattleMenuExec: bit0
        # confirmed, bit1 cancelled — BC+0x7c4c cleared) and SelectItem's (the item list)

    def to_json(self):
        return {k: getattr(self, k) for k in self.FIELDS}

    @classmethod
    def from_json(cls, d):
        return cls(**{k: d[k] for k in cls.FIELDS if k in d})


# =============================================================== world ===
class World(U.UseWorld):
    """The field-use world (GameClass image + item / magic / command tables) + the
    BattleClass image, the sprite objects, the widget layer and one frame of input."""

    def __init__(self, gc=None, magic=None, commands=None, bc=None, objs=None, lists=None,
                 widgets=None, touch=None, items=None, inp=None, party_count=0, list_adj=0,
                 jobs=None, abilities=None):
        super().__init__(gc, jobs, abilities, None, magic, commands)
        self.bc = bytearray(bc) if bc is not None else bytearray(BC_SIZE)
        self.objs = bytearray(objs) if objs is not None else bytearray(OBJ_SIZE * 13)
        self.lists = bytearray(lists) if lists is not None else bytearray(LIST_SIZE * LISTS)
        self.widgets = bytearray(widgets) if widgets is not None else bytearray(WIDGET_SIZE * WIDGETS)
        self.touch = bytearray(touch) if touch is not None else bytearray(TOUCH_SIZE)
        #: the list controls' item arrays: list *i* owns ITEMS_STRIDE bytes at
        #: ITEMS_ADDR + i·ITEMS_STRIDE (u64 count header, then 0x18 per entry)
        self.itemmem = bytearray(items) if items is not None else bytearray(ITEMS_STRIDE * LISTS)
        self.new = bytearray(NEW_SIZE)
        self.new_top = 0
        self.inp = inp or Input()
        self.party_count = party_count
        self.list_adj = list_adj
        self.hooks: List[tuple] = []

    # ------------------------------------------------------------ memory ---
    def _loc(self, a: int, n: int):
        for base, buf in ((BC_ADDR, self.bc), (GC_ADDR, self.gc), (OBJ_ADDR, self.objs),
                          (LIST_ADDR, self.lists), (WIDGET_ADDR, self.widgets),
                          (TOUCH_ADDR, self.touch), (NEW_ADDR, self.new),
                          (ITEMS_ADDR, self.itemmem)):
            if base <= a and a + n <= base + len(buf):
                return buf, a - base
        raise MemoryError(f'model access outside the synthetic image: {a:#x}+{n}')

    def r8(self, a):
        b, o = self._loc(a, 1)
        return b[o]

    def w8(self, a, v):
        b, o = self._loc(a, 1)
        b[o] = v & 0xFF

    def i16(self, a):
        b, o = self._loc(a, 2)
        return struct.unpack_from('<h', b, o)[0]

    def w16(self, a, v):
        b, o = self._loc(a, 2)
        struct.pack_into('<H', b, o, v & 0xFFFF)

    def i32(self, a):
        b, o = self._loc(a, 4)
        return struct.unpack_from('<i', b, o)[0]

    def u32(self, a):
        return self.i32(a) & 0xFFFFFFFF

    def w32(self, a, v):
        b, o = self._loc(a, 4)
        struct.pack_into('<I', b, o, v & 0xFFFFFFFF)

    def f32(self, a):
        b, o = self._loc(a, 4)
        return struct.unpack_from('<f', b, o)[0]

    def wf32(self, a, v):
        b, o = self._loc(a, 4)
        struct.pack_into('<f', b, o, v)

    def u64(self, a):
        b, o = self._loc(a, 8)
        return struct.unpack_from('<Q', b, o)[0]

    def w64(self, a, v):
        b, o = self._loc(a, 8)
        struct.pack_into('<Q', b, o, v & 0xFFFFFFFFFFFFFFFF)

    def fill(self, a, n, v):
        b, o = self._loc(a, n)
        b[o:o + n] = bytes([v & 0xFF]) * n

    # ------------------------------------------------------- BattleClass ---
    def b8(self, off):
        return self.bc[off]

    def set_b8(self, off, v):
        self.bc[off] = v & 0xFF

    def b32(self, off):
        return struct.unpack_from('<i', self.bc, off)[0]

    def set_b32(self, off, v):
        struct.pack_into('<I', self.bc, off, v & 0xFFFFFFFF)

    def b64(self, off):
        return struct.unpack_from('<Q', self.bc, off)[0]

    def set_b64(self, off, v):
        struct.pack_into('<Q', self.bc, off, v & 0xFFFFFFFFFFFFFFFF)

    def menu_actor(self) -> int:
        return self.b64(B_ACTOR)

    def depth(self) -> int:
        return self.i32(self.menu_actor() + A_DEPTH)

    # ---------------------------------------------------------- objects ---
    def hook(self, *a):
        self.hooks.append(tuple(a))

    def obj_ref(self, a: int):
        """How the trace names a widget-layer object."""
        if LIST_ADDR <= a < LIST_ADDR + LIST_SIZE * LISTS and (a - LIST_ADDR) % LIST_SIZE == 0:
            return ['list', (a - LIST_ADDR) // LIST_SIZE]
        if NEW_ADDR <= a < NEW_ADDR + NEW_SIZE:
            return ['new', a - NEW_ADDR]
        return ['?', a & 0xFFFFFFFF]

    def operator_new(self, size: int) -> int:
        a = NEW_ADDR + self.new_top
        self.new_top += (size + 15) & ~15
        return a

    def gc_ptr(self, off: int) -> int:
        return struct.unpack_from('<Q', self.gc, off)[0]

    def bag_count(self, item: int) -> int:
        return self.count(item)


def widx(a: int) -> int:
    return (a - WIDGET_ADDR) // WIDGET_SIZE


def lidx(a: int) -> int:
    return (a - LIST_ADDR) // LIST_SIZE


# ============================================================ helpers ===
def _selectable(w: World, a: int) -> bool:
    """The test every cursor routine repeats: monsters (side 1) not KO / Stone (status low
    byte & 0xc0), party (side 0) not gone / jumping (state & 0x20400); other sides yes."""
    side = w.i32(a + A_SIDE)
    if side == 1:
        return not w.r8(a + A_STATUS) & 0xc0
    if side == 0:
        return not w.u32(a + A_STATE) & 0x20400
    return True


def _listed(w: World, a: int) -> bool:
    """Present, has a sprite object and :func:`_selectable`."""
    return bool(w.r8(a + A_PRESENT)) and w.u64(a + A_OBJ) != 0 and _selectable(w, a)


def get_system_message(w: World, mid: int) -> int:
    """GameClass::GetSystemMessage — the harness answers with the id itself."""
    return mid


def set_message(w: World, item: int, text: int) -> None:
    """JobsMenuListItem::SetMessage (interface): the item's text pointer (+8)."""
    w.w64(item + 8, text)


def list_vreset(w: World, la: int) -> None:
    """The list control's virtual reset (vtable +0x10; interface)."""
    w.hook('ListReset', lidx(la))


ITEMS_MAX = (ITEMS_STRIDE - 8) // ITEM_REC


def list_create(w: World, la: int, n: int) -> None:
    """JobsMenuListControl::Create(n) (interface): a fresh array of *n* items (+0 enabled 0,
    +4 icon −1, +8 text 0, +0x10 / +0x14 −1) at :func:`items_addr`, count +0xc0 = n, array
    pointer +0xc8."""
    i = lidx(la)
    n = s32(n)
    base = ITEMS_STRIDE * i
    w.itemmem[base:base + ITEMS_STRIDE] = bytes(ITEMS_STRIDE)
    struct.pack_into('<q', w.itemmem, base, n)
    for k in range(max(0, min(n, ITEMS_MAX))):
        struct.pack_into('<BxxxiQq', w.itemmem, base + 8 + ITEM_REC * k, 0, -1, 0, -1)
    w.w64(la + L_ITEMS, items_addr(i))
    w.w32(la + L_COUNT, n)
    w.hook('ListCreate', i, n)


def list_release(w: World, la: int) -> None:
    """JobsMenuListControl::Release (interface): the item array pointer +0xc8 = 0."""
    w.w64(la + L_ITEMS, 0)
    w.hook('ListRelease', lidx(la))


def item_at(w: World, la: int, k: int) -> int:
    return w.u64(la + L_ITEMS) + ITEM_REC * k


def item_id(w: World, la: int, k: int) -> int:
    return w.i32(item_at(w, la, k) + 0x10)


def menu_widget(w: World, k: int) -> int:
    return w.b64(B_WIDGETS) + WIDGET_SIZE * k


def list_ctrl(w: World, k: int) -> int:
    return w.b64(B_LISTS) + LIST_SIZE * k


def get_item(w: World, wa: int, item_id_: int) -> int:
    """MenuWidget::GetItem(id) (interface): widget *k*'s list control *k* when that list has
    the id (+8), else 0."""
    la = list_addr(widx(wa))
    return la if w.i32(la + L_ID) == item_id_ else 0


CTOR_FILL = 0x5a                            # what the stubbed constructors leave in a new object


def constructed(w: World, size: int) -> int:
    """``operator new(size)`` + a stubbed constructor: the object is filled with
    :data:`CTOR_FILL`, so every field the caller sets afterwards is visible."""
    a = w.operator_new(size)
    w.fill(a, size, CTOR_FILL)
    return a


def new_button(w: World, kind: int, bid: int, p3: int, text: int, x: int, y: int,
               wd: int, h: int) -> int:
    """``new JobsMenuButton(kind, id, p3, text, x, y, w, h)`` (interface)."""
    a = constructed(w, 0xc0)
    w.hook('Button', w.obj_ref(a), s32(kind), s32(bid), s32(p3), text & 0xFFFFFFFF, s32(x), s32(y),
           s32(wd), s32(h))
    return a


def add_item(w: World, wa: int, obj: int) -> None:
    w.hook('AddItem', widx(wa), w.obj_ref(obj))


def set_first_select_id(w: World, la: int, k: int) -> None:
    """JobsMenuListControl::SetFirstSelectID(k) (runs natively in the oracle): the guard is
    ``k >= 0 || k < count`` — true for every k but a negative one with count ≤ k, i.e. always
    — so the scroll call (vtable +0x70) happens and the selection +0xf8 = k."""
    k = s32(k)
    if k >= 0 or k < w.i32(la + L_COUNT):
        w.hook('ListScroll', lidx(la))
        w.w32(la + L_SEL, k)


def set_view_enable_item_id(w: World, la: int, k: int) -> None:
    """JobsMenuListControl::SetViewEnableItemID (interface: scrolls the view to entry k)."""
    w.hook('SetViewEnableItemID', lidx(la), s32(k))


def reset_select_state(w: World, wa: int) -> None:
    """MenuWidget::ResetSelectState (interface)."""
    w.hook('ResetSelectState', widx(wa))


def se(w: World, n: int) -> None:
    w.hook('SE', n)


# ===================================================== the target list ===
def enemy_cursor_key(w: World, a: int, low: int) -> int:
    """CreateTargetIDList's sort key of a monster: its sprite's left edge (x − w/2, f32) in
    bits 20.., bottom (y + h/2) in bits 8.., *low* = 8 − (slot − 5) in the low byte; x, y =
    BTLACT +0x63c / +0x640 (ints), w, h = the object's +0x64 / +0x68 floats."""
    ob = w.u64(a + A_OBJ)
    left = _cvt(_f32(_f32(float(w.i32(a + A_X))) - _f32(w.f32(ob + 0x64) * 0.5)))
    bottom = _cvt(_f32(_f32(w.f32(ob + 0x68) * 0.5) + _f32(float(w.i32(a + A_Y)))))
    return s32((low | (left << 20) | (bottom << 8)) & 0xFFFFFFFF)


def create_target_id_list(w: World, kind: int, flags: int, who: int = 0) -> List[int]:
    """BattleClass::CreateTargetIDList(out, kind, flags, who) — the target cursor's entries.

    kind 0 / 1: flags bit0 → the listed party slots 0 … party count − 1 in order; bit1 → −2
    (all allies) appended.  kind 4 / 5: flags bit2 → the listed monster slots 5 … 12,
    **right-most first** (sorted ascending by :func:`enemy_cursor_key` with ``QuickSort`` —
    the keys are written to GameClass+0x185c0, the eight words first set to 0x7fffffff — then
    reversed); bit3 → −4 (all enemies) appended.  kind 8 → [−6] (everyone); 9 → [the menu
    actor's slot], else [*who*'s], else none; 11 → [−2]; other kinds → none.  *Listed* = present,
    has a sprite object, and not KO / Stone (monsters) or gone / jumping (party)."""
    out: List[int] = []
    kind = s32(kind)
    if kind in (0, 1):
        if flags & 1 and w.party_count >= 1:
            for i in range(w.party_count):
                if _listed(w, actor_addr(i)):
                    out.append(i)
        if flags >> 1 & 1:
            out.append(TGT_ALL_ALLIES)
    elif kind in (4, 5):
        if flags >> 2 & 1:
            for k in range(8):
                struct.pack_into('<q', w.gc, G_KEYS + 8 * k, 0x7fffffff)
            idx, keys = [], []
            for k in range(8):
                a = actor_addr(5 + k)
                if _listed(w, a):
                    struct.pack_into('<q', w.gc, G_KEYS + 8 * len(idx), enemy_cursor_key(w, a, 8 - k))
                    idx.append(5 + k)
            n = len(idx)
            keys = [struct.unpack_from('<q', w.gc, G_KEYS + 8 * i)[0] for i in range(n)]
            U.quick_sort(keys, idx, 0, n - 1)
            for i in range(n):
                struct.pack_into('<q', w.gc, G_KEYS + 8 * i, keys[i])
            out = idx[::-1]
        if flags >> 3 & 1:
            out.append(TGT_ALL_ENEMIES)
    elif kind == MODE_ALL:
        out = [TGT_EVERYONE]
    elif kind == MODE_SELF:
        if w.menu_actor():
            out = [w.i32(w.menu_actor() + A_SLOT)]
        elif who:
            out = [w.i32(who + A_SLOT)]
    elif kind == MODE_OTHERS:
        out = [TGT_ALL_ALLIES]
    return out


def is_target_mode_enable(w: World, mode: int) -> int:
    """IsTargetModeEnable(mode) (no caller): mode 0 / 1 / 4 / 5 → target-class bit 0 / 1 / 2 /
    3 (BC+0x7c50); any other mode → 1."""
    f = w.u32(BC_ADDR + B_TGT_CLASS)
    return {0: f & 1, 1: f >> 1 & 1, 4: f >> 2 & 1, 5: f >> 3 & 1}.get(s32(mode), 1)


def is_sele_target_enable(w: World, a: int) -> int:
    """IsSeleTargetEnable(actor) (no caller): present, has a sprite, :func:`_selectable`."""
    return int(_listed(w, a))


def set_select_target(w: World, tid: int) -> int:
    """SetSelectTarget(id) — the confirmed entry: BC+0x7c5c = id; −6 → mode 8 (everyone), −4 →
    5 (all enemies), −2 → 11 if the cursor opened in mode 11 (BC+0x7c58: allies but the
    actor) else 1 (all allies); an actor slot 0…12 → BC+0x7c60 = that actor, mode 0 (party
    side) or 4 (any other side); anything else (−1, −3, −5, ≥ 13) leaves the mode.  Returns 1."""
    tid = s32(tid)
    w.set_b32(B_TGT_ID, tid)
    if tid == TGT_EVERYONE:
        mode = MODE_ALL
    elif tid == TGT_ALL_ENEMIES:
        mode = MODE_ENEMIES
    elif tid == TGT_ALL_ALLIES:
        mode = MODE_OTHERS if w.b32(B_TGT_MODE0) == MODE_OTHERS else MODE_ALLIES
    elif 0 <= tid <= 12:
        w.set_b64(B_TGT_ACTOR, actor_addr(tid))
        mode = MODE_ALLY if w.i32(actor_addr(tid) + A_SIDE) == 0 else MODE_ENEMY
    else:
        return 1
    w.set_b32(B_TGT_MODE, mode)
    return 1


def _toggle_list(w: World):
    k = w.depth() + 3
    return list_ctrl(w, k), menu_widget(w, k)


def change_target_one_or_all(w: World) -> None:
    """ChangeTargetOne_or_All — the single / all swap of the target list (a horizontal swipe,
    or the −4 / −2 button).  Only while the touch is pending (touch +0x14) and the selection
    is in 0 … count (**count included**: the entry one past the end is read).  On an "all"
    entry (−2 / −4) the cursor goes back to the remembered single entry (+0xe8, 0 if none);
    on a single entry it remembers it in +0xe8 and moves to the first "all" entry.  A move
    plays SE 1, resets the widget, scrolls to the entry and clears the pending touch."""
    la, wa = _toggle_list(w)
    sel = w.i32(la + L_SEL)
    if not (sel >= 0 and sel <= w.i32(la + L_COUNT)):
        return
    if not w.r8(TOUCH_ADDR + T_PENDING):
        return
    if (item_id(w, la, sel) | 2) == -2:
        alt = w.i32(la + L_ALT)
        new = alt if alt >= 0 else 0
        if sel == new:
            return
    else:
        n = w.i32(la + L_COUNT)
        for k in range(max(0, n)):
            if sel != k and (item_id(w, la, k) | 2) == -2:
                w.w32(la + L_ALT, sel)
                new = k
                break
        else:
            return
    w.w32(la + L_SEL, new)
    se(w, SE_CURSOR)
    reset_select_state(w, wa)
    set_view_enable_item_id(w, la, new)
    w.w8(TOUCH_ADDR + T_PENDING, 0)


# ---------------------------------------------------- keypad (no caller) ---
def move_player_target_cursor(w: World, d: int) -> int:
    """MovePlayerTargetCursor(dir) (no caller; the keypad build's up / down on the party):
    among the other listed party members, the nearest one above (dir 1: smaller BTLACT
    +0x640 y) or below (dir 2), the first found winning ties, closer than 0x180; none → wrap:
    dir 1 the last listed member (from party count − 1 down), dir 2 the first.  The cursor
    actor (BC+0x7c60) moves; returns 1, or 0 when nothing qualifies (other dirs: 0)."""
    d = s32(d)
    cur = w.b64(B_TGT_ACTOR)
    n = w.party_count
    cslot, cy = w.i32(cur + A_SLOT), w.i32(cur + A_Y)
    best, bestd = -1, 0x180
    for i in range(max(0, n)):
        a = actor_addr(i)
        if i == cslot or not _listed(w, a):
            continue
        y = w.i32(a + A_Y)
        if d == 2:
            dist = s32(y - cy)
            ok = dist != 0 and cy <= y
        elif d == 1:
            dist = s32(cy - y)
            ok = dist != 0 and y <= cy
        else:
            ok = False
        if ok and dist < bestd:
            best, bestd = i, dist
    if best < 0:
        if d == 1:
            for i in range(n - 1, -1, -1):
                if cslot + 1 != i + 1 and _listed(w, actor_addr(i)):
                    best = i
                    break
        elif d == 2:
            for i in range(max(0, n)):
                if i != cslot and _listed(w, actor_addr(i)):
                    best = i
                    break
        if best < 0:
            return 0
    w.set_b64(B_TGT_ACTOR, actor_addr(best))
    return 1


def move_enemy_target_cursor(w: World, d: int) -> int:
    """MoveEnemyTargetCursor(dir) (no caller; the keypad build's cursor on the monsters):
    dir 1 up / 2 down / 4 left / 8 right.  Among the other listed monsters (slots 5 … 12)
    strictly on that side of the cursor actor (by BTLACT +0x640 y, +0x63c x), the smallest
    weighted distance dx² + dy² wins (int32 wrap), the across-axis distance doubled (dx·2
    for up / down, dy·2 for left / right), under 0x88000; the first found wins ties.  The
    cursor actor moves; returns 1, else 0 (no wrap)."""
    d = s32(d)
    cur = w.b64(B_TGT_ACTOR)
    cslot, cx, cy = w.i32(cur + A_SLOT), w.i32(cur + A_X), w.i32(cur + A_Y)
    best, bestd = -1, 0x88000
    for k in range(5, 13):
        a = actor_addr(k)
        if cslot == k or not _listed(w, a):
            continue
        x, y = w.i32(a + A_X), w.i32(a + A_Y)
        if d == 1:
            ok = y < cy
        elif d == 2:
            ok = cy < y
        elif d == 4:
            ok = x < cx
        elif d == 8:
            ok = cx < x
        else:
            ok = False
        if not ok:
            continue
        dx = s32(s32(x - cx) << (1 if d in (1, 2) else 0))
        dy = s32(s32(y - cy) << (1 if d in (4, 8) else 0))
        dist = s32(s32(dx * dx) + s32(dy * dy))
        if dist < bestd:
            best, bestd = k, dist
    if best >= 0:
        w.set_b64(B_TGT_ACTOR, actor_addr(best))
    return int(best >= 0)


def get_cursor_move(w: World) -> int:
    """GetCursorMove (no caller; the keypad build's list cursor): left (0x10010) −1, right
    (0x40040) +1, up (0x20004) −columns, down (0x80100) +columns (BC+0x6fc4), each on
    KeyTrigger or KeyRepeat, in that order; a non-zero step plays SE 1."""
    inp = w.inp
    if (inp.trigger | inp.repeat) & K_LEFT:
        v = -1
    elif (inp.trigger | inp.repeat) & K_RIGHT:
        v = 1
    elif (inp.trigger | inp.repeat) & K_UP:
        v = s32(-w.b32(B_COLS))
    elif (inp.trigger | inp.repeat) & K_DOWN:
        v = w.b32(B_COLS)
    else:
        return 0
    if v == 0:
        return 0
    se(w, SE_CURSOR)
    return v


# ===================================================== the target list UI ===
def _button_x(w: World, normal: int, mirrored: int) -> int:
    return mirrored if w.b32(B_START) & 4 else normal


def init_target_cursor(w: World, mode: int) -> int:
    """InitTargetCursor(mode) — (re)build the target list of the current depth (widget / list
    depth + 3): mode → BC+0x7c54 and +0x7c58, the entries of :func:`create_target_id_list`
    (mode, the target class BC+0x7c50): an actor's name (a party member's MEMBER_STATUS,
    a monster's ``GetEnemyData`` name), −2 / −4 "All" (0x1c6), −6 "Everyone" (0x70); each
    entry enabled with its id in +0x10.  An "All" entry of a class that also allows the single
    target (bit0 allies / bit2 enemies) adds a one-or-all button with the entry's id.  Then
    the side-switch button: in an ally mode (< 2) −5 "to the enemies" if the class allows a
    single enemy (bit2), else −4 if it allows all enemies (bit3); in an enemy mode (4 / 5) −3
    "to the allies" (bit0), else −2 (bit1); and the Back button (id 2).  List geometry:
    one column of max(1, n) rows, row height 216 / (s_ListRowCountAdj + 5)."""
    mode = s32(mode)
    w.set_b32(B_TGT_MODE, mode)
    w.set_b32(B_TGT_MODE0, mode)
    flags = w.u32(BC_ADDR + B_TGT_CLASS)
    ids = create_target_id_list(w, mode, flags, 0)
    n = len(ids)
    k = w.depth() + 3
    wa, la = menu_widget(w, k), list_ctrl(w, k)
    w.hook('WidgetFinalize', widx(wa))
    w.hook('WidgetInitialize', widx(wa))
    list_release(w, la)
    list_vreset(w, la)
    list_create(w, la, n)
    w.w32(la + L_STYLE, 1)
    w.w32(la + L_ROWS, max(1, n))
    w.w32(la + L_COLS, 1)
    w.w32(la + L_ID, EV_TARGET)
    w.w32(la + L_FONT, 0xe)
    w.w32(la + 0xd0, 0x43080000)
    w.w64(la + 0x30, 0x435c0000430c0000)
    w.w64(la + 0x28, 0x4258000043f90000)
    adj = s32(w.list_adj + 5)
    rowh = cdiv(0xd8, adj) if adj else 0
    w.w32(la + 0xe0, 0x12)
    w.wf32(la + 0xd8, 68.0)
    fh = _f32(float(rowh))
    w.wf32(la + 0xd4, fh)
    w.wf32(la + 0xdc, _f32(fh * 0.5))
    mirrored = w.b32(B_START) & 4
    for i, tid in enumerate(ids):
        it = item_at(w, la, i)
        if -6 <= tid <= -1:
            m = 1 << (tid + 6)
            if m & 0xa:
                text = get_system_message(w, MSG_SWITCH)
            elif not m & 0x14:
                text = get_system_message(w, MSG_EVERYONE)
            else:
                set_message(w, it, get_system_message(w, MSG_ALL))
                w.w32(it + 0x10, tid)
                w.w8(it, 1)
                if (flags >> (2 if tid == TGT_ALL_ENEMIES else 0)) & 1:
                    b = new_button(w, 0, tid, 0xa1, 0, 0x15e if mirrored else 0x4c, 0xe9, 0x40, 0x28)
                    w.w8(b + 0xb5, 1)
                    w.w32(b + 0xb0, 0xa0)
                    add_item(w, wa, b)
                continue
        else:
            a = actor_addr(tid)
            mid = w.i32(a + A_ID)
            text = member_addr(mid) if w.i32(a + A_SIDE) == 0 else ENAME_BASE + (mid & 0xFFFFFFFF)
        set_message(w, it, text)
        w.w32(it + 0x10, tid)
        w.w8(it, 1)
    add_item(w, wa, la)
    x = 0x1a6 if mirrored else 4
    mode = w.u32(BC_ADDR + B_TGT_MODE)
    bid = None
    if mode < 2:
        bid = BTN_ENEMIES if flags >> 2 & 1 else BTN_ALL_ENEMIES if flags >> 3 & 1 else None
    elif (mode - 4) & 0xFFFFFFFF <= 1:
        bid = BTN_ALLIES if flags & 1 else BTN_ALL_ALLIES if flags >> 1 & 1 else None
    if bid is not None:
        b = new_button(w, 0, bid, 0xa3, 0, x, 0xe9, 0x40, 0x28)
        w.w8(b + 0xb5, 1)
        w.w32(b + 0xb0, 0xa0)
        add_item(w, wa, b)
    b = new_button(w, 3, EV_BACK, 1, get_system_message(w, MSG_BACK), 500, 8, 0x88, 0x28)
    w.w64(b + 0x38, 0x4100000040000000)
    add_item(w, wa, b)
    return 1


def start_select_target(w: World, flags: int) -> None:
    """StartSelectTarget(class) — open the target cursor for target class *flags* (a spell's
    +0x44, an item's spell, a command's +0x1c): BC+0x7c60 = 0, class → BC+0x7c50, BC+0x7c4c =
    1, and the opening mode by the first matching bit: 5 self (the menu actor is the target,
    +0x7c54 = 9), 6 everyone (8), 7 enemies-first (4 if bit2, 5 if bit3, else 0), 0 single ally
    (0), 1 all allies (1), 2 single enemy (4), 3 all enemies (5), 4 allies but the actor (11),
    none → 0.  With the cursor memory on for this command (BC+0x6e2d) and the depth's pick
    equal to the remembered one (member +0x4a0 + 2·depth), the remembered mode (+0x4ac) and
    entry (+0x4bc: first entry with that id, else 0) are restored instead.  BC+0x7c68 = 1."""
    w.set_b64(B_TGT_ACTOR, 0)
    w.set_b32(B_TGT_CLASS, flags)
    w.set_b8(B_TGT_ON, 1)
    if flags >> 5 & 1:
        mode = MODE_SELF
        w.set_b64(B_TGT_ACTOR, w.menu_actor())
        w.set_b32(B_TGT_MODE, MODE_SELF)
    elif flags >> 6 & 1:
        mode = MODE_ALL
    elif flags >> 7 & 1:
        mode = MODE_ENEMY if flags >> 2 & 1 else MODE_ENEMIES if flags >> 3 & 1 else MODE_ALLY
    elif flags & 1:
        mode = MODE_ALLY
    elif flags >> 1 & 1:
        mode = MODE_ALLIES
    elif flags >> 2 & 1:
        mode = MODE_ENEMY
    elif flags >> 3 & 1:
        mode = MODE_ENEMIES
    else:
        mode = MODE_OTHERS if flags >> 4 & 1 else MODE_ALLY
    if w.b8(B_MEM_CMD):
        a = w.menu_actor()
        d = w.i32(a + A_DEPTH)
        m = w.u64(a + A_MEMBER)
        if w.i32(a + A_PICK + 4 * d) == w.i16(m + M_LAST_PICK + 2 * d):
            la = list_ctrl(w, d + 3)
            init_target_cursor(w, w.i16(m + M_LAST_MODE + 2 * d))
            n = w.i32(la + L_COUNT)
            if n > 0:
                want = w.i16(w.u64(w.menu_actor() + A_MEMBER) + M_LAST_ID + 2 * w.depth())
                k = next((i for i in range(n) if item_id(w, la, i) == want), 0)
                set_first_select_id(w, la, k)
            w.set_b32(B_TGT_SETTLE, 1)
            return
    init_target_cursor(w, mode)
    w.set_b32(B_TGT_SETTLE, 1)


# ---------------------------------------------------------- the cursor ---
def _blink(slot: int, frame: int) -> int:
    u = s32(_crem(s32(slot + frame), 3) * 0xff)
    return s32(((u + ((u & 0x8000) >> 15)) * 0x10000) & 0xFFFFFFFF) >> 0x11


def draw_target_cursor(w: World, slot: int, alpha: int) -> None:
    """DrawTargetCursor(slot, alpha) — the hand cursor beside a target sprite.  Nothing for
    alpha 0, a missing actor / sprite, a KO / Stone monster or a gone / jumping party
    member.  A monster with state bit10 points at the object's +0x1c / +0x20 position, x + 8;
    otherwise x = max(6, cx − max(48, w) / 2) + ((slot + frame) / 4) mod 4 (a 4-frame bob;
    cx, w = object +0xb8 / +0xb0, y = +0xbc), monsters + 8.  Mirrored (back attack, BC+0x7de8
    bit2): x = 488 − x, else x − 14; drawn at y − 12 (``GameClass::DrawCursor(x, y, flip,
    alpha)``)."""
    slot, alpha = s32(slot), s32(alpha)
    if alpha == 0:
        return
    a = actor_addr(slot)
    ob = w.u64(a + A_OBJ)
    if not w.r8(a + A_PRESENT) or ob == 0:
        return
    side = w.i32(a + A_SIDE)
    if side == 1 and w.r8(a + A_STATUS) & 0xc0:
        return
    if side == 1 and w.u32(a + A_STATE) >> 10 & 1:
        x, y = _cvt(w.f32(ob + 0x1c)), _cvt(w.f32(ob + 0x20))
        x = s32(x + 8)
    else:
        if side == 0 and w.u32(a + A_STATE) & 0x20400:
            return
        cx = w.f32(ob + 0xb8)
        t = max(0x30, _cvt(w.f32(ob + 0xb0)))
        t = (t + 1 if t < 0 else t) >> 1
        x = max(6, _cvt(_f32(cx - _f32(float(t)))))
        k = s32(w.i32(a + A_SLOT) + w.b32(B_FRAME))
        y = _cvt(w.f32(ob + 0xbc))
        x = s32(_crem(cdiv(k, 4), 4) + x)
        if side == 1:
            x = s32(x + 8)
    flip = 1 if w.b32(B_START) & 4 else 0
    x = s32(0x1e8 - x) if flip else s32(x - 0xe)
    w.hook('DrawCursor', x, s32(y - 0xc), flip, alpha)


def select_target_draw(w: World) -> None:
    """SelectTargetDraw — once the list has settled (BC+0x7c68 < 1): the list widget, then
    the cursors of the highlighted entry: −2 every party member (but the actor in mode 11),
    −4 monster slots 5 … 12, −6 all 13 slots — each with a 3-phase shimmer alpha 0 / 127 / 255
    by (slot + frame) mod 3 — or one actor at alpha 255, which also becomes the cursor actor
    BC+0x7c60 (the draw pass writes it)."""
    if w.b32(B_TGT_SETTLE) >= 1:
        return
    w.hook('WidgetDraw', w.depth() + 3)
    a = w.menu_actor()
    la = list_ctrl(w, w.depth() + 3)
    sel = w.i32(la + L_SEL)
    if sel < 0:
        return
    tid = item_id(w, la, sel)
    frame = w.b32(B_FRAME)
    if tid == TGT_ALL_ALLIES:
        skip_self = w.b32(B_TGT_MODE0) == MODE_OTHERS
        i = 0
        while i < w.party_count:
            if not skip_self or a == 0 or i != w.i32(a + A_SLOT):
                draw_target_cursor(w, i, _blink(i, frame))
            i += 1
            a = w.menu_actor()
    elif tid == TGT_ALL_ENEMIES:
        for s in range(5, 13):
            draw_target_cursor(w, s, _blink(s, frame))
    elif tid == TGT_EVERYONE:
        for s in range(13):
            draw_target_cursor(w, s, _blink(s, frame))
    elif 0 <= tid <= 12:
        w.set_b64(B_TGT_ACTOR, actor_addr(tid))
        draw_target_cursor(w, w.i32(actor_addr(tid) + A_SLOT), 0xff)


def create_target_id_list_call(w: World, out: int, kind: int, flags: int, who: int) -> int:
    """CreateTargetIDList called directly (vectors): *out* → the list is copied to the new-object
    area (:data:`NEW_ADDR`), *who* = an actor slot or −1 (null).  Returns the count."""
    ids = create_target_id_list(w, kind, flags, actor_addr(who) if who >= 0 else 0)
    if out:
        for i, v in enumerate(ids):
            w.w32(NEW_ADDR + 4 * i, v)
    return len(ids)


# ===================================================== SelectTargetExec ===
def _flick_ok(w: World) -> bool:
    """The list-scroll gate of a vertical drag: a pending touch (+0x14), else a flick (+6)
    lasting ≥ 11 frames (+8) on a multiple of 5 frames."""
    if w.r8(TOUCH_ADDR + T_PENDING):
        return True
    if not w.r8(TOUCH_ADDR + T_FLICK):
        return False
    f = w.i32(TOUCH_ADDR + T_FLICK_FRAMES)
    return f >= 0xb and ((f * -0x33333333 + 0xcccccccc) & 0xFFFFFFFF) < 0x33333333


def _confirm_highlighted(w: World, la: int, wa: int) -> int:
    """Lift on the list area: confirm the highlighted entry (0 … count, the count included)."""
    if not w.b8(B_TOUCH_UP):
        return 0
    sel = w.i32(la + L_SEL)
    if sel >= 0 and sel <= w.i32(la + L_COUNT):
        set_select_target(w, item_id(w, la, sel))
        se(w, SE_CURSOR)
        reset_select_state(w, wa)
        return 1
    return 0


def _sprite_order(w: World) -> List[int]:
    """The touchable sprites (slots 0 … 12, :func:`_listed`) sorted by ``QuickSort`` on
    slot + (y + h/2)·100 (object +0x2c / +0x68, fused multiply-add, i64 keys written to
    GameClass+0x185c0): the touch rectangles are registered in this order."""
    idx, keys = [], []
    for s in range(13):
        a = actor_addr(s)
        if not _listed(w, a):
            continue
        ob = w.u64(a + A_OBJ)
        c = _f32(w.f32(ob + 0x2c) + _f32(w.f32(ob + 0x68) * 0.5))
        k = _cvt(_f32(c * 100.0 + float(s)), 64)
        struct.pack_into('<q', w.gc, G_KEYS + 8 * len(idx), k)
        idx.append(s)
    n = len(idx)
    keys = [struct.unpack_from('<q', w.gc, G_KEYS + 8 * i)[0] for i in range(n)]
    U.quick_sort(keys, idx, 0, n - 1)
    for i in range(n):
        struct.pack_into('<q', w.gc, G_KEYS + 8 * i, keys[i])
    return idx


def select_target_exec(w: World) -> int:
    """SelectTargetExec — one frame of the target cursor; returns 1 when a target is confirmed.

    * The list is rebuilt (:func:`init_target_cursor` of the current mode, BC+0x7c68 = 1) when
      the number of targets changed (a monster died, someone was revived …).
    * Back key (0x400000): SE 1, target selection off (BC+0x7c4c = 0).
    * Widget events (+0x40 == 1, by +0x44): 2 Back (as the key); 5 a list entry tapped →
      :func:`set_select_target` (its id), confirmed; −5 / −3 the side-switch buttons →
      :func:`init_target_cursor` (4 / 0); −4 / −2 → :func:`change_target_one_or_all`.
    * A drag (BC+0x6e79, no press / lift): longer than 24 px; mostly horizontal (|dx| > 20)
      → single / all; mostly vertical (|dy| > 20) → the highlight moves one entry (gated by
      :func:`_flick_ok`, clamped to the list).
    * A press / lift (BC+0x6e78 / +0x6e7a) — on the list area (rect 10000) or off every
      rectangle with touch +0x10: a lift confirms the highlighted entry.  On a sprite: with
      an "all" entry highlighted that covers the sprite (−6 any party / monster side, −4 a
      monster, −2 a party member) a lift confirms that "all" entry (BC+0x7c60 = the sprite);
      a sprite that is a list entry: a lift on the highlighted one confirms it, a press on
      another highlights it; else a sprite of the other side switches the list to that side
      when the class allows a single target there (party in an enemy mode with bit0 → mode 0,
      monster in an ally mode with bit2 → mode 4) and highlights it."""
    la = list_ctrl(w, w.depth() + 3)
    n0 = w.i32(la + L_COUNT)
    cnt = len(create_target_id_list(w, w.b32(B_TGT_MODE), w.u32(BC_ADDR + B_TGT_CLASS), 0))
    if n0 != cnt:
        init_target_cursor(w, w.b32(B_TGT_MODE))
        w.set_b32(B_TGT_SETTLE, 1)
        return 0
    if w.inp.trigger & K_BACK:
        se(w, SE_CURSOR)
        w.set_b8(B_TGT_ON, 0)
        return 0
    wa = menu_widget(w, w.depth() + 3)
    w.hook('WidgetUpdate', widx(wa))
    if w.r8(wa + W_BUSY) == 0 and w.i32(wa + W_EVENT) != 1:
        if not w.b8(B_TOUCH_DOWN) and not w.b8(B_TOUCH_UP):
            if not w.b8(B_TOUCH_DRAG):
                return 0
            if not w.inp.move_len > 24.0:
                return 0
            mx, my = w.inp.move_x, w.inp.move_y
            ax, ay = abs(mx), abs(my)
            if 20.0 < ax and ay < ax:
                change_target_one_or_all(w)
                return 0
            if ay <= 20.0 or ay <= ax:
                return 0
            sel = w.i32(la + L_SEL)
            ok = _flick_ok(w)
            step = 1 if 0.0 <= my else -1
            n = w.i32(la + L_COUNT)
            if sel >= 0 and ok and sel < n:
                new = max(0, min(s32(sel + step), s32(n - 1)))
                if sel != new:
                    w.w32(la + L_SEL, new)
                    se(w, SE_CURSOR)
                    reset_select_state(w, wa)
                    set_view_enable_item_id(w, la, new)
                    w.w8(TOUCH_ADDR + T_PENDING, 0)
            return 0
        _sprite_order(w)
        hit = w.inp.hit_rect
        if hit == RECT_SCREEN:
            return _confirm_highlighted(w, la, wa)
        if hit < 0:
            if not w.r8(TOUCH_ADDR + T_UP):
                return 0
            return _confirm_highlighted(w, la, wa)
        sel = w.i32(la + L_SEL)
        if hit < 13 and sel >= 0:
            cur = item_id(w, la, sel)
            side = w.i32(actor_addr(hit) + A_SIDE)
            if ((cur == TGT_EVERYONE and side & 0xFFFFFFFF < 2) or (cur == TGT_ALL_ENEMIES and side == 1)
                    or (cur == TGT_ALL_ALLIES and side == 0)):
                if not w.b8(B_TOUCH_UP):
                    return 0
                w.set_b64(B_TGT_ACTOR, actor_addr(hit))
                se(w, SE_CURSOR)
                reset_select_state(w, wa)
                set_select_target(w, cur)
                return 1
        n = w.i32(la + L_COUNT)
        for k in range(max(0, n)):
            if hit != item_id(w, la, k):
                continue
            if sel == k:
                if w.b8(B_TOUCH_UP):
                    a = actor_addr(hit)
                    w.set_b32(B_TGT_MODE, MODE_ENEMY if w.i32(a + A_SIDE) != 0 else MODE_ALLY)
                    w.set_b64(B_TGT_ACTOR, a)
                    se(w, SE_CURSOR)
                    reset_select_state(w, wa)
                    set_select_target(w, item_id(w, la, k))
                    return 1
            elif w.b8(B_TOUCH_DOWN):
                w.w32(la + L_SEL, k)
                se(w, SE_CURSOR)
                w.w8(TOUCH_ADDR + T_PENDING, 0)
                set_view_enable_item_id(w, la, k)
                return 0
            break
        mode, flags = w.u32(BC_ADDR + B_TGT_MODE), w.u32(BC_ADDR + B_TGT_CLASS)
        side = w.i32(actor_addr(hit) + A_SIDE)
        new = None
        if (mode - 4) & 0xFFFFFFFF < 2:
            if side == 0 and flags & 1:
                new = MODE_ALLY
        elif mode < 2 and side == 1 and flags >> 2 & 1:
            new = MODE_ENEMY
        if new is not None:
            ids = create_target_id_list(w, new, flags, 0)
            found = False
            for tid in ids:
                if found:
                    break
                if hit == tid:
                    init_target_cursor(w, new)
                    n = w.i32(la + L_COUNT)
                    for k in range(max(0, n)):
                        if hit == item_id(w, la, k):
                            set_first_select_id(w, la, k)
                            found = True
                            break
                    w.w8(TOUCH_ADDR + T_PENDING, 0)
        return 0
    if w.r8(wa + W_BUSY) != 0 and w.i32(wa + W_EVENT) != 1:
        return 0
    ev = w.i32(wa + W_EVENT_ID)
    ret = 0
    if ev == EV_BACK:
        se(w, SE_CURSOR)
        w.set_b8(B_TGT_ON, 0)
    elif ev == EV_TARGET:
        set_select_target(w, item_id(w, la, w.i32(wa + W_EVENT_INDEX)))
        ret = 1
    elif ev in (BTN_ENEMIES, BTN_ALLIES):
        init_target_cursor(w, MODE_ENEMY if ev == BTN_ENEMIES else MODE_ALLY)
        w.set_b32(B_TGT_SETTLE, 1)
    elif ev in (BTN_ALL_ENEMIES, BTN_ALL_ALLIES):
        change_target_one_or_all(w)
    reset_select_state(w, wa)
    return ret


# ============================================================ the lists ===
CMD_NAME, C_TARGET, C_MODE, C_CATS, C_FLAGS = 0x0, 0x1c, 0x1e, 0x20, 0x24
I_TYPE, I_TARGET, I_MAGIC_A, I_MAGIC_B = 0x10, 0x1f, 0x22, 0x24
G_CAT, G_COST_TYPE, G_COST, G_USE, G_TARGET = 0x10, 0x18, 0x19, 0x20, 0x44


def cmd_addr(w: World, cid: int) -> int:
    """GetCommandAbilityData(id) — no bounds check (the model's table is ``World.commands``)."""
    return s32(cid) * U.CMD_SIZE


def cmd16(w: World, cid: int, off: int) -> int:
    return struct.unpack_from('<H', w.commands, cmd_addr(w, cid) + off)[0]


def cmd8(w: World, cid: int, off: int) -> int:
    return w.commands[cmd_addr(w, cid) + off]


def item_rec(iid: int) -> Optional[int]:
    """GetItemData(id): ids 0 … 0x27f, else a debug print and null."""
    return ITEMS + ITEM_SIZE * iid if 0 <= iid <= 0x27f else None


def is_use_magic(w: World, chara: int, sid: int) -> int:
    """GameClass::IsUseMagic(chara, spell): MEMBER_STATUS[chara] +0x2b4 bit *spell*."""
    i = (sid + 7 if sid < 0 else sid) >> 3
    return w.gc[MEMBER_BASE + MEMBER_SIZE * chara + M_CASTABLE + i] >> (sid & 7) & 1


def magic_use_lost_value(w: World, a: int, sid: int) -> int:
    """BattleClass::GetMagicUseLostValue (``ffd.battle.action.get_magic_use_lost_value`` on the
    image): cost types 1 / 2 cost byte +0x19, scaled for a party member by its +0x190 / +0x154
    (and +0x194 for categories 1 / 2) percentages; other cost types 0."""
    g = w.mgc(sid)
    if not (w.magic[g + G_COST_TYPE] - 1) & 0xFF < 2:
        return 0
    base = w.magic[g + G_COST]
    v = base
    party = w.r8(a + A_PRESENT) and w.i32(a + A_SIDE) == 0
    m = w.u64(a + A_MEMBER)
    if party:
        pct = min(200, max(0, s32(w.i32(m + 0x190) + 100)))
        v = max(0, cdiv(s32(pct * base), 100))
        pct = min(100, max(0, s32(100 - w.i32(m + 0x154))))
        v = max(0, cdiv(s32(pct * v), 100))
    if base != 0:
        v = max(1, v)
    if (w.magic[g + G_CAT] - 1) & 0xFF < 2 and party:
        pct = min(200, max(0, s32(w.i32(m + 0x194) + 100)))
        v = max(0, cdiv(s32(pct * v), 100))
    return v


def is_item_select_for_command(w: World, cid: int, iid: int, strict: int) -> int:
    """GameClass::IsItemSelectForCommand(command, item, strict) (``ffd.battle.auto``)."""
    f = cmd16(w, cid, C_MODE)
    o = ITEMS + ITEM_SIZE * iid
    g = struct.unpack_from('<H', w.gc, o + 0x20)[0]
    ok = int(bool(f >> 8 & 1 and g >> 2 & 1 and not (strict & 1 and 0xffffffe8 < ((w.gc[o + I_TYPE] - 0x18) & 0xFFFFFFFF))))
    if f >> 10 & 1:
        ok |= (g & 0x40) >> 6
    if f >> 11 & 1:
        ok |= (g & 0x80) >> 7
    if f >> 12 & 1:
        ok |= (g & 0x100) >> 8
    return ok


def _magic_sealed_ok(w: World, a: int, sid: int) -> bool:
    """The spell list's Silence / Toad test: castable when (category > 16 and not Toad) or
    ((not Silence or the spell lacks +0x20 bit5) and (not Toad or it has bit6))."""
    g = w.mgc(sid)
    st = w.u32(a + A_STATUS)
    cat, use = w.magic[g + G_CAT], w.magic[g + G_USE]
    return bool((cat > 0x10 and not st >> 5 & 1)
                or ((not st >> 3 & 1 or not use >> 5 & 1) and (not st >> 5 & 1 or use >> 6 & 1)))


def _free_text(w: World, it: int) -> None:
    if w.u64(it + 8):
        w.hook('Free')
        w.w64(it + 8, 0)


def _item_entry(w: World, it: int, iid: int, on: int) -> bool:
    """An item row: name, id (+0x10), enabled (+0), count (+0x14), icon (+4) 0x3a + 2·type
    (+1 when disabled) for types < 0x18.  False when GetItemData fails (the caller stops)."""
    rec = item_rec(iid)
    if rec is None:
        w.hook('print', 'GetItemData', iid)
        return False
    set_message(w, it, struct.unpack_from('<Q', w.gc, rec)[0])
    w.w32(it + 0x10, iid)
    t = w.gc[rec + I_TYPE]
    w.w8(it, on)
    w.w32(it + 0x14, w.bag_count(iid))
    if t < 0x18:
        w.w32(it + 4, 0x3a + 2 * t + (0 if on else 1))
    return True


def check_battle_menu_skill(w: World) -> None:
    """CheckBattleMenuSkill — which entries of the open list (BC+0x6fcc, count BC+0x6fc8) are
    enabled (BC+0x79cc), then the list rows.

    Items (state 3): in the bag.  Equipment change (4 / 5): in the bag and
    ``MenuClass::IsEquip`` (part 0 for state 4, 1 for 5, battle rules) — or the empty entry 0.
    Spells (any other state): castable by the member (``IsUseMagic`` of member +0x30 — skipped
    while act bit30, a Memorandom pick), passing :func:`_magic_sealed_ok`, and affordable: MP
    cost types 1 / 2 need :func:`magic_use_lost_value` ≤ the actor's MP, type 0 is free, other
    types never.  Rows: equipment change → list 5 (0 = "Remove" 0x71); items → list depth + 1
    (with a header row "Equip" 0x1b of id +0xbc when +0xb8); spells → list depth + 1 (icon
    0x68 + 2·category for categories 1–3, +1 when disabled)."""
    n = w.b32(B_LIST_N)
    st = w.b32(B_STATE)
    if n > 0:
        w.bc[B_LIST_ON:B_LIST_ON + n] = bytes(min(n, BC_SIZE - B_LIST_ON))
        if (st - 3) & 0xFFFFFFFF < 3:
            for i in range(n):
                iid = w.b32(B_LIST + 4 * i)
                if iid < 1:
                    if st != 3 and iid == 0:
                        w.set_b8(B_LIST_ON + i, 1)
                    continue
                cnt = w.bag_count(iid)
                if st == 3:
                    if cnt > 0:
                        w.set_b8(B_LIST_ON + i, 1)
                elif cnt > 0:
                    a = w.menu_actor()
                    from ..menus import equip as E
                    if E.is_equip(w, iid, int(st != 4), w.i32(a + A_ID), True) & 1:
                        w.set_b8(B_LIST_ON + i, 1)
        else:
            for i in range(n):
                sid = w.b32(B_LIST + 4 * i)
                if sid < 1:
                    continue
                a = w.menu_actor()
                if not w.u32(a + A_ACT) >> 30 & 1:
                    chara = struct.unpack('<b', bytes([w.r8(w.u64(a + A_MEMBER) + M_CHARA)]))[0]
                    if not is_use_magic(w, chara, sid):
                        continue
                if _magic_sealed_ok(w, a, sid):
                    cost = magic_use_lost_value(w, a, sid)
                    ct = w.magic[w.mgc(sid) + G_COST_TYPE]
                    if (ct - 1) & 0xFF < 2:
                        if cost <= w.i32(a + A_MP):
                            w.set_b8(B_LIST_ON + i, 1)
                    elif ct == 0:
                        w.set_b8(B_LIST_ON + i, 1)
    st = w.b32(B_STATE)
    if (st - 4) & 0xFFFFFFFF < 2:
        la = list_ctrl(w, 5)
        i = 0
        while i < w.i32(la + L_COUNT):
            it = item_at(w, la, i)
            w.w32(it + 4, -1)
            w.w64(it + 0x10, 0xFFFFFFFFFFFFFFFF)
            iid = w.b32(B_LIST + 4 * i)
            w.w8(it, 0)
            if iid < 1:
                if iid == 0:
                    set_message(w, it, get_system_message(w, MSG_EMPTY))
                    w.w8(it, 1)
                else:
                    _free_text(w, it)
            elif not _item_entry(w, it, iid, w.b8(B_LIST_ON + i)):
                return
            i += 1
    elif st == 3:
        la = list_ctrl(w, w.depth() + 1)
        i = 0
        while i < w.i32(la + L_COUNT):
            it = item_at(w, la, i)
            head = w.r8(la + L_HEAD)
            w.w32(it + 4, -1)
            w.w8(it, 0)
            w.w64(it + 0x10, 0xFFFFFFFFFFFFFFFF)
            cols = w.i32(la + L_COLS)
            if not head or cols <= i:
                off = cols if head else 0
                iid = w.b32(B_LIST + 4 * (i - off))
                if iid < 1:
                    _free_text(w, it)
                elif not _item_entry(w, it, iid, w.b8(B_LIST_ON + i - off)):
                    return
            else:
                set_message(w, it, get_system_message(w, MSG_EQUIP))
                w.w8(it, 1)
                w.w32(it + 0x10, w.i32(la + L_HEAD_ID))
                w.w32(it + 0x14, -1)
            i += 1
    elif st == 2 and w.b32(B_LIST_N) > 0:
        i = 0
        while i < w.b32(B_LIST_N):
            la = list_ctrl(w, w.depth() + 1)
            it = item_at(w, la, i)
            w.w32(it + 4, -1)
            w.w64(it + 0x10, 0xFFFFFFFFFFFFFFFF)
            sid = w.b32(B_LIST + 4 * i)
            w.w8(it, 0)
            if sid < 1:
                _free_text(w, it)
            else:
                g = w.mgc(sid)
                set_message(w, it, struct.unpack_from('<Q', w.magic, g)[0])
                cat = w.magic[g + G_CAT]
                on = w.b8(B_LIST_ON + i)
                w.w8(it, on)
                w.w32(it + 0x10, sid)
                if (cat - 1) & 0xFF < 3:
                    w.w32(it + 4, 0x68 + 2 * cat + (0 if on else 1))
            i += 1


def _new_scrollbar(w: World, la: int, length: int, h: int) -> int:
    """``new JobsMenuScrollBar(list, length, h, 0x25a, 0x40, 0x1a, 200)`` (interface; the
    harness gives it a vtable at :data:`SCROLL_VT` so its +0x58 update can be recorded)."""
    a = constructed(w, 0xc0)
    w.w64(a, SCROLL_VT)
    w.hook('ScrollBar', w.obj_ref(a), w.obj_ref(la), s32(length), s32(h), 0x25a, 0x40, 0x1a, 200)
    return a


SCROLL_VT = LIST_VT + 0x100


def start_battle_menu_skill(w: World, build: int, keep: int) -> None:
    """StartBattleMenuSkill(build, keep) — open the picked command's sub-list (spells, or the
    items of an item command).

    Columns: 3 when the command's +0x1e bit2, else 2 (BC+0x6fc4).  With *build*: the list
    buffers reset (BC+0x6fc8.. = −1, enabled = 0), BC+0x6e14 = command +0x1e,
    ``MakeListToCommand(member, command, 0, act bit30)`` (its output GameClass+0x17654 /
    +0x1766c), copied without the **all-empty rows** (a row start whose own and next two
    entries are 0 — the next two even with 2 columns — unless it is the last row), the count
    rounded as ((n mod c) + n / c)·c (n ≥ c; **5 entries of 3 columns → 9, 8 → 12**), the list
    depth + 1 created with one more row when the command lists items and its +0x1e bit1 (the
    "Equip" header row −2), a scroll bar and the Back button.  An item command (+0x20 bit0)
    goes to state 3 (the header row per +0x1e bit1), else state 2.  Then
    :func:`check_battle_menu_skill`; with *build*, the cursor memory on and not *keep*: the
    remembered pick (member +0x4a0 + 2·depth) is highlighted — or, for an item command whose
    remembered pick came from a hand (+0x4a8 + depth), the equipment-change list of that hand
    opens (``StartBattleMenuEquipChange(hand, 0)``, hand 0 when it is the +0x4e item, 1 when
    +0x50, else 0)."""
    cid = w.b32(B_CMD)
    mode16 = cmd16(w, cid, C_MODE)
    cols = 3 if mode16 & 4 else 2
    w.set_b32(B_COLS, cols)
    sb = 0
    from_item = 0
    if not build & 1:
        if w.b32(B_STATE) == 3:
            from_item = _item_state(w, build)
        else:
            w.set_b32(B_STATE, 2)
    else:
        a = w.menu_actor()
        mid = w.i32(a + A_ID)
        w.bc[B_LIST_N:B_LIST_N + 0xa04] = b'\xff' * 0xa04
        w.bc[B_LIST_ON:B_LIST_ON + 0x280] = bytes(0x280)
        mode = struct.unpack('<h', struct.pack('<H', mode16))[0]
        w.set_b32(B_CMD_MODE, mode)
        cats = struct.unpack_from('<I', w.commands, cmd_addr(w, cid) + C_CATS)[0]
        memo = w.u32(a + A_ACT) >> 30 & 1
        hdr = cats & ((mode & 2) >> 1)
        w.hook('MakeListToCommand', mid, cid, 0, memo)
        total = struct.unpack_from('<i', w.gc, G_MKLIST_N)[0]
        k = 0
        i = 0
        while i < total:
            c = w.b32(B_COLS)
            e = lambda j: struct.unpack_from('<i', w.gc, G_MKLIST + 4 * j)[0]   # noqa: E731
            if c + i < total:
                q = cdiv(i, c) if c else 0
                if i == q * c and e(i) == 0 and e(i + 1) == 0 and e(i + 2) == 0:
                    i = c + i
                    continue
            w.set_b32(B_LIST + 4 * k, e(i))
            k += 1
            total = struct.unpack_from('<i', w.gc, G_MKLIST_N)[0]
            i += 1
        c = w.b32(B_COLS)
        m = max(c, k)
        q = cdiv(m, c) if c else 0
        m2 = s32(((m - q * c) + q) * c)
        size = s32(m2 + (c if hdr else 0))
        w.set_b32(B_LIST_N, m2)
        d1 = w.depth() + 1
        wa, la = menu_widget(w, d1), list_ctrl(w, d1)
        w.hook('WidgetFinalize', widx(wa))
        w.hook('WidgetInitialize', widx(wa))
        list_vreset(w, la)
        list_create(w, la, size)
        w.w32(la + L_ID, EV_SKILL)
        w.w32(la + L_STYLE, struct.unpack_from('<i', w.gc, G_LIST_STYLE)[0])
        cols = w.b32(B_COLS)
        w.w32(la + L_FLAGS_AC, 2)
        t1 = cdiv(0x24c, cols) if cols else 0
        t2 = cdiv(size, cols) if cols else 0
        w.w64(la + 0x30, 0x4358000044140000)
        w.w64(la + 0x28, 0x4260000000000000)
        w.w32(la + L_COLS, cols)
        w.wf32(la + 0xd0, _f32(float(t1)))
        w.w32(la + L_ROWS, t2)
        w.w8(la + 0xb0, 0)
        adj = s32(w.list_adj + 5)
        rowh = cdiv(0xd4, adj) if adj else 0
        w.w32(la + 0xe0, 0x11)
        fh = _f32(float(rowh))
        w.wf32(la + 0xd8, 31.0)
        w.wf32(la + 0xd4, fh)
        w.wf32(la + 0xdc, _f32(fh * 0.5))
        if hdr == 0:
            w.w8(la + L_HEAD, 0)
            w.w32(la + L_HEAD_ID, 0)
        else:
            w.w8(la + L_HEAD, 1)
            w.w32(la + L_HEAD_ID, -2)
            w.hook('ListScroll', lidx(la))
            w.w32(la + L_SEL, w.i32(la + L_COLS))
        add_item(w, wa, la)
        rh = w.f32(la + 0xd4)
        rows = w.i32(la + L_ROWS)
        h = _cvt(_f32(rh * _f32(216.0 / rh))) if rh else 0
        ln = max(0, _cvt(_f32(float(_f32(float(rows))) * rh + 4.0)))
        sb = _new_scrollbar(w, la, ln, h)
        w.w8(sb + 0x15, 0)
        add_item(w, wa, sb)
        b = new_button(w, 3, EV_BACK, 1, get_system_message(w, MSG_BACK), 500, 8, 0x88, 0x28)
        w.w8(b + 0x15, 0)
        w.w64(b + 0x38, 0x4100000040000000)
        add_item(w, wa, b)
        w.w64(wa + 8, la)
        if cats & 1:
            from_item = _item_state(w, build)
        else:
            w.set_b32(B_STATE, 2)
    check_battle_menu_skill(w)
    if build & 1 and w.b8(B_MEM_CMD) and not keep & 1:
        a = w.menu_actor()
        d = w.i32(a + A_DEPTH)
        m = w.u64(a + A_MEMBER)
        want = w.i16(m + M_LAST_PICK + 2 * d)
        if w.r8(m + M_LAST_HAND + d) == 0 or not from_item & 1:
            la = list_ctrl(w, d + 1)
            n = w.i32(la + L_COUNT)
            for k in range(max(0, n)):
                if item_id(w, la, k) == want:
                    set_first_select_id(w, la, k)
                    w.hook('WidgetUpdate', d + 1)
                    break
        else:
            hand = 0 if w.i16(m + 0x4e) == want else int(w.i16(m + 0x50) == want)
            w.hook('StartBattleMenuEquipChange', hand, 0)
    if sb:
        w.hook('ScrollUpdate', w.obj_ref(sb))


def _item_state(w: World, build: int) -> int:
    w.set_b32(B_STATE, 3)
    la = list_ctrl(w, w.depth() + 1)
    if not w.b32(B_CMD_MODE) >> 1 & 1:
        w.w8(la + L_HEAD, 0)
        w.w32(la + L_HEAD_ID, 0)
    else:
        w.w8(la + L_HEAD, 1)
        w.w32(la + L_HEAD_ID, -2)
    return build


def select_item(w: World, iid: int, keep: int) -> int:
    """SelectItem(actor, item, keep) — an item picked from the battle Item list (or an item
    command's list): refused (0) for id < 1 or when ``IsItemSelectForCommand`` says no.  The
    play kind (actor +0x4d0): command +0x24 bit8 → 3 (the item casts spell +0x22), bit9 → 4
    (spell +0x24), else 2 (the item itself, target class item +0x1f); a spell's class is its
    +0x44.  The pick is recorded (+0x47c + 4·depth).  Target class: the command's own +0x1c
    when its +0x24 bit3; a class 0 ends the menu at once (``EndBattleMenu(1)``) unless *keep*,
    which uses class 5 instead; then ``StartSelectTarget(class)``.  Returns 1."""
    cid = w.b32(B_CMD)
    iid = s32(iid)
    if iid < 1:
        return 0
    rec = item_rec(iid)
    if rec is None:
        w.hook('print', 'GetItemData', iid)
        return 0
    if not is_item_select_for_command(w, cid, iid, 0) & 1:
        return 0
    flags = cmd16(w, cid, C_FLAGS)
    a = w.menu_actor()
    if not flags >> 8 & 1:
        if flags >> 9 & 1:
            w.w32(a + A_KIND, 4)
            tcls = w.magic[w.mgc(struct.unpack_from('<H', w.gc, rec + I_MAGIC_B)[0]) + G_TARGET]
        else:
            tcls = w.gc[rec + I_TARGET]
            w.w32(a + A_KIND, 2)
    else:
        w.w32(a + A_KIND, 3)
        tcls = w.magic[w.mgc(struct.unpack_from('<H', w.gc, rec + I_MAGIC_A)[0]) + G_TARGET]
    w.w32(a + A_PICK + 4 * w.i32(a + A_DEPTH), iid)
    if not cmd8(w, cid, C_FLAGS) >> 3 & 1:
        if tcls == 0:
            if not keep & 1:
                w.hook('EndBattleMenu', 1)
                return 1
            w.hook('StartSelectTarget', 5)
            return 1
    else:
        tcls = cmd8(w, cid, C_TARGET)
    w.hook('StartSelectTarget', tcls)
    return 1


def is_small_font_use_language(w: World) -> int:
    lang = struct.unpack_from('<I', w.gc, 0xc)[0]
    return int(lang < 9) & (6 >> (lang & 31))


def set_btl_player_command(w: World) -> None:
    """SetBtlPlayerCommand — the command list (list / widget 0) while a menu is open: one row
    per command of BC+0x6e84 (count BC+0x6e80) with its name, the member-name button (id 7:
    pass the menu on), and the two member-switch arrows (``JobsMenuMoveButton`` 0 at 0x1f6 /
    1 at 0x27a, kept in BC+0x6e58 / +0x6e60, both hidden: +0x14 / +0xd = 0)."""
    if not w.b8(B_MENU_ON) or not w.menu_actor():
        return
    wa, la = menu_widget(w, 0), list_ctrl(w, 0)
    w.hook('WidgetFinalize', widx(wa))
    w.hook('WidgetInitialize', widx(wa))
    list_vreset(w, la)
    n = w.b32(B_CMD_N)
    list_create(w, la, n)
    w.w32(la + L_ID, EV_CMD)
    adj = s32(w.list_adj + 5)
    rowh = cdiv(0xd8, adj) if adj else 0
    w.w64(la + 0x30, 0x435c0000430c0000)
    w.w64(la + 0x28, 0x4258000043f90000)
    w.w32(la + L_ROWS, w.b32(B_CMD_N))
    w.w32(la + L_COLS, 1)
    w.w32(la + 0xd0, 0x43080000)
    w.wf32(la + 0xd8, 68.0)
    fh = _f32(float(rowh))
    w.w32(la + 0xe0, 0x12)
    w.wf32(la + 0xd4, fh)
    w.wf32(la + 0xdc, _f32(fh * 0.5))
    if is_small_font_use_language(w) & 1:
        w.w32(la + L_FONT, 0xe)
    k = 0
    while k < w.b32(B_CMD_N):
        cid = w.b32(B_CMDS + 4 * k)
        set_message(w, item_at(w, la, k), struct.unpack_from('<Q', w.commands, cmd_addr(w, cid))[0])
        k += 1
    add_item(w, wa, la)
    b = new_button(w, 3, EV_SWITCH, -1, w.u64(w.menu_actor() + A_MEMBER), 500, 8, 0x88, 0x28)
    add_item(w, wa, b)
    m0 = constructed(w, 0xb0)
    w.hook('MoveButton', w.obj_ref(m0), 0, -1, 0x1f6, 0x1c, 0x11)
    m1 = constructed(w, 0xb0)
    w.hook('MoveButton', w.obj_ref(m1), 1, -1, 0x27a, 0x1c, 0x14)
    w.set_b64(B_MOVE_L, m0)
    w.set_b64(B_MOVE_R, m1)
    w.w8(m0 + 0x14, 0)
    w.w8(m0 + 0xd, 0)
    add_item(w, wa, m0)
    m1 = w.b64(B_MOVE_R)
    w.w8(m1 + 0x14, 0)
    w.w8(m1 + 0xd, 0)
    add_item(w, wa, m1)


# ========================================================== the menu queue ===
def _slot_of(w: World, a: int) -> int:
    return w.i32(a + A_SLOT)


def add_menu_queue(w: World, a: int) -> None:
    """AddMenuQueue(actor) — a party member (side ≠ 1) waiting for its command joins the ring
    BC+0x7ff0[13] (tail BC+0x7fec) unless an entry with its slot (+4) is already in any of the
    13 cells."""
    if w.i32(a + A_SIDE) == 1:
        return
    if is_menu_queue_setting(w, a):
        return
    t = w.b32(B_MQ_TAIL)
    w.set_b64(B_MQ + 8 * t, a)
    w.set_b32(B_MQ_TAIL, _crem(s32(t + 1), MQ_LEN))


def is_menu_queue_setting(w: World, a: int) -> int:
    """IsMenuQueueSetting(actor): some cell of the ring holds an actor with the same slot."""
    s = _slot_of(w, a)
    for i in range(MQ_LEN):
        p = w.b64(B_MQ + 8 * i)
        if p and w.i32(p + A_SLOT) == s:
            return 1
    return 0


def get_menu_queue(w: World) -> int:
    """GetMenuQueue (no caller; inlined where used): pop the head (0 when empty)."""
    h = w.b32(B_MQ_HEAD)
    if h == w.b32(B_MQ_TAIL):
        return 0
    p = w.b64(B_MQ + 8 * h)
    w.set_b64(B_MQ + 8 * h, 0)
    w.set_b32(B_MQ_HEAD, _crem(s32(h + 1), MQ_LEN))
    return p


def get_top_menu_queue(w: World) -> int:
    """GetTopMenuQueue (no caller): the head without popping it (0 when empty)."""
    h = w.b32(B_MQ_HEAD)
    return 0 if h == w.b32(B_MQ_TAIL) else w.b64(B_MQ + 8 * h)


def reset_menu_queue(w: World, a: int) -> None:
    """ResetMenuQueue(actor) (no caller; BattleMenuMain inlines it): take *a* (by slot) out of
    the ring keeping the others' order — pop up to 13 entries (stopping at the tail or at a
    null cell, which is popped too), keep the others in BC+0x80c8 and append them again with
    :func:`add_menu_queue`."""
    s = _slot_of(w, a)
    kept = []
    tail = w.b32(B_MQ_TAIL)
    h = w.b32(B_MQ_HEAD)
    for _ in range(MQ_LEN):
        if h == tail:
            break
        nh = _crem(s32(h + 1), MQ_LEN)
        p = w.b64(B_MQ + 8 * h)
        w.set_b64(B_MQ + 8 * h, 0)
        w.set_b32(B_MQ_HEAD, nh)
        h = nh
        if p == 0:
            break
        if w.i32(p + A_SLOT) != s:
            w.set_b64(B_MQ_TMP + 8 * len(kept), p)
            kept.append(p)
    for p in kept:
        add_menu_queue(w, p)


def _can_take_menu(w: World, a: int, mask: int) -> bool:
    return (not w.u32(a + A_STATUS) & mask and not w.u32(a + A_STATE) >> 1 & 1
            and w.i32(a + A_STOP) < 1)


def is_act_action_enable(w: World, a: int) -> int:
    """IsActActionEnable(actor) (no caller): not Stone / KO / bits 11–12 (status & 0x18c0),
    not state bit1, no Stop (+0x1b0 < 1)."""
    return int(_can_take_menu(w, a, 0x18c0))


def check_battle_menu_stop(w: World) -> int:
    """CheckBattleMenuStop (no caller): 1 = the open menu must close — not in the battle
    phase (BC+0x6dfc ≠ 2), no menu actor, or the actor can no longer act (status & 0x1ec0:
    Stone, KO, Berserk, Confuse, bits 11–12; state bit1; Stop) or lost its "menu open" mark
    (result bit19)."""
    a = w.menu_actor()
    if w.b32(B_PHASE) == 2 and a and _can_take_menu(w, a, 0x1ec0):
        return int(not w.u32(a + A_RESULT) >> 19 & 1)
    return 1


def reset_menu_select_param(w: World) -> None:
    """ResetMenuSelectParam (no caller; inlined in the Skill / Item back paths): the null test is
    **inverted** — with a menu actor it returns doing nothing; without one it clears fields at
    addresses 0x474 … (a crash on the device).  So backing out of the spell / item list never
    clears the actor's menu record."""
    if w.menu_actor():
        return
    raise MemoryError('ResetMenuSelectParam without a menu actor writes through a null pointer')


def update_menu_command_script(w: World, cid: int) -> None:
    """UpdateMenuCommandScript(cmd, _) (no caller): enable the command (BC+0x6f84 + cmd = 1)."""
    w.set_b8(B_CMD_ON + s32(cid), 1)


# ============================================================ open / close ===
def start_battle_menu(w: World, a: int) -> None:
    """StartBattleMenu(actor) — open the command menu: BC+0x7e80 = 0, frame counters
    BC+0x6e10 / +0x6e14 = 0, menu on (BC+0x6e0d), the actor (BC+0x6e20), input dead for 4
    frames (BC+0x6e30), state 0, the actor's result bit19 ("menu open"); the list buffers
    (BC+0x6fcc… −1 for 0xa00 bytes, enabled 0), the actor's menu record +0x474 … +0x4d3 zeroed.
    A singing actor stops (state bit21: +0x638 = +0x500 = 0, ``ClsWaitEffect``); state bits
    23 / 24 / 28 and act bits 8 / 20 are cleared; unless state & 0x3120000 the wait animation
    is reset (+0x638 = 0, ``SetChrWaitAnim``).  SE 9; the six list controls are reset (vtable +0x10)."""
    w.set_b32(B_ENEMY_TURNS, 0)
    w.set_b64(B_MENU_FRAMES, 0)
    res = w.u32(a + A_RESULT)
    w.set_b8(B_MENU_ON, 1)
    w.set_b64(B_ACTOR, a)
    w.set_b32(B_DELAY, 4)
    w.set_b32(B_STATE, 0)
    w.w32(a + A_RESULT, res | 0x80000)
    w.bc[B_LIST:B_LIST + 0xa00] = b'\xff' * 0xa00
    w.bc[B_LIST_ON:B_LIST_ON + 0x280] = bytes(0x280)
    st = w.u32(a + A_STATE)
    w.fill(a + A_REC, 0x60, 0)
    slot = (a - actor_addr(0)) // ACTOR_SIZE
    if st >> 21 & 1:
        w.w32(a + A_WAIT, 0)
        w.w32(a + A_SONG, 0)
        w.w32(a + A_STATE, st & 0xffdfffff)
        w.hook('ClsWaitEffect', slot)
        st = w.u32(a + A_STATE)
    if st >> 23 & 1:
        st &= 0xff7fffff
        w.w32(a + A_STATE, st)
    act = w.u32(a + A_ACT)
    if act >> 8 & 1:
        act &= 0xfffffeff
        w.w32(a + A_ACT, act)
    if st >> 28 & 1:
        st &= 0xefffffff
        w.w32(a + A_STATE, st)
    if act >> 20 & 1:
        w.w32(a + A_ACT, act & 0xffefffff)
    if st >> 24 & 1:
        st &= 0xfeffffff
        w.w32(a + A_STATE, st)
    if not st & 0x3120000:
        w.w32(a + A_WAIT, 0)            # (not in the decompile: str wzr, [x20, #0x638])
        w.hook('SetChrWaitAnim', slot)
    se(w, SE_MENU)
    for i in range(LISTS):
        list_vreset(w, list_ctrl(w, i))


def end_battle_menu(w: World, commit: int) -> None:
    """EndBattleMenu(commit) — close the menu (only while open and in the battle phase): target
    selection off, menu off, BC+0x6e14 = 0.  *commit*: ``SetCommand(actor, command)`` and, with
    the "remember cursor" option (GameClass+0x1a158 == 1), the member's record for the next
    turn / Auto-battle: +0x494 = −1, +0x498.. = 0, +0x4a0 / +0x4ac / +0x4b4 = −1 (8 bytes
    each), then — unless the pick was a Memorandom one (act bit30) — +0x49c = depth, +0x494 =
    command, +0x498 = play kind (+0x4d0) and per depth k: +0x4a0 + 2k pick, +0x4a8 + k hand
    byte, +0x4ac + 2k target mode, +0x4bc + 2k entry id, +0x4b4 + 2k the target actor's slot
    (when there is one).  Then no menu actor, command −1, BC+0x7dec bits 16–19 cleared, the six
    lists released."""
    if not w.b8(B_MENU_ON) or w.b32(B_PHASE) != 2:
        return
    w.set_b8(B_TGT_ON, 0)
    w.set_b8(B_MENU_ON, 0)
    w.set_b32(B_CMD_MODE, 0)
    if commit & 1:
        a = w.menu_actor()
        w.hook('SetCommand', (a - actor_addr(0)) // ACTOR_SIZE, w.b32(B_CMD))
        if struct.unpack_from('<i', w.gc, G_CURSOR_MEMORY)[0] == 1:
            a = w.menu_actor()
            m = w.u64(a + A_MEMBER)
            w.w16(m + M_LAST_CMD, -1)
            w.w64(m + M_LAST_KIND, 0)
            w.w64(m + M_LAST_PICK, 0xFFFFFFFFFFFFFFFF)
            w.w64(m + M_LAST_MODE, 0xFFFFFFFFFFFFFFFF)
            w.w64(m + M_LAST_SLOT, 0xFFFFFFFFFFFFFFFF)
            if not w.r8(a + 0xc3) >> 6 & 1:
                n = w.i32(a + A_DEPTH)
                w.w32(m + M_LAST_N, n)
                w.w16(m + M_LAST_CMD, w.b32(B_CMD))
                w.w32(m + M_LAST_KIND, w.i32(a + A_KIND))
                for k in range(max(0, n)):
                    w.w16(m + M_LAST_PICK + 2 * k, w.i32(a + A_PICK + 4 * k))
                    w.w8(m + M_LAST_HAND + k, w.r8(a + A_HAND + k))
                    w.w16(m + M_LAST_MODE + 2 * k, w.i32(a + A_TMODE + 4 * k))
                    w.w16(m + M_LAST_ID + 2 * k, w.i32(a + A_TID + 4 * k))
                    t = w.u64(a + A_TPTR + 8 * k)
                    if t:
                        w.w16(m + M_LAST_SLOT + 2 * k, w.i32(t + A_SLOT))
    w.set_b64(B_ACTOR, 0)
    w.set_b32(B_CMD, -1)
    w.set_b32(B_CONTROL, w.u32(BC_ADDR + B_CONTROL) & 0xfff0ffff)
    for i in range(LISTS):
        list_release(w, list_ctrl(w, i))


def _pass_menu_on(w: World, cur: int) -> None:
    """The member-switch tail shared by BattleMenuExec / BattleMenuMain: the next waiting
    member (popped from the ring) gets the menu when it can act and has the "menu open" mark;
    the current one returns to its wait pose when state bit25 (+0x638 = 1, SetChrWaitAnim) and
    goes back into the ring."""
    h = w.b32(B_MQ_HEAD)
    if h != w.b32(B_MQ_TAIL):
        p = w.b64(B_MQ + 8 * h)
        w.set_b64(B_MQ + 8 * h, 0)
        w.set_b32(B_MQ_HEAD, _crem(s32(h + 1), MQ_LEN))
        if p and _can_take_menu(w, p, 0x18c0) and w.u32(p + A_RESULT) >> 19 & 1:
            w.hook('StartBattleMenu', (p - actor_addr(0)) // ACTOR_SIZE)
    if w.u32(cur + A_STATE) >> 25 & 1:
        w.w32(cur + A_WAIT, 1)
        w.hook('SetChrWaitAnim', (cur - actor_addr(0)) // ACTOR_SIZE)
    add_menu_queue(w, cur)


def battle_menu_exec(w: World) -> None:
    """BattleMenuExec — one frame of the open command menu.

    BC+0x6e10 + 1; ``ReserveSoft(0, state > 1)``; the list settle counter (BC+0x7c68) counts
    down; nothing more while the input dead time (BC+0x6e30) runs.  The menu closes
    (``EndBattleMenu(0)``, SE 1) outside the battle phase or when the actor can no longer act
    (:func:`check_battle_menu_stop`'s test).  Auto-battle (``SetAutoModeCommand``) takes the
    frame.  With member switching on (BC+0x6e34) and someone waiting, key 0x82 passes the menu
    on (:func:`_pass_menu_on`).  A command that became disabled (BC+0x6f84 + command) drops
    back to the command list (state 1, target selection off).  Then by state: 0 opening (dead
    time 2, state 1, ``SetBtlPlayerAbility``, ``CheckBattleMenuCommand``,
    :func:`set_btl_player_command`, cursor memory: the member's last command highlighted —
    BC+0x6e2c set when it is still in the list), 1 :func:`battle_menu_main`, 2
    :func:`battle_menu_skill`, 3 :func:`battle_menu_item`, 4 / 5 the equipment change; during
    target selection :func:`select_target_exec`: cancelled back to the spell / item list
    (``StartBattleMenuSkill(0, 0)``) when that is where it came from; confirmed → the depth's
    record (+0x490 mode — 9 / 11 kept from the opening mode —, +0x4a0 target actor, +0x4c0
    entry id), twice for a command with +0x24 bit5, depth + 1; a command with +0x24 bit4
    picks again (``StartSelectCommand(0)``) after its first pick, else ``EndBattleMenu(1)``."""
    sub = int(w.b32(B_STATE) > 1)
    w.set_b32(B_MENU_FRAMES, w.b32(B_MENU_FRAMES) + 1)
    w.hook('ReserveSoft', 0, sub)
    if w.b32(B_TGT_SETTLE) > 0:
        w.set_b32(B_TGT_SETTLE, w.b32(B_TGT_SETTLE) - 1)
    d = w.b32(B_DELAY)
    w.set_b32(B_DELAY, s32(d - 1))
    if s32(d - 1) != 0 and d > 0:
        return
    a = w.menu_actor()
    if (w.b32(B_PHASE) != 2 or not a or not _can_take_menu(w, a, 0x1ec0)
            or not w.u32(a + A_RESULT) >> 19 & 1):
        se(w, SE_CURSOR)
        w.hook('EndBattleMenu', 0)
        return
    w.hook('SetAutoModeCommand', (a - actor_addr(0)) // ACTOR_SIZE)
    if w.inp.auto & 1:
        return
    st = w.b32(B_STATE)
    if w.b8(B_SWITCH) and st > 0:
        if w.inp.trigger & K_SWITCH and w.b32(B_MQ_HEAD) != w.b32(B_MQ_TAIL):
            cur = a
            se(w, SE_CURSOR)
            w.hook('EndBattleMenu', 0)
            _pass_menu_on(w, cur)
            return
        st = w.b32(B_STATE)
    if (st < 2 and w.b8(B_TGT_ON)) or (st >= 2 and (st & 0xFFFFFFFF) < 6):
        if not w.b8(B_CMD_ON + w.b32(B_CMD)):
            se(w, SE_CURSOR)
            w.set_b8(B_TGT_ON, 0)
            w.set_b32(B_STATE, 1)
            w.set_b32(B_CONTROL, w.u32(BC_ADDR + B_CONTROL) & 0xfff0ffff)
    slot = (a - actor_addr(0)) // ACTOR_SIZE
    if not w.b8(B_TGT_ON):
        w.hook('CheckBattleMenuCommand', slot)
        st = w.b32(B_STATE)
        if st == 0:
            w.set_b32(B_DELAY, 2)
            w.set_b32(B_STATE, 1)
            w.hook('SetBtlPlayerAbility', slot)
            w.hook('CheckBattleMenuCommand', slot)
            w.hook('SetBtlPlayerCommand')
            w.w16(BC_ADDR + B_MEM_ON, 0)
            m = w.u64(w.menu_actor() + A_MEMBER)
            last = w.i16(m + M_LAST_CMD)
            if struct.unpack_from('<i', w.gc, G_CURSOR_MEMORY)[0] == 1 and last > 0:
                k = 0
                for i in range(max(0, w.b32(B_CMD_N))):
                    if w.u32(BC_ADDR + B_CMDS + 4 * i) == last & 0xFFFF:
                        w.set_b8(B_MEM_ON, 1)
                        k = i
                        break
                set_first_select_id(w, list_ctrl(w, 0), k)
        elif st == 1:
            w.hook('BattleMenuMain')
        elif st == 2:
            w.hook('BattleMenuSkill')
        elif st == 3:
            w.hook('BattleMenuItem')
        elif st in (4, 5):
            w.hook('BattleMenuEquipChange')
        return
    w.hook('SelectTargetExec')
    if w.inp.sub_ret & 2:                       # (the stub's contract: the cursor was cancelled)
        w.set_b8(B_TGT_ON, 0)
    if not w.inp.sub_ret & 1:
        if not w.b8(B_TGT_ON) and (w.b32(B_STATE) & ~1) == 2:
            w.hook('StartBattleMenuSkill', 0, 0)
        return
    if not w.b8(B_MENU_ON):
        return
    f = cmd16(w, w.b32(B_CMD), C_FLAGS)
    n = 2 if f & 0x20 else 1
    while True:
        mode = w.b32(B_TGT_MODE0)
        if (mode | 2) != 0xb:
            mode = w.b32(B_TGT_MODE)
        a = w.menu_actor()
        n -= 1
        d = w.i32(a + A_DEPTH)
        w.w32(a + A_TMODE + 4 * d, mode)
        w.w64(a + A_TPTR + 8 * d, w.b64(B_TGT_ACTOR))
        a = w.menu_actor()
        w.w32(a + A_TID + 4 * w.i32(a + A_DEPTH), w.b32(B_TGT_ID))
        prev = w.i32(a + A_DEPTH)
        w.w32(a + A_DEPTH, prev + 1)
        if n == 0:
            break
    w.set_b8(B_TGT_ON, 0)
    if f >> 4 & 1 and prev < 1:
        w.hook('StartSelectCommand', 0)
        return
    w.hook('EndBattleMenu', 1)


# ========================================================= input handlers ===
def _flick_gate(w: World) -> Optional[bool]:
    """The drag gate of the menu lists: None = return (no pending touch and no long-enough
    flick), else whether the flick frames are a multiple of 5 (a pending touch: True)."""
    if w.r8(TOUCH_ADDR + T_PENDING):
        return True
    if not w.r8(TOUCH_ADDR + T_FLICK):
        return None
    f = w.i32(TOUCH_ADDR + T_FLICK_FRAMES)
    if f < 0xb:
        return None
    return ((f * -0x33333333 + 0xcccccccc) & 0xFFFFFFFF) < 0x33333333


def _clear_record(w: World, a: int) -> None:
    w.fill(a + A_REC, 0x60, 0)


def _pick_command(w: World, idx: int) -> None:
    """A command picked: the actor's menu record cleared, BC+0x6e28 = the command, cursor
    memory for it (BC+0x6e2d) when the menu opened on the member's last command and this is
    it, then ``StartSelectCommand(0)``."""
    a = w.menu_actor()
    _clear_record(w, a)
    cid = w.b32(B_CMDS + 4 * idx)
    w.set_b8(B_MEM_CMD, 0)
    w.set_b32(B_CMD, cid)
    if w.b8(B_MEM_ON) and cid == w.i16(w.u64(w.menu_actor() + A_MEMBER) + M_LAST_CMD):
        w.set_b8(B_MEM_CMD, 1)
    w.hook('StartSelectCommand', 0)


def _sprite_box_hit(w: World, ob: int, sx: float, sy: float) -> bool:
    """BattleMenuMain's party-sprite box: centre x = (int)(+0xb8 + +0xc4) (mirrored 490 − x),
    width (int)(+0xb0 + 40), height (int)(+0xb4), top = (int)(+0xbc + +0xc8) − h/2; inclusive
    edges (an unordered y compare counts as inside)."""
    bw = _cvt(_f32(w.f32(ob + 0xb0) + 40.0))
    cx = _cvt(_f32(w.f32(ob + 0xb8) + w.f32(ob + 0xc4)))
    h = _cvt(_f32(w.f32(ob + 0xb4) + 0.0))
    if w.b32(B_START) & 4:
        cx = s32(0x1ea - cx)
    x0 = s32(cx - ((bw + 1 if bw < 0 else bw) >> 1))
    y0 = s32(_cvt(_f32(w.f32(ob + 0xbc) + w.f32(ob + 0xc8))) - ((h + 1 if h < 0 else h) >> 1))
    x1 = _f32(float(s32(x0 + bw)))
    y1 = _f32(float(s32(y0 + h)))
    return (_f32(float(x0)) <= sx and not sx > x1 and not sy < _f32(float(y0)) and not sy > y1)


def battle_menu_main(w: World) -> None:
    """BattleMenuMain — the command list (widget / list 0).

    With member switching (BC+0x6e34) and someone waiting, the two switch arrows show when the
    head of the ring can act (move buttons +0xd).  A list tap (event 3) or a lift on the list
    picks the command when enabled (BC+0x6f84; input dead 2 frames either way) —
    :func:`_pick_command` (SE 1 for the lift).  The member button (event 7), a horizontal swipe
    (> 20 px and wider than tall) or a tap on a waiting party member's sprite passes the menu
    on (``EndBattleMenu(0)``; the tapped member is taken out of the ring and gets the menu);
    a vertical swipe moves the highlight (the menu lists' drag gate)."""
    wa = menu_widget(w, 0)
    if w.b8(B_SWITCH) and w.b32(B_MQ_HEAD) != w.b32(B_MQ_TAIL):
        p = w.b64(B_MQ + 8 * w.b32(B_MQ_HEAD))
        ok = 0
        if p and _can_take_menu(w, p, 0x18c0):
            ok = w.u32(p + A_RESULT) >> 19 & 1
        w.w8(w.b64(B_MOVE_L) + 0xd, ok)
        w.w8(w.b64(B_MOVE_R) + 0xd, ok)
    w.hook('WidgetUpdate', 0)
    busy, ev = w.r8(wa + W_BUSY), w.i32(wa + W_EVENT)
    if busy == 0 and ev != 1:
        down, up = w.b8(B_TOUCH_DOWN), w.b8(B_TOUCH_UP)
        if not down and not up:
            if not w.b8(B_TOUCH_DRAG) or not 24.0 < w.inp.move_len:
                return
            la = get_item(w, wa, EV_CMD)
            mx, my = w.inp.move_x, w.inp.move_y
            ax, ay = abs(mx), abs(my)
            ok = _flick_gate(w)
            if ok is None:
                return
            if not la or not ok:
                return
            if ax <= 20.0 or ax <= ay:
                if ay <= 20.0 or ay <= ax:
                    return
                sel = w.i32(la + L_SEL)
                step = 1 if 0.0 <= my else -1
                n = w.i32(la + L_COUNT)
                if sel < 0 or n <= sel:
                    return
                new = max(0, min(s32(sel + step), s32(n - 1)))
                if sel == new:
                    return
                w.w32(la + L_SEL, new)
                se(w, SE_CURSOR)
                reset_select_state(w, wa)
                set_view_enable_item_id(w, la, new)
            else:
                if not w.b8(B_SWITCH) or w.b32(B_MQ_HEAD) == w.b32(B_MQ_TAIL):
                    return
                cur = w.menu_actor()
                se(w, SE_CURSOR)
                w.hook('EndBattleMenu', 0)
                _pass_menu_on(w, cur)
            w.w8(TOUCH_ADDR + T_PENDING, 0)
            return
        if up and w.b8(B_SWITCH) and w.b32(B_MQ_HEAD) != w.b32(B_MQ_TAIL):
            sx, sy = w.inp.start_x, w.inp.start_y
            if w.party_count > 0:
                seen = False
                for slot in range(w.party_count - 1, -1, -1):
                    a = actor_addr(slot)
                    ob = w.u64(a + A_OBJ)
                    if not w.r8(a + A_PRESENT) or not w.r8(ob + 0x8e):
                        continue
                    if not _sprite_box_hit(w, ob, sx, sy):
                        continue
                    if is_menu_queue_setting(w, a) & 1:
                        cur = w.menu_actor()
                        se(w, SE_CURSOR)
                        w.hook('EndBattleMenu', 0)
                        reset_menu_queue(w, a)
                        if _can_take_menu(w, a, 0x18c0) and w.u32(a + A_RESULT) >> 19 & 1:
                            w.hook('StartBattleMenu', slot)
                        if w.u32(cur + A_STATE) >> 25 & 1:
                            w.w32(cur + A_WAIT, 1)
                            w.hook('SetChrWaitAnim', (cur - actor_addr(0)) // ACTOR_SIZE)
                        add_menu_queue(w, cur)
                        return
                    seen = True
                if seen:
                    return
        la = get_item(w, wa, EV_CMD)
        if not la:
            return
        if not up:
            return
        sel = w.i32(la + L_SEL)
        if sel < 0 or w.i32(la + L_COUNT) < sel:
            return
        on = w.b8(B_CMD_ON + w.b32(B_CMDS + 4 * sel))
        w.set_b32(B_DELAY, 2)
        if not on:
            return
        _pick_command(w, sel)
        se(w, SE_CURSOR)
        reset_select_state(w, wa)
        return
    if busy != 0 and ev != 1:
        return
    eid = w.i32(wa + W_EVENT_ID)
    if eid == EV_SWITCH:
        if w.b8(B_SWITCH) and w.b32(B_MQ_HEAD) != w.b32(B_MQ_TAIL):
            cur = w.menu_actor()
            se(w, SE_CURSOR)
            w.hook('EndBattleMenu', 0)
            _pass_menu_on(w, cur)
    elif eid == EV_CMD:
        idx = w.i32(wa + W_EVENT_INDEX)
        w.set_b32(B_DELAY, 2)
        if w.b8(B_CMD_ON + w.b32(B_CMDS + 4 * idx)):
            _pick_command(w, idx)
    reset_select_state(w, wa)


def _back_to_commands(w: World, clear_kind: bool) -> bool:
    """The spell / item list's Back: SE 1, state 1, ``CheckBattleMenuCommand``, BC+0x7dec bits
    16–19 cleared (the item list also clears the play kind +0x4d0); the inlined
    ResetMenuSelectParam then does nothing (its inverted null test).  False = the device
    would crash (no menu actor)."""
    se(w, SE_CURSOR)
    w.set_b32(B_STATE, 1)
    a = w.menu_actor()
    if clear_kind:
        w.w32(a + A_KIND, 0)
    w.hook('CheckBattleMenuCommand', (a - actor_addr(0)) // ACTOR_SIZE if a else None)
    w.set_b32(B_CONTROL, w.u32(BC_ADDR + B_CONTROL) & 0xfff0ffff)
    return bool(w.menu_actor())


def _grid_step(w: World, la: int, mx: float, my: float, ax: float, ay: float, head_snap: bool) -> None:
    sel = w.i32(la + L_SEL)
    dx = 0 if ax <= 20.0 else (1 if 0.0 <= mx else -1)
    dy = 0 if ay <= 20.0 else (1 if 0.0 <= my else -1)
    if not (sel >= 0 and sel < w.i32(la + L_COUNT)):
        return None
    cols = w.i32(la + L_COLS)
    q = cdiv(sel, cols) if cols else 0
    col = max(0, min(s32(sel - q * cols + dx), s32(cols - 1)))
    row = cdiv(sel, cols) if cols else 0
    row = max(0, min(s32(row + dy), s32(w.i32(la + L_ROWS) - 1)))
    new = s32(col + cols * row)
    if head_snap:
        snap = new if cols <= new else 0
        if w.r8(la + L_HEAD):
            new = snap
    if sel != new and new >= 0 and new < w.i32(la + L_COUNT):
        return new
    return None


def _skill_like(w: World, item: bool) -> None:
    cid = w.b32(B_CMD)
    if w.inp.trigger & K_BACK:
        if not _back_to_commands(w, item):
            raise MemoryError('the Back path writes through a null menu actor')
        return
    w.hook('CheckBattleMenuSkill')
    d1 = w.depth() + 1
    wa = menu_widget(w, d1)
    w.hook('WidgetUpdate', d1)
    busy, ev = w.r8(wa + W_BUSY), w.i32(wa + W_EVENT)
    if busy == 0 and ev != 1:
        if not w.b8(B_TOUCH_DOWN) and not w.b8(B_TOUCH_UP):
            if not w.b8(B_TOUCH_DRAG) or not 24.0 < w.inp.move_len:
                return
            la = get_item(w, wa, EV_SKILL)
            mx, my = w.inp.move_x, w.inp.move_y
            ok = _flick_gate(w)
            if ok is None or not la or not ok:
                return
            new = _grid_step(w, la, mx, my, abs(mx), abs(my), item)
            if new is not None:
                w.w32(la + L_SEL, new)
                se(w, SE_CURSOR)
                reset_select_state(w, wa)
                set_view_enable_item_id(w, la, new)
                w.w8(TOUCH_ADDR + T_PENDING, 0)
            return
        la = get_item(w, wa, EV_SKILL)
        if not la:
            return
        if not w.r8(TOUCH_ADDR + T_UP) or not w.b8(B_TOUCH_UP):
            return
        sel = w.i32(la + L_SEL)
        if sel < 0 or w.i32(la + L_COUNT) < sel:
            return
        if item:
            if item_id(w, la, sel) == -2:
                w.hook('StartBattleMenuEquipChange', w.r8(w.u64(w.menu_actor() + A_MEMBER) + M_HAND), 0)
                return
            if w.r8(la + L_HEAD):
                sel = s32(sel - w.i32(la + L_COLS))
            if not w.b8(B_LIST_ON + sel):
                return
            r = select_item_hook(w, w.b32(B_LIST + 4 * sel))
            if r & 1:
                se(w, SE_CURSOR)
        else:
            sid = w.b32(B_LIST + 4 * sel)
            w.set_b32(B_DELAY, 2)
            if sid < 1 or not w.b8(B_LIST_ON + sel):
                return
            _pick_spell(w, cid, sid)
            se(w, SE_CURSOR)
        reset_select_state(w, wa)
        return
    if busy != 0 and ev != 1:
        return
    eid = w.i32(wa + W_EVENT_ID)
    if eid == EV_BACK:
        if not _back_to_commands(w, item):
            raise MemoryError('the Back path writes through a null menu actor')
    elif eid == EV_SKILL:
        idx = w.i32(wa + W_EVENT_INDEX)
        if item:
            la = list_ctrl(w, w.depth() + 1)
            if item_id(w, la, idx) == -2:
                w.hook('StartBattleMenuEquipChange', w.r8(w.u64(w.menu_actor() + A_MEMBER) + M_HAND), 0)
            else:
                idx = s32(idx - (w.i32(la + L_COLS) if w.r8(la + L_HEAD) else 0))
                if w.b8(B_LIST_ON + idx):
                    select_item_hook(w, w.b32(B_LIST + 4 * idx))
        else:
            w.set_b32(B_DELAY, 2)
            sid = w.b32(B_LIST + 4 * idx)
            if sid > 0 and w.b8(B_LIST_ON + idx):
                _pick_spell(w, cid, sid)
    reset_select_state(w, wa)


def _pick_spell(w: World, cid: int, sid: int) -> None:
    """A spell picked: recorded (+0x47c + 4·depth), play kind 1, ``StartSelectTarget`` with the
    spell's class (+0x44) — or the command's (+0x1c) when its +0x24 bit3."""
    a = w.menu_actor()
    w.w32(a + A_PICK + 4 * w.i32(a + A_DEPTH), sid)
    w.w32(a + A_KIND, 1)
    tcls = cmd8(w, cid, C_TARGET) if cmd16(w, cid, C_FLAGS) & 8 else w.magic[w.mgc(sid) + G_TARGET]
    w.hook('StartSelectTarget', tcls)


def select_item_hook(w: World, iid: int) -> int:
    """``SelectItem(_, item, 0)`` from the item list (a stub in the oracle; answer
    ``World.inp.sub_ret``)."""
    w.hook('SelectItem', s32(iid), 0)
    return w.inp.sub_ret


def battle_menu_skill(w: World) -> None:
    """BattleMenuSkill — the spell list (widget / list depth + 1).  Back (key 0x400000 or event
    2) → the command list (:func:`_back_to_commands`).  A list tap (event 4) or a lift on the
    list (touch +0x10) on an enabled spell picks it (:func:`_pick_spell`; SE 1 for the lift;
    input dead 2 frames); a drag moves the highlight in the grid (columns +0xa8, rows +0xa4)."""
    _skill_like(w, False)


def battle_menu_item(w: World) -> None:
    """BattleMenuItem — the item list: as :func:`battle_menu_skill`, but the play kind (+0x4d0)
    is cleared on Back, a header row ("Equip", id −2) opens the equipment change of the
    member's hand (``StartBattleMenuEquipChange(member +0x33, 0)``), the entries are shifted
    by the columns when the header row is shown, a drag into the header row snaps to entry 0,
    and an enabled item goes to ``SelectItem`` (SE 1 when it accepts, for the lift)."""
    _skill_like(w, True)

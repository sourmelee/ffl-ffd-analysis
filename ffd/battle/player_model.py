"""Which sheet and animation record a party member is drawn with: ``BattleClass::
ReadBtlPlayerModel`` (battle), ``GameClass::ReadPlayerJobModel`` (menus) and
``GameClass::LoadCharaImage``.

Reference model (spec ``docs/formats/animations.md`` "Bank 0 — the party"; HIGH: ARM,
``tools/anm_oracle.py`` families ``btlmodel``, ``menumodel``, ``charaimage``):

* **The choice** (model = the ``fldchr`` sheet, palette, record of ``btlanm_sp`` bank 0):

  1. status flag 0x20 → model 2, record 3 (palette = member +0xbb); flag 0x10 → model 4,
     record 0 (the menus: same);
  2. a member with its override (+0xb0) → +0xb2 (s16) model, +0xb4 palette, +0xb5 record;
  3. else, when the caller asks for the job look (``job``), the job record (+0x34 → the
     0x98-byte job table at GameClass+0x4ddd0) gives model ``job[0x11 + v]`` and record
     ``job[0x14 + v]`` with v = member +0x31 and palette +0xbb — unless that model is 0, or
     flag 0x80 is set and the caller passes ``ko_own`` (battle: always; it shows a knocked-out
     member in their own clothes);
  4. else the member's own: +0xb6 (s16) model, +0xb8 palette, +0xba record.

  The menus use record 9 (the ``_1`` menu sheet) whenever they ask for the menu sheet, except
  under flags 0x20 / 0x10.
* **The key** ``model | palette << 16 | record << 24``: when it equals the caller's previous
  key nothing is reloaded.  Otherwise: ``ResetPaletteEvent`` and ``DisposeImage`` on the
  texture slot, ``LoadCharaImage(slot, model, palette, menu)``, then (if the texture loaded)
  ``SetAnimeData(ctrl, bank 0, record)`` — battle: no bound check, the controller's +0x18
  cleared; menus: only for a record < the bank's count — and the controller's +0x78 gets the
  app's scale pair (App+0x188), and the texture goes into list entry 0
  (``SetImageList``; a record without image bindings keeps none).
* ``LoadCharaImage``: ``fldchr{model}_{palette}.dat``, or ``fldchr{model}_0.dat`` when that
  file is missing; the menu sheet ``fldchr{model}_{palette}_1.dat`` is loaded unchecked.
  Result: the slot's texture has a GL name.
"""

from __future__ import annotations

import struct
from typing import Callable, List

JOB_SIZE = 0x98
M_VARIANT, M_JOB = 0x31, 0x34
M_OVR, M_OVR_MODEL, M_OVR_PAL, M_OVR_REC = 0xb0, 0xb2, 0xb4, 0xb5
M_MODEL, M_PAL, M_REC, M_JOB_PAL = 0xb6, 0xb8, 0xba, 0xbb
F_FORCE_MODEL4, F_FORCE_MODEL2, F_KO = 0x10, 0x20, 0x80


def _s16(b, o):
    return struct.unpack_from('<h', b, o)[0]


def _s32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def choose_battle(member: bytes, jobs: bytes, flags: int, ko_own: bool, job: bool):
    """(model, palette, record) as ``ReadBtlPlayerModel`` picks them."""
    pal = member[M_JOB_PAL]
    if flags >> 5 & 1:
        return 2, pal, 3
    if flags >> 4 & 1:
        return 4, pal, 0
    if member[M_OVR]:
        return _s16(member, M_OVR_MODEL), member[M_OVR_PAL], member[M_OVR_REC]
    if job:
        j = member[M_JOB] * JOB_SIZE
        v = member[M_VARIANT]
        model = jobs[j + 0x11 + v]
        if model and not (flags >> 7 & 1 and ko_own):
            return model, pal, jobs[j + 0x14 + v]
    return _s16(member, M_MODEL), member[M_PAL], member[M_REC]


def choose_menu(member: bytes, jobs: bytes, flags: int, ko_own: bool, job: bool, menu: bool):
    """(model, palette, record) as ``ReadPlayerJobModel`` picks them."""
    pal = member[M_JOB_PAL]
    if flags >> 5 & 1:
        return 2, pal, 3
    if flags >> 4 & 1:
        return 4, pal, 0
    if member[M_OVR]:
        model, pal, rec = _s16(member, M_OVR_MODEL), member[M_OVR_PAL], member[M_OVR_REC]
    else:
        model = None
        if job:
            j = member[M_JOB] * JOB_SIZE
            v = member[M_VARIANT]
            jm = jobs[j + 0x11 + v]
            if jm and not (flags >> 7 & 1 and ko_own):
                model, rec = jm, jobs[j + 0x14 + v]
        if model is None:
            model, pal, rec = _s16(member, M_MODEL), member[M_PAL], member[M_REC]
    return model, pal, 9 if menu else rec


def key_of(model: int, pal: int, rec: int) -> int:
    return _s32((model & 0xFFFFFFFF) | pal << 16 | rec << 24)


def chara_image_name(model: int, pal: int, menu: bool, exists: Callable[[str], bool],
                     calls: list) -> str:
    """``GameClass::LoadCharaImage``'s file name (logging the existence test)."""
    if menu:
        return f'fldchr{model}_{pal}_1.dat'
    name = f'fldchr{model}_{pal}.dat'
    calls.append(['isFileExist', name])
    return name if exists(name) else f'fldchr{model}_0.dat'


def load_chara_image(slot: int, model: int, pal: int, menu: bool, exists, loaded: bool,
                     calls: list) -> bool:
    """``GameClass::LoadCharaImage(slot, model, palette, menu)`` → the texture has a name."""
    name = chara_image_name(model, pal, menu, exists, calls)
    calls.append(['ReadResourceImageForICP', name, slot])
    calls.append(['TextureManager::Get', slot])
    return loaded


SCHEMA = 'fforacle.battle.player_model/1'
FAMILIES = ('btlmodel', 'menumodel', 'charaimage')


def _bank0(arc: bytes):
    """(offset of bank 0, its entry count) in a ``btlanm_sp``-style archive."""
    off = struct.unpack_from('<i', arc, 4)[0]
    return off, struct.unpack_from('<i', arc, off)[0]


def _set_record(c: bytearray, arc: bytes, rec: int, calls: list) -> None:
    from ffd.effects import anime as A
    b0, _n = _bank0(arc)
    roff = b0 + struct.unpack_from('<i', arc, b0 + 4 + 4 * rec)[0]
    if struct.unpack_from('<Q', c, A.C_TEX)[0]:
        calls.append(['_FREE'])
    calls += A.ctrl_set_anime_data(c, arc[roff:], roff)


def _set_image_list(c: bytearray, state: dict, calls: list) -> None:
    """``MtxAnmCtrl::SetImageList(ctrl, 0, texture)``."""
    from ffd.effects import anime as A
    mode = c[A.C_MODE]
    has_list = struct.unpack_from('<Q', c, A.C_TEX)[0] != 0
    if mode == 0:
        if 0 < struct.unpack_from('<i', c, 0xb0)[0] and has_list:
            state['list0'] = 'tex'
    elif mode == 1:
        if not has_list:
            calls.append(['_MALLOC', 8])
            struct.pack_into('<Q', c, A.C_TEX, 1)
            struct.pack_into('<i', c, A.C_NTEX, 1)
        state['list0'] = 'tex'


def model_vector(case) -> dict:
    """One vector's expected outputs (schema ``fforacle.battle.player_model/1``)."""
    from ffd.effects import anime as A
    fam, a, st = case['case'], case['args'], case['state']
    calls: List[list] = []
    exists = (lambda _n: bool(st.get('exists', 1)))
    loaded = bool(st.get('loaded', 1))
    if fam == 'charaimage':
        ok = load_chara_image(a['slot'], a['model'], a['pal'], a['menu'], exists, loaded, calls)
        return {'ret': int(ok), 'calls': calls}
    member, jobs, arc = (bytes.fromhex(st[k]) for k in ('member', 'jobs', 'arc'))
    c = bytearray.fromhex(st['ctrl'])
    struct.pack_into('<Q', c, A.C_TEX, 0 if st.get('list') is None else 1)
    for off in (0xa0, 0xb8, 0xc0, 0xc8, 0xd0, 0xd8, 0xe0):     # unbound: −1 in the vectors
        struct.pack_into('<q', c, off, -1)
    out = {'list0': None if st.get('list') is None else 'null'}
    battle = fam == 'btlmodel'
    if battle:
        model, pal, rec = choose_battle(member, jobs, a['flags'], a['ko_own'], a['job'])
    else:
        model, pal, rec = choose_menu(member, jobs, a['flags'], a['ko_own'], a['job'], a['menu'])
    key = key_of(model, pal, rec)
    if key != _s32(a['prev']):
        slot = a['slot']
        calls += [['ResetPaletteEvent', slot], ['DisposeImage', slot]]
        ok = load_chara_image(slot, model, pal, bool(a.get('menu')) and not battle, exists,
                              loaded, calls)
        scale = int(st.get('scale', '3f8000003f800000'), 16)
        if battle:
            if ok:
                _set_record(c, arc, rec, calls)
                c[0x18] = 0
                struct.pack_into('<Q', c, 0x78, scale)
            calls.append(['GetTexture', slot])
        else:
            calls.append(['TextureManager::Get', slot])
            if ok:
                if 0 < struct.unpack_from('<i', arc, 0)[0] and rec < _bank0(arc)[1]:
                    _set_record(c, arc, rec, calls)
                struct.pack_into('<Q', c, 0x78, scale)
            calls.append(['TextureManager::Get', slot])
        if struct.unpack_from('<Q', c, A.C_TEX)[0] and out['list0'] is None:
            out['list0'] = 'null'                       # a fresh list
        _set_image_list(c, out, calls)
    return {'ret': key, 'calls': calls, 'ctrl': c.hex(), 'list0': out['list0']}


def replay(vec):
    """(model output == ``vec['expect']``, the model output)."""
    got = model_vector(vec)
    return all(got.get(k) == v for k, v in vec['expect'].items()), got

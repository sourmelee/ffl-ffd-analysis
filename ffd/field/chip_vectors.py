"""Replay of the map-chip vectors (``tests/fixtures/field_chips_vectors.json``, schema
``fforacle.field.chips/1``) through the reference model ``ffd.field.chips``.

Each vector is ``{case, args, state, expect}``: ``state`` is a :class:`~ffd.field.chips.ChipWorld`
as JSON (``world_json``), ``case`` one of

* ``loadattr`` — ``LoadChipAttribute(capk, slot, mc)``; ``expect.records`` = the slot's non-zero
  records as ``[index, word0..word10]``, ``expect.tinfo`` the trailer info;
* ``loadimg`` — ``LoadChipImage(slot, mc, variant)`` with ``isFileExist`` answering ``exists``;
  ``expect.slots`` and the calls made (``expect.hooks``);
* ``lookup`` — one routine (``args.fn``, see :data:`LOOKUPS`) and its return value
  (``expect.ret``; a record pointer as ``[slot, index]``, a slot's table as the slot, the
  trailer info as its FieldClass offset);
* ``minimap`` — ``CreateMiniMapImage`` with texture 0x6e reporting size ``args.tex``: the RGBA
  pixels (hex) and the texture calls.

The vectors were produced by the ORIGINAL arm64 routines (``tools/chip_oracle.py``); this
module needs nothing but the model.
"""
from __future__ import annotations

from typing import Tuple

from ffd.field import chips as C

SCHEMA = 'fforacle.field.chips/1'
FAMILIES = ('loadattr', 'loadimg', 'lookup', 'minimap')

LOOKUPS = {   # name: argument kinds (l layer, x, y, c chip, r record, s slot, i index, p pixel)
    'GetUseChipImageCount': '', 'GetChipIDOfPosition': 'lxy', 'ChipIDToImageID': 'c',
    'ChipIDToInnerChipID': 'c', 'GetChipAttributeInfoOfPosition': 'lxy',
    'GetChipAttributeInfoOfChipID': 'c', 'GetChipAttributeInfo': 'si',
    'GetChipAttributeInfos': 's', 'GetChipImageAttributeInfo': 's',
    'GetFloorAttributeOfPosition': 'lxy', 'GetFloorAttributeOfChara': 'h',
    'GetFieldAttributeOfPosition': 'lxy', 'GetLayerOfPosition': 'lxy',
    'GetCurrentChipAnime': 'r', 'GetCurrentChipAnimeOfChipID': 'c',
    'GetCurrentChipAnimeOfPosition': 'lxy', 'IsCurrentChipAnime': 'r',
    'IsCurrentChipAnimeOfChipID': 'c', 'IsCurrentChipAnimeOfPosition': 'lxy',
    'IsCurrentChipPaletteAnime': 'r', 'IsCurrentChipPaletteAnimeOfChipID': 'c',
    'IsCurrentChipPaletteAnimeOfPosition': 'lxy', 'GetClearChipID': '',
    'GetUpdateChipIDOfPosition': 'lxy', 'GetUpdateChipID': 'lxypq'}
#: what the return value is: 'int', 'u16', 'u8', 'bool', 'rec' (record pointer), 'tab'
#: (a slot's record table), 'tinfo' (FieldClass offset)

# ------------------------------------------------------------------ world (de)serialisation ---
def world_json(w: C.ChipWorld) -> dict:
    recs = {}
    for s in range(2):
        for i, r in enumerate(w.records[s]):
            if any(r):
                recs[f'{s},{i}'] = list(r)
    return {'w': w.w, 'h': w.h, 'clear': w.clear, 'frame': w.frame, 'slots': w.slots,
            'tinfo': w.tinfo, 'effects': w.effects, 'const': w.const.hex(), 'records': recs,
            'layers': [{'tiles': int(L.tiles), 'plane1': int(L.plane1), 'plane': int(L.plane),
                        'wrap_x': int(L.wrap_x), 'wrap_y': int(L.wrap_y), 'tile': L.tile,
                        'flags_plane': L.flags_plane} for L in w.layers]}


def world_of(d: dict) -> C.ChipWorld:
    records = [[[0] * 11 for _ in range(256)] for _ in range(2)]
    for k, r in d['records'].items():
        s, i = map(int, k.split(','))
        records[s][i] = list(r)
    layers = [C.Layer(bool(L['tiles']), bool(L['plane1']), bool(L['plane']), bool(L['wrap_x']),
                      bool(L['wrap_y']), L['tile'], L['flags_plane']) for L in d['layers']]
    return C.ChipWorld(d['w'], d['h'], layers, d['clear'], d['frame'],
                       [list(s) for s in d['slots']], records, [list(t) for t in d['tinfo']],
                       d['effects'], bytes.fromhex(d['const']))


def _sparse(recs):
    """A slot's 256 records as [index, words…] for the non-zero ones."""
    return [[i] + r for i, r in enumerate(recs) if any(r)]



def model_case(case):
    w = world_of(case['state'])
    fam, a = case['case'], case['args']
    if fam == 'loadattr':
        C.load_chip_attribute(w, bytes.fromhex(a['capk']), a['slot'], a['mc'])
        return {'records': _sparse([C._s32(v) for v in r] for r in w.records[a['slot']]),
                'tinfo': w.tinfo[a['slot']], 'hooks': [], 'null': 0}
    if fam == 'loadimg':
        C.load_chip_image(w, a['slot'], a['mc'], a['variant'], lambda n: bool(a['exists']))
        return {'slots': [[C._s32(v) for v in s] for s in w.slots],
                'hooks': [list(h) for h in w.hooks],
                'null': 0}
    if fam == 'minimap':
        tw, th = a['tex']
        px = C.minimap_pixels(w, tw, th)
        return {'ret': 0x6e, 'px': px.hex(), 'hooks': [list(h) for h in C.minimap_hooks(w, tw, th)],
                'null': 0}
    return {'ret': lookup(w, a), 'null': 0}


def lookup(w, a):
    n = a['fn']
    L, X, Y = a.get('l'), a.get('x'), a.get('y')
    if n == 'GetUseChipImageCount':
        return C.use_chip_image_count(w)
    if n == 'GetChipIDOfPosition':
        return C.chip_id_of_position(w, L, X, Y)
    if n == 'ChipIDToImageID':
        return C.chip_to_image(a['c'])
    if n == 'ChipIDToInnerChipID':
        return C.chip_to_inner(a['c'])
    if n == 'GetChipAttributeInfoOfPosition':
        return list(C.attr_of_position(w, L, X, Y))
    if n == 'GetChipAttributeInfoOfChipID':
        return list(C.attr_of_chip(a['c']))
    if n == 'GetChipAttributeInfo':
        return [a['s'], a['i']]
    if n == 'GetChipAttributeInfos':
        return a['s']
    if n == 'GetChipImageAttributeInfo':
        return C.FC_TINFO + 0x10 * a['s']
    if n == 'GetFloorAttributeOfPosition':
        return C._s32(C.floor_attribute_of_position(w, L, X, Y))
    if n == 'GetFloorAttributeOfChara':
        return C._s32(C.floor_attribute_of_chara(w, L, X, Y))
    if n == 'GetFieldAttributeOfPosition':
        return C._s32(C.field_attribute_of_position(w, L, X, Y))
    if n == 'GetLayerOfPosition':
        return C._s32(C.layer_of_position(w, L, X, Y))
    if n == 'GetCurrentChipAnime':
        s, i = a['rec']
        return C.current_frame(w, w.records[s][i])
    if n == 'GetCurrentChipAnimeOfChipID':
        return C.current_anime_of_chip(w, a['c'])
    if n == 'GetCurrentChipAnimeOfPosition':
        return C.current_anime_of_position(w, L, X, Y)
    if n == 'IsCurrentChipAnime':
        s, i = a['rec']
        return int(w.records[s][i][3] == 1)
    if n == 'IsCurrentChipAnimeOfChipID':
        return C.is_anime_of_chip(w, a['c'])
    if n == 'IsCurrentChipAnimeOfPosition':
        return C.is_anime_of_position(w, L, X, Y)
    if n == 'IsCurrentChipPaletteAnime':
        s, i = a['rec']
        return int(w.records[s][i][10] == 1)
    if n == 'IsCurrentChipPaletteAnimeOfChipID':
        return C.is_palette_anime_of_chip(w, a['c'])
    if n == 'IsCurrentChipPaletteAnimeOfPosition':
        return C.is_palette_anime_of_position(w, L, X, Y)
    if n == 'GetClearChipID':
        return C._s32(C.clear_chip_id(w))
    if n == 'GetUpdateChipIDOfPosition':
        return C._s32(C.update_chip_id_of_position(w, L, X, Y))
    if n == 'GetUpdateChipID':
        return C._s32(C.update_chip_id(w, L, X, Y, a['px'], a['py']))
    raise KeyError(n)


def replay(vec) -> Tuple[bool, dict]:
    """(model output == ``vec['expect']``, the model output)."""
    got = model_case(vec)
    exp = vec['expect']
    return all(got.get(k) == v for k, v in exp.items()), got

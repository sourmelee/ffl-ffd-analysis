"""Bake FFSmith-ready asset bundles from the Android OBB.

The FFSmith engine (``../Engine``) never re-solves raw on-disk formats; the
toolkit is the single source of truth. See ``Engine/docs/ASSET_PIPELINE.md``.

Output (under ``out_dir``):
    manifest.json
    maps/g{G}_p{P}_m{M}.ffmap     # flat little-endian baked map (FFM7, format below)
    tex/mc{N}_{V}.tex             # raw RGBA tilesheet ("FTEX")
    data/capk.bin                 # capk.dat verbatim (the chip records LoadChipAttribute reads)

``.ffmap`` (FFM7, little-endian; the authoritative spec lives in
``Python/docs/architecture/asset_pipeline.md``):
    magic     "FFM7"      4 bytes
    width     u16
    height    u16
    n_layers  u16
    mc_slot0  i16         primary tileset id   (-1 = none)
    var_slot0 u16
    mc_slot1  i16         secondary tileset id (-1 = none)
    var_slot1 u16
    reserved  u32
    overhead_threshold / spawn / bgm header fields (FFM4)
    encounter areas (FFM5)
    per layer: width*height * u16   tile words (low = tile_num, high = slot 0/1)
    event_len u32 + event bytes
    has_pass  u8          1 if a passability grid follows
    pass      width*height u8       per-cell 4-dir pass nibble (0 = solid; from capk.dat)
    events    u16 count; per event: id/x/y/w/h/type/boot/img/var, 31 appear
              bytes (FFM3), 7-byte NPC movement block (FFM6: move_type, facing,
              chara_flags, speed, off_x, off_y, freq), scripts
    chip block (FFM7): the clear chip, the spawn layer, the header bytes +0xdc30..+0xdc32,
              the battle backgrounds and the encounter ratio, every engine layer's flags (tiles, attribute plane,
              second plane, wrap x / y) and the attribute planes (``_chip_block``)

Maps: parse_android_map_chunk + parse_android_map_engine. Collision: capk.dat
(see ffd/maps/capk.py). Tilesheets: decoded from the OBB's mc*.png via PIL.
Battle characters: data/btlchr.bin (FBCH) + the fldchr battle sheets
(``_bake_battle_chars``).  Battle effects: data/btlefc.bin (btlefc_sp.dat verbatim) +
data/btlact.bin (FBAC; ``_bake_battle_effects``).
"""

from __future__ import annotations

import io
import json
import re
import struct
from pathlib import Path

from ..containers.obb import load_obb_as_dict
from ..maps.android import parse_android_map_chunk, parse_android_map_engine
from ..maps.mobile import parse_mpkh_index
from ..maps.capk import parse_capk, pass_nibble, parse_capk_anim, parse_capk_floor
from ..events.android import parse_android_event_pack
from ..field.map_header import load_map_info

FFMAP_MAGIC = b"FFM7"
FTEX_MAGIC = b"FTEX"
BUNDLE_VERSION = 3


class _FolderFiles:
    """Lazy name->bytes mapping over a folder of extracted files (proper_obb)."""

    def __init__(self, root):
        self.root = Path(root)
        self._names = [p.name for p in self.root.iterdir() if p.is_file()]

    def __iter__(self):
        return iter(self._names)

    def __contains__(self, key):
        return (self.root / Path(key).name).exists()

    def __getitem__(self, key):
        return (self.root / Path(key).name).read_bytes()


def iter_android_maps(files):
    """Yield (group, pack, map_id, raw_chunk) for every Android map."""
    mpkhs = sorted(k for k in files if Path(k).name.startswith("mpkh"))
    for mpkh_key in mpkhs:
        base_idx = "".join(c for c in Path(mpkh_key).stem if c.isdigit())
        packs = parse_mpkh_index(files[mpkh_key])
        for pi, entries in enumerate(packs):
            pname = f"mpk{base_idx}_{pi}.dat"
            pk_key = next((k for k in files if Path(k).name == pname), None)
            if not pk_key:
                continue
            pk = files[pk_key]
            for (mid, off, sz) in entries:
                if off + sz > len(pk):
                    continue
                yield int(base_idx), pi, mid, pk[off:off + sz]


_WARNED_TEX = set()


def _load_tex_rgba(files, mc_id, variant):
    from PIL import Image, ImageFile
    for v in (variant, 0):
        name = f"mc{mc_id}_{v}.png"
        key = next((k for k in files if Path(k).name == name), None)
        if not key:
            continue
        try:
            im = Image.open(io.BytesIO(files[key])).convert("RGBA")
        except OSError:
            # Truncated/corrupt source asset (e.g. an incomplete OBB extraction).
            # Recover what PIL can rather than aborting the entire bake.
            ImageFile.LOAD_TRUNCATED_IMAGES = True
            try:
                im = Image.open(io.BytesIO(files[key])).convert("RGBA")
            except Exception:
                if name not in _WARNED_TEX:
                    print(f"[bake] WARNING: tileset {name} is unreadable (truncated source); skipping")
                    _WARNED_TEX.add(name)
                continue
            finally:
                ImageFile.LOAD_TRUNCATED_IMAGES = False
            if name not in _WARNED_TEX:
                print(f"[bake] WARNING: tileset {name} is truncated; loaded partial image")
                _WARNED_TEX.add(name)
        return im.width, im.height, v, im.tobytes()
    return None


def _build_pass_grid(parsed, engine, capk):
    """Per-cell 4-dir pass nibble from capk.dat (base layer 0). None if no data."""
    if capk is None or engine is None or not parsed.get("layers"):
        return None
    w, h = parsed["w"], parsed["h"]
    mc0, mc1 = engine["mc_id_slot0"], engine["mc_id_slot1"]
    base = parsed["layers"][0]
    grid = bytearray(w * h)
    for i, cell in enumerate(base):
        if i >= len(grid):
            break
        _mc_type, hb, lb = cell
        mc = mc1 if (hb == 1 and mc1 >= 0) else mc0
        grid[i] = pass_nibble(capk, mc, lb)
    return bytes(grid)


def _build_events(raw):
    """Structured events (NPCs/triggers/scripts) from the map chunk's event pack.
    header[2]=tile_x, [3]=tile_y, [7]=type, [8]=boot; chara_img/var + scripts."""
    res = parse_android_event_pack(raw)
    if res.get("parse_error") or not res.get("events"):
        return []
    out = []
    for ev in res["events"]:
        h = ev["header"]
        out.append({
            "id": ev.get("event_id", 0),
            "x": h[2] if len(h) > 2 else 0,
            "y": h[3] if len(h) > 3 else 0,
            # trigger-rect size (FieldClass::CheckRangeEvent: boots 6/7/8 fire
            # while the player is inside [x, x+w) x [y, y+h))
            "w": max(1, h[4]) if len(h) > 4 else 1,
            "hgt": max(1, h[5]) if len(h) > 5 else 1,
            "type": ev["type"], "boot": ev["boot"],
            "img": ev["chara_img"], "var": ev["chara_var"],
            # appear-condition block (FieldClass::CheckEventAppear): 6 slots at
            # header[9..0x27] — flag(5) flag(5) variable(9) item(3) member(3)
            # timer(6); slot present when its first byte != 0.
            "appear": bytes(h[9:9 + 31]) if len(h) >= 40 else b"\x00" * 31,
            # FFM6 NPC movement block (InitEventDataOfChara c:119752): spawn
            # tile = rect origin + (off_x, off_y); move_type 2 wanders confined
            # to the event rect, 3 unbounded; speed/freq index field_constant
            # timing tables.
            "move_type": ev.get("move_type", 0), "facing": ev.get("facing", 0),
            "chara_flags": ev.get("chara_flags", 0), "speed": ev.get("speed", 2),
            "off_x": ev.get("off_x", 0), "off_y": ev.get("off_y", 0),
            "freq": ev.get("freq", 2),
            "scripts": ev["scripts"],
        })
    return out


def _write_tex(path, w, h, rgba):
    with open(path, "wb") as f:
        f.write(FTEX_MAGIC)
        f.write(struct.pack("<II", w, h))
        f.write(rgba)


def _map_info(raw):
    """``FieldClass::LoadMapInfo`` of a map chunk (``ffd.field.map_header``, ARM-verified): the
    engine's own view of the layers, planes and header bytes.  None when the chunk does not
    parse."""
    try:
        return load_map_info(bytes(raw[4:]))
    except (IndexError, struct.error, ValueError):
        return None


def _chip_block(info, w, h):
    """The FFM7 chip block (``asset_pipeline.md`` "FFM7"): what the map-chip, draw-order and
    chara-drawing rules read from the map header besides the tiles (``formats/maps.md``
    "Chips", "Draw order", "Drawing a chara").  *info* is ``_map_info``'s result; without it
    the block says "no engine layers" and FFSmith treats the FFM layers as the engine's."""
    out = bytearray()
    if info is None:
        out += struct.pack("<hB", 0, 0) + bytes(8) + struct.pack("<B", 0)
        return bytes(out)
    words, flags = info["words"], info["bytes"]
    clear = words.get(0xdc20, 0)
    out += struct.pack("<hB", clear if -32768 <= clear <= 32767 else 0, words.get(0xdc48, 0) & 0xFF)
    out += bytes([flags.get(0xdc30, 0) & 1, flags.get(0xdc31, 0) & 1, flags.get(0xdc32, 0) & 1])
    out += bytes([words.get(o, 0) & 0xFF for o in (0xad8, 0xadc, 0xae0, 0xae4, 0xad4)])
    layers = info["layers"]
    if info["words"].get(0xdc18) != w or info["words"].get(0xdc1c) != h or len(layers) > 255:
        out += struct.pack("<B", 0)
        return bytes(out)
    out += struct.pack("<B", len(layers))
    for L in layers:
        out += bytes([(1 if L["tiles"] else 0) | (2 if L["attr"] else 0) | (4 if L["second"] else 0)
                      | (8 if L["wrap_x"] else 0) | (16 if L["wrap_y"] else 0)])
    for L in layers:
        if L["tiles"] and L["attr"]:
            out += bytes(L["attr_data"])
    return bytes(out)


def _write_ffmap(path, parsed, engine, pass_grid, events, info=None):
    w, h = parsed["w"], parsed["h"]
    layers = parsed["layers"]
    mc0 = engine["mc_id_slot0"] if engine else -1
    v0 = engine["variant_slot0"] if engine else 0
    mc1 = engine["mc_id_slot1"] if engine else -1
    v1 = engine["variant_slot1"] if engine else 0
    event = parsed.get("_event", b"")
    with open(path, "wb") as f:
        f.write(FFMAP_MAGIC)
        f.write(struct.pack("<HHH", w, h, len(layers)))
        f.write(struct.pack("<hHhH", mc0, v0 & 0xFFFF, mc1, v1 & 0xFFFF))
        # reserved u32 packs three small map-header bytes (all fit in a byte):
        #   bits 0..7  overhead-layer threshold (layer index)
        #   bits 8..15 field_bgm  (ReserveBGM id -> snd0_{id}.ogg; 255 = none)
        #   bits 16..23 battle_bgm (Get*Bgm; 255 = none)
        thr = (engine or {}).get("overhead_threshold", 0) or 0
        fbgm = (engine or {}).get("field_bgm", 255)
        bbgm = (engine or {}).get("battle_bgm", 255)
        resv = (thr & 0xFF) | ((fbgm & 0xFF) << 8) | ((bbgm & 0xFF) << 16)
        f.write(struct.pack("<I", resv & 0xFFFFFFFF))
        # FFM4: map default spawn (FieldClass+0xdc48..54; used when SetMapChange
        # layer == -1, e.g. New Game).  255 = none.
        sx = (engine or {}).get("spawn_x", -1)
        sy = (engine or {}).get("spawn_y", -1)
        sd = (engine or {}).get("spawn_dir", 0)
        f.write(struct.pack("<BBB",
                            sx & 0xFF if 0 <= sx <= 254 else 255,
                            sy & 0xFF if 0 <= sy <= 254 else 255,
                            sd & 0xFF))
        # FFM5: random-encounter areas (LoadMapInfo tail -> LoadEncountData):
        # u8 n, then n x { u16 set_id (formation id in the map's story-bank
        # section of form.bin), u8 rate, u8 x, y, w, h }.
        areas = (engine or {}).get("encount_areas") or []
        f.write(struct.pack("<B", min(len(areas), 255)))
        for a in areas[:255]:
            f.write(struct.pack("<HBBBBB", a["set_id"] & 0xFFFF,
                                a["rate"] & 0xFF, a["x"] & 0xFF,
                                a["y"] & 0xFF, a["w"] & 0xFF, a["h"] & 0xFF))
        for layer in layers:
            buf = bytearray()
            for (_mc_type, hb, lb) in layer:
                buf += struct.pack("<H", ((hb & 0xFF) << 8) | (lb & 0xFF))
            f.write(bytes(buf))
        f.write(struct.pack("<I", len(event)))
        f.write(event)
        if pass_grid and len(pass_grid) == w * h:
            f.write(struct.pack("<B", 1))
            f.write(pass_grid)
        else:
            f.write(struct.pack("<B", 0))
        # FFM4 events block (+event id, rect w,h, 31 appear bytes per event);
        # FFM6 appends the 7-byte NPC movement block per event.
        f.write(struct.pack("<H", len(events)))
        for ev in events:
            img = ev["img"] if -32768 <= ev["img"] <= 32767 else -1
            f.write(struct.pack("<HBBBBBBhB", ev.get("id", 0) & 0xFFFF,
                                ev["x"] & 0xFF, ev["y"] & 0xFF,
                                ev.get("w", 1) & 0xFF, ev.get("hgt", 1) & 0xFF,
                                ev["type"] & 0xFF, ev["boot"] & 0xFF, img,
                                ev["var"] & 0xFF))
            ap = ev.get("appear", b"\x00" * 31)
            f.write(ap[:31].ljust(31, b"\x00"))
            # FFM6: NPC movement block (7 bytes; header +0x35..+0x3b)
            f.write(struct.pack("<BBBBBBB",
                                ev.get("move_type", 0) & 0xFF,
                                ev.get("facing", 0) & 0xFF,
                                ev.get("chara_flags", 0) & 0xFF,
                                ev.get("speed", 2) & 0xFF,
                                ev.get("off_x", 0) & 0xFF,
                                ev.get("off_y", 0) & 0xFF,
                                ev.get("freq", 2) & 0xFF))
            f.write(struct.pack("<H", len(ev["scripts"])))
            for sc in ev["scripts"]:
                f.write(struct.pack("<H", len(sc)))
                f.write(bytes(sc))
        # FFM7: the chip block (map header bytes, engine layers, attribute planes)
        f.write(_chip_block(info, w, h))


# --- Field dialogue text + font atlas (M3b font/text) ---------------------
# Field dialogue is PER-AREA: the engine loads msg{N}.msd (FieldClass+0x380, set by
# GameClass::ReadStoryMessageData -> SetMessageList), where N is the area/story bank
# (GameClass+0x19fe0).  N is story-state, but maps cluster 1:1 with the 16 banks by
# map GROUP, so we bake bank = group.  msg{N}.msd: u16-BE message count, then count
# messages x 6 languages x 2 slots (dialogue text, speaker name); each string =
# u16-BE len + UTF-8 + NUL.  English text = language 1, slot 0  =>  index msg*12 + 2.
# (Verified vs FieldClass::MoveScript/GetMessageData + GameClass::LoadMessageData_UTF8;
# the earlier system_message.msd section-4 source was a wrong-but-coherent guess.)
_FONT_FIRST, _FONT_LAST, _FONT_COLS, _FONT_CW, _FONT_CH = 32, 127, 16, 8, 14


def _read_msg_bank(files, bank, slot=2):
    """{msg_id: English text or speaker} from msg{bank}.msd."""
    name = f"msg{bank}.msd"
    blob = files.get(name) if hasattr(files, "get") else None
    if blob is None and name in files:
        blob = files[name]
    if blob is None:
        return {}
    if len(blob) < 2:
        raise ValueError(f"{name}: truncated message count")
    count = (blob[0] << 8) | blob[1]
    p = 2
    strs = []
    for _ in range(count * 12):                 # 6 languages x 2 slots (text, name)
        if p + 2 > len(blob):
            raise ValueError(f"{name}: truncated length at string {len(strs)}")
        L = (blob[p] << 8) | blob[p + 1]; p += 2
        if p + L >= len(blob) or blob[p + L] != 0:
            raise ValueError(f"{name}: truncated or unterminated string {len(strs)}")
        strs.append(blob[p:p + L].decode("utf-8")); p += L + 1
    out = {}
    for m in range(count):
        i = m * 12 + slot
        if i < len(strs) and strs[i]:
            out[m] = strs[i]
    return out


_BTLBG_RE = re.compile(r"^btlbg(\d+)_(\d+)\.png$")


def _bake_ui(files, out_dir):
    """Bake UI images the engine needs, as FTEX: the title logo, ``ui/btlbg.tex`` (background
    0 / 0, for older engines) and every battle background ``ui/btlbg{bg}_{v}.tex`` (the
    ``btlbg%d_%d.dat`` images ``ScriptEncount`` / BSC ``LOAD_BG`` name: ids 0–19 with their
    palettes)."""
    baked = []
    try:
        from PIL import Image
        names = sorted(n for n in files if _BTLBG_RE.match(str(n)))
        pairs = [("TitleLogo.png", "title.tex"), ("btlbg0_0.png", "btlbg.tex")]
        pairs += [(n, n[:-4] + ".tex") for n in names]
        for src, dst in pairs:
            blob = files.get(src) if hasattr(files, "get") else (files[src] if src in files else None)
            if not blob:
                continue
            im = Image.open(io.BytesIO(blob)).convert("RGBA")
            _write_tex(Path(out_dir) / "ui" / dst, im.width, im.height, im.tobytes())
            baked.append(dst)
    except Exception as e:
        print("[bake] ui skipped:", e)
    return baked


def _bake_menu_data(files, out_dir):
    """Bake item + character tables for the M5 menu pages (data/items.bin, data/chars.bin).
    Item: id -> English name + desc (desc already embeds stats, e.g. "ATK 7").
    Char: id -> English name + 6 equipment item-ids (resolved to item names by the engine)."""
    counts = {"items": 0, "chars": 0}
    def _get(nm):
        return files.get(nm) if hasattr(files, "get") else (files[nm] if nm in files else None)
    try:
        from ..items.parser import parse_items_android, decode_item_body
        from ..characters.parser import parse_chara_set_android
        from ..text.system_message import SystemMessageLookup
        sm = SystemMessageLookup(_get("system_message.msd") or b"")
        boot = _get("boot_data.dat")
        items = parse_items_android(boot) if boot else []
        recs = []
        for iid, it in enumerate(items):
            if not it:
                continue
            name = sm.name("Item", iid, "en") or it.get("name", "")
            desc = sm.desc("Item", iid, "en") or it.get("desc", "")
            if not name:
                continue
            # Real equip stats from the decoded body (GameClass::LoadItemData):
            # body[32] is the primary stat — weapon ATK or armor DEF, keyed by
            # item_type. This replaces the old "ATK n"/"DEF n" description regex,
            # which disagreed with the game on ~6 items (stale flavour text);
            # the body field is what the engine actually uses.
            d = decode_item_body(it["body"]) if it.get("body") else {}
            atk = d.get("attack", 0)
            dfn = d.get("defense", 0)
            itype = d.get("item_type", 0)
            recs.append((iid, name, desc, atk, dfn, itype))
        with open(Path(out_dir) / "data" / "items.bin", "wb") as f:
            f.write(b"FITM"); f.write(struct.pack("<I", len(recs)))
            for iid, name, desc, atk, dfn, itype in recs:
                nb = name.encode("utf-8"); db = desc.encode("utf-8")
                f.write(struct.pack("<IH", iid, len(nb))); f.write(nb)
                f.write(struct.pack("<H", len(db))); f.write(db)
                f.write(struct.pack("<HHB", atk & 0xffff, dfn & 0xffff, itype & 0xff))  # weapon ATK / armor DEF / item_type
        counts["items"] = len(recs)
        cs = _get("chara_set.dat")
        chars = parse_chara_set_android(cs) if cs else []
        # level-growth table = boot_data section 8 (engine memcpy boot[TOC[8]:TOC[9]] -> +0x213f8;
        # 9-byte/level entries: HPbase u16-BE @+2, MPbase u16-BE @+4, base-STAT u8 @+6).
        # maxHP/MP = base[level] * jobHP%/MP% / 100; the five attributes (STR/SPD/VIT/INT/MND)
        # all derive from the SINGLE base-stat byte @+6 scaled by each job's stat% (body[11..15])
        # -- see GameClass::SetJobStatus libjniproxy.so_new.c 152644-152705. base6 grows ~20->32
        # over L0-15 (a sane per-level curve); FF5 SetMemberStatus (FUN_00468490) confirms layout.
        hpb, mpb, statb, thr = [], [], [], []
        if boot and len(boot) >= 68:
            t = [struct.unpack_from("<I", boot, i * 4)[0] for i in range(17)]
            s8 = boot[t[8]:t[9]]
            for L in range(len(s8) // 9):
                e = s8[L*9:L*9+9]
                hpb.append((e[2] << 8) | e[3]); mpb.append((e[4] << 8) | e[5])
                statb.append(e[6])
            # EXP thresholds (LevelUp reads BE u32 @ s8[0x10 + 9*i]); level = #thresholds passed.
            for i in range(98):
                o = 0x10 + 9 * i
                thr.append(int.from_bytes(s8[o:o+4], "big") if o + 4 <= len(s8) else (thr[-1] if thr else 0))
        def _growth(tbl, lvl):
            return tbl[max(0, min(lvl, len(tbl) - 1))] if tbl else 0
        with open(Path(out_dir) / "data" / "chars.bin", "wb") as f:
            f.write(b"FCHR"); f.write(struct.pack("<I", len(chars)))
            for c in chars:
                en = sm.name("Character", c["id"], "en") or c.get("name", "")
                nb = en.encode("utf-8")
                f.write(struct.pack("<IH", c["id"], len(nb))); f.write(nb)
                eq = (list(c.get("equipment", [])) + [0]*6)[:6]
                for e in eq:
                    f.write(struct.pack("<H", e & 0xffff))
                lvl = c.get("level", 1)
                f.write(struct.pack("<BB", c.get("job", 0) & 0xff, lvl & 0xff))
                for k in ("str", "spd", "vit", "int", "mnd"):
                    f.write(struct.pack("<H", c.get(k, 0) & 0xffff))
                f.write(struct.pack("<HH", _growth(hpb, lvl) & 0xffff, _growth(mpb, lvl) & 0xffff))
                f.write(struct.pack("<H", c.get("f186", 0) & 0xffff))   # CHPK field-sprite id
        counts["chars"] = len(chars)
        # level table: EXP thresholds + per-level HP/MP growth + base-stat (boot section 8).
        with open(Path(out_dir) / "data" / "levels.bin", "wb") as f:
            f.write(b"FLVL")
            f.write(struct.pack("<H", len(thr)))
            for v in thr:
                f.write(struct.pack("<I", v & 0xFFFFFFFF))
            f.write(struct.pack("<H", len(hpb)))
            for L in range(len(hpb)):
                f.write(struct.pack("<HH", hpb[L] & 0xFFFF, mpb[L] & 0xFFFF))
            # trailing per-level base-stat block (FLVL 0.7.28); back-tolerant: older
            # loaders stop after the HP/MP block. The five attributes derive from this.
            f.write(struct.pack("<H", len(statb)))
            for v in statb:
                f.write(struct.pack("<H", v & 0xFFFF))
        counts["levels"] = len(thr)
        from ..monsters.parser import parse_monsters_android, decode_monster_body
        mons = parse_monsters_android(boot) if boot else []
        mrecs = []
        for mid, m in enumerate(mons):
            if not m:
                continue
            en = sm.name("Monster", mid, "en") or m.get("name", "")
            if not en or en.startswith("DBG"):
                continue
            b = decode_monster_body(m["body"])
            hp = b.get("max_hp", 0)
            if hp <= 0 or hp > 60000:
                continue
            bd = m["body"]
            exp = int.from_bytes(bd[6:10], "big") if len(bd) >= 10 else 0
            gil = int.from_bytes(bd[10:14], "big") if len(bd) >= 14 else 0
            # Real combat fields (GameClass::LoadMonsterData c:151254 +
            # BattleClass::SetBtlEnemyParam c:88427): level = body[0],
            # HP = BE u32 @ body[2], weapon-attack = body[15],
            # DEF = body[18], evade = body[19], MDEF = body[20],
            # magic-evade = body[21], SPD range = body[24..25].
            # (2026-09-21: body[19]/[20] were swapped here before — ARM-verified
            # LoadMonsterData + SetBtlEnemyParam + IsPhysicAttackHit, see
            # docs/formats/battle_resolution.md §3.3. The FMN2 base layout is unchanged;
            # FMN3 appends body[14] AP after the existing battle-sprite fields.
            # The enemy's attack STAT (BTLACT+0x3c) is its LEVEL; MP = HP/8.
            lvl = bd[0] if bd else 1
            hp2 = int.from_bytes(bd[2:6], "big") if len(bd) >= 6 else hp
            watk = bd[15] if len(bd) > 15 else 0
            dfn = bd[18] if len(bd) > 18 else 0
            eva = bd[19] if len(bd) > 19 else 0
            mdef = bd[20] if len(bd) > 20 else 0
            meva = bd[21] if len(bd) > 21 else 0
            amin = bd[24] if len(bd) > 24 else 0
            amax = bd[25] if len(bd) > 25 else 0
            ap = bd[14] if len(bd) > 14 else 0
            # Battle graphic = mon{group}_{variant}.png: group = BE-u16 body[56..57],
            # variant = body[58] (SetBtlEnemyModel mon%d_%d -> in-mem +0x46 group / +0x48
            # variant; LoadMonsterData packs body[54..63] into +0x44..+0x4c).  Each
            # (group,variant) is ONE static image (the _N files are distinct monsters /
            # recolours, NOT animation frames).
            mgrp = ((bd[56] << 8) | bd[57]) if len(bd) >= 58 else 0xffff
            mvar = bd[58] if len(bd) >= 59 else 0
            mrecs.append((mid, en, min(hp2, 65535), watk, dfn,
                          min(lvl, 255), exp, gil, mdef, eva, meva, amin, amax,
                          mgrp, mvar, ap))
        # Monster battle sprites: bake one static image per (group,variant) used, to
        # tex/mon{group}_{variant}.tex.  The FFD mon{N}_{M}.png "variants" are distinct
        # monsters/recolours (same silhouette, different palette) -- NOT animation frames.
        try:
            from PIL import Image, ImageFile
            ImageFile.LOAD_TRUNCATED_IMAGES = True
            for (g, v) in sorted({(r[13], r[14]) for r in mrecs}):
                key = f"mon{g}_{v}.png"
                if key not in files:
                    continue
                try:
                    im = Image.open(io.BytesIO(files[key])).convert("RGBA")
                    data = im.tobytes()
                    if im.width * im.height * 4 != len(data):
                        continue
                    _write_tex(Path(out_dir) / "tex" / f"mon{g}_{v}.tex", im.width, im.height, data)
                except Exception:
                    continue
        except Exception as _e:
            print(f"[bake] monster sprites skipped: {_e}")
        with open(Path(out_dir) / "data" / "monsters.bin", "wb") as f:
            f.write(b"FMN3"); f.write(struct.pack("<I", len(mrecs)))
            for (mid, en, hp, atk, df, lvl, exp, gil,
                 mdef, eva, meva, amin, amax, mgrp, mvar, ap) in mrecs:
                nb = en.encode("utf-8")
                f.write(struct.pack("<IH", mid, len(nb))); f.write(nb)
                f.write(struct.pack("<HHHBII", hp, atk, df, lvl, exp & 0xFFFFFFFF, gil & 0xFFFFFFFF))
                f.write(struct.pack("<BBBBB", mdef, eva, meva, amin, amax))
                f.write(struct.pack("<HB", mgrp & 0xffff, mvar & 0xff))   # battle sprite: group u16 + variant u8
                f.write(struct.pack("<B", ap))                           # AP reward (monster body[14])
        counts["monsters"] = len(mrecs)
        # Real spell table, decoded from the boot magic section body (54 B, same
        # family as items).  Replaces the old hardcoded 11-spell approximation:
        # MP cost = body[7] (GameClass::GetMagicUseLostValue), power = body[19]
        # and effect category = body[16] (BattleClass::CalcMagicDmg), element =
        # body[31].  We bake every named HP-damage / HP-heal spell (kind 0/1);
        # status/buff spells (kind 2) are skipped — the engine has no status
        # system yet, and the per-turn MP gate keeps the menu naturally short.
        # FSPL record: id u16, type u8 (0 dmg/1 heal), mp u16, power u16,
        # element u8, namelen u16, name.
        from ..abilities.parser import parse_magic_android, decode_magic_body
        mag = parse_magic_android(boot) if boot else []
        srecs = []
        for sid, sp in enumerate(mag):
            if not sp:
                continue
            nm = sm.name("Magic", sid, "en") or sp.get("name", "")
            if not nm or nm.startswith("DBG") or not nm.strip():
                continue
            d = decode_magic_body(sp.get("body", b""))
            if not d or d["kind"] == 2:        # skip status/buff for now
                continue
            srecs.append((sid, d["kind"], d["mp_cost"], d["power"], d["element"], nm))
        with open(Path(out_dir) / "data" / "spells.bin", "wb") as f:
            f.write(b"FSPL"); f.write(struct.pack("<I", len(srecs)))
            for sid, typ, mp, pw, el, nm in srecs:
                nb = nm.encode("utf-8")
                f.write(struct.pack("<HBHHBH", sid, typ, mp, pw, el, len(nb)))
                f.write(nb)
        counts["spells"] = len(srecs)
        # Per-job growth multipliers (HIGH — GameClass::SetJobStatus): the engine
        # scales the shared level-table base HP/MP/stats by these percents.
        # FJOB record: job_id u16, hp_pct/mp_pct/str/spd/vit/int/mnd u8.
        from ..jobs.parser import parse_jobs_android, decode_job_body
        jobs = parse_jobs_android(boot) if boot else []
        jrecs = []
        for jid, j in enumerate(jobs):
            if not j:
                continue
            jb = decode_job_body(j.get("body", b""))
            if not jb:
                continue
            jrecs.append((jid, jb["hp_pct"], jb["mp_pct"], jb["str_pct"],
                          jb["spd_pct"], jb["vit_pct"], jb["int_pct"], jb["mnd_pct"]))
        with open(Path(out_dir) / "data" / "jobs.bin", "wb") as f:
            f.write(b"FJOB"); f.write(struct.pack("<I", len(jrecs)))
            for rec in jrecs:
                f.write(struct.pack("<H", rec[0]))
                f.write(struct.pack("<BBBBBBB", *(min(255, v) for v in rec[1:])))
        counts["jobs"] = len(jrecs)
        counts["equip"] = _bake_equip_rules(boot, chars, out_dir)
        counts["use"] = _bake_use_rules(boot, cs, out_dir, sm)
        counts["ability"] = _bake_ability_rules(boot, out_dir, sm)
    except Exception as e:
        print("[bake] menu data skipped:", e)
    return counts


def _bake_equip_rules(boot, chars, out_dir):
    """Bake ``data/equip.bin`` ("FEQP" v1): the data the equipment rules read
    (``docs/formats/equipment.md`` §1; asset_pipeline.md "FEQP").  Items of type 1..0x17
    and 0x19 (type, flags, job mask, the four sort stats, granted ability), every job's
    equip-type mask, equip class and six innate abilities, every character's dominant hand and lock mask
    (chara_set), every ability's slot cost, granted equip types and +0x12c flags."""
    from ..battle.actor import Item
    from ..items.parser import parse_items_android
    from ..jobs.progression import parse_job_records, parse_ability_defs
    if not boot:
        return 0
    irecs = []
    for iid, it in enumerate(parse_items_android(boot)):
        if not it or not it.get("body"):
            continue
        ib = Item.from_body(bytes(it["body"]))
        if not (1 <= ib.type <= 0x17 or ib.type == 0x19):
            continue
        irecs.append((iid, ib.type, ib.flags, ib.job_mask,
                      [ib.get(0x38 + 2 * k, "u16") & 0xff for k in range(4)], ib.ability))
    jobs = parse_job_records(boot)
    abil = parse_ability_defs(boot)
    with open(Path(out_dir) / "data" / "equip.bin", "wb") as f:
        f.write(b"FEQP"); f.write(struct.pack("<I", 1))
        f.write(struct.pack("<H", len(irecs)))
        for iid, typ, flags, jm, st, ab in irecs:
            f.write(struct.pack("<HBHI4BB", iid, typ, flags & 0xffff, jm & 0xffffffff, *st, ab & 0xff))
        f.write(struct.pack("<H", len(jobs)))
        for j in jobs:
            inn = (list(j.innate) + [0] * 6)[:6]
            f.write(struct.pack("<HIB6H", j.id, j.equip_type_mask & 0xffffffff, j.equip_class & 0xff,
                                *(a & 0xffff for a in inn)))
        f.write(struct.pack("<H", len(chars)))
        for c in chars:
            f.write(struct.pack("<HBB", c["id"], c.get("hand", 0) & 0xff, c.get("equip_lock", 0) & 0xff))
        f.write(struct.pack("<H", len(abil)))
        for a in abil:
            f.write(struct.pack("<HBIH", a.id, a.cost & 0xff, a.equip_types & 0xffffffff, a.flags12c & 0xffff))
    return len(irecs)


def _bake_ability_rules(boot, out_dir, sm=None):
    """Bake ``data/ability.bin`` ("FABJ" v2): the data the Ability / Job / Formation rules read
    (``docs/formats/ability_job.md`` section 1; asset_pipeline.md "FABJ").  The boot section 8
    level table as the game copies it (``*(GameClass+0x213f8)``: EXP thresholds, HP / MP /
    stat bases), every job record's in-memory fields (side, equip types and class, growth,
    cells, innate abilities, the 20 learn entries, menu order, flags) with its English name,
    and every ability record's fields (cells, family, rank, command, +0x1c equip types, +0x22
    / +0x24 flags, the two sort bytes, both modifier type/value pairs) with its English name."""
    from ..jobs.progression import parse_ability_defs, parse_job_records
    if not boot or len(boot) < 68:
        return 0
    t = [struct.unpack_from("<I", boot, i * 4)[0] for i in range(17)]
    levels = bytes(boot[t[8]:t[9]])
    jobs = parse_job_records(boot)
    abil = parse_ability_defs(boot)

    def _name(kind, i, fallback):
        nb = ((sm.name(kind, i, "en") if sm else "") or fallback or "").encode("utf-8")[:255]
        return struct.pack("<B", len(nb)) + nb

    with open(Path(out_dir) / "data" / "ability.bin", "wb") as f:
        f.write(b"FABJ"); f.write(struct.pack("<I", 2))
        f.write(struct.pack("<H", len(levels))); f.write(levels)
        f.write(struct.pack("<H", len(jobs)))
        for j in jobs:
            f.write(struct.pack("<HBIB", j.id, j.side_mask & 0xff, j.equip_type_mask & 0xffffffff, j.equip_class & 0xff))
            f.write(bytes((list(j.growth) + [0] * 7)[:7]))
            f.write(struct.pack("<B", j.base_slots & 0xff))
            f.write(bytes(((list(j.innate) + [0] * 6)[:6])))
            for e in (list(j.learn) + [None] * 20)[:20]:
                f.write(struct.pack("<hBh", e.threshold if e else 0, (e.kind if e else 0) & 0xff, e.ident if e else 0))
            f.write(struct.pack("<BB", j.menu_order & 0xff, j.flags & 0xff))
            f.write(_name("Job", j.id, j.name))
        f.write(struct.pack("<H", len(abil)))
        for a in abil:
            f.write(struct.pack("<HBbBBIHBBB", a.id, a.cost & 0xff, struct.unpack("<b", bytes([a.category & 0xff]))[0],
                                a.priority & 0xff, a.command & 0xff, a.equip_types & 0xffffffff, a.flags12c & 0xffff,
                                a.flags130 & 0xff, a.sort_group & 0xff, a.sort_flags & 0xff))
            f.write(struct.pack("<BBBB", a.mod1[0] & 0xff, a.mod1[1] & 0xff,
                                a.mod2[0] & 0xff, a.mod2[1] & 0xff))
            f.write(_name("PassiveAbility", a.id, a.name))
    return len(jobs)


def _bake_use_rules(boot, cs, out_dir, sm=None):
    """Bake ``data/use.bin`` ("FUSE" v2): the data the field item / magic rules read
    (``docs/formats/field_use.md`` §1; asset_pipeline.md "FUSE").  Every item's type, use
    category, item event, spell, use flags, +0x26 flags and +0x38 / +0x3a; the magic table
    (its size = GameClass+0x343e0) with the fields ``UseMagic`` / ``MakeList_Mgc`` read; every
    command's +0x1e / +0x20 / +0x2a / +0x2b / +0x2c; every ability's +0x10 / +0x16 / +0x18 /
    +0x24 / +0x14 / +0x15; the boot §10 spell links; each character's starting abilities and
    spells (chara_set section 2) and starting ability cells (the chara_set record's list).  Spells and commands carry their English names (the Magic page
    lists them)."""
    from ..abilities.parser import parse_magic_android
    from ..battle.actor import Item, Magic
    from ..battle.commands import parse_magic_links
    from ..characters.parser import parse_chara_set_android, parse_chara_start_learned
    from ..items.parser import parse_items_android
    from ..jobs.progression import parse_ability_defs, parse_command_defs
    if not boot:
        return 0
    irecs = []
    for iid, it in enumerate(parse_items_android(boot)):
        if not it or not it.get("body"):
            continue
        x = Item.from_body(bytes(it["body"]))
        irecs.append((iid, x.type, x.use_category, x.field_event, x.get(0x1c, "u16"), x.use_flags, x.flags,
                      x.get(0x38, "i16"), x.get(0x3a, "i16"), x.price))
    mags = parse_magic_android(boot)
    mrecs = []
    for sid, m in enumerate(mags):
        if not m or not m.get("body"):
            continue
        g = Magic.from_body(bytes(m["body"]))
        nm = (sm.name("Magic", sid, "en") if sm else "") or m.get("name", "")
        mrecs.append(((sid, g.b[0x10], g.b[0x11], g.b[0x19], g.b[0x20], g.get(0x22, "u16"))
                      + tuple(g.get(o, "i16") for o in (0x24, 0x26, 0x28, 0x2a, 0x2c, 0x34))
                      + (g.b[0x3c], g.b[0x3e], g.get(0x40, "u16"), g.get(0x42, "u16"), g.b[0x44]),
                      nm.encode("utf-8")[:255], g.price))
    cmds = parse_command_defs(boot)
    abil = parse_ability_defs(boot)
    links = parse_magic_links(boot)
    start = parse_chara_start_learned(cs) if cs else []
    slots = [list(c.get("abilities", [])) for c in parse_chara_set_android(cs)] if cs else []   # ReadStartData's ability cells
    with open(Path(out_dir) / "data" / "use.bin", "wb") as f:
        f.write(b"FUSE"); f.write(struct.pack("<I", 2))
        f.write(struct.pack("<H", len(irecs)))
        for r in irecs:
            f.write(struct.pack("<HBBHHHHhhI", r[0], r[1] & 0xff, r[2] & 0xff, r[3] & 0xffff, r[4], r[5] & 0xffff,
                                r[6] & 0xffff, r[7], r[8], r[9] & 0xffffffff))
        f.write(struct.pack("<HH", len(mags), len(mrecs)))
        for r, nb, price in mrecs:
            f.write(struct.pack("<HBBBBHhhhhhhBBHHB", *r))
            f.write(struct.pack("<I", price & 0xffffffff))
            f.write(struct.pack("<B", len(nb))); f.write(nb)
        f.write(struct.pack("<H", len(cmds)))
        for c in cmds:
            f.write(struct.pack("<HHIBBB", c.id, c.w1e & 0xffff, c.category_mask & 0xffffffff, c.side_mask & 0xff,
                                c.menu_sort & 0xff, c.menu_flags & 0xff))
            nb = ((sm.name("CommandAbility", c.id, "en") if sm else "") or c.name or "").encode("utf-8")[:255]
            f.write(struct.pack("<B", len(nb))); f.write(nb)
        f.write(struct.pack("<H", len(abil)))
        for a in abil:
            f.write(struct.pack("<HBBHBBB", a.id, a.cost & 0xff, a.command & 0xff, a.rank & 0xffff, a.flags130 & 0xff,
                                a.category & 0xff, a.priority & 0xff))
        f.write(struct.pack("<H", len(links)))
        for a, b in links:
            f.write(struct.pack("<HH", a, b))
        f.write(struct.pack("<H", len(start)))
        for i, (ab, mg) in enumerate(start):
            sl = [a for a in (slots[i] if i < len(slots) else []) if a > 0]
            for lst in (ab, mg, sl):
                f.write(struct.pack("<B", len(lst))); f.write(struct.pack(f"<{len(lst)}H", *lst))
    return len(irecs)


def _bake_battle_chars(files, out_dir):
    """Bake ``data/btlchr.bin`` ("FBCH" v1) and return the battle sheets it needs.

    What draws a party member or a party-style monster in battle (DEC, FFOracle
    ``docs/formats/animations.md``, ``docs/development/engine_notes_0_16.md`` §3):

    * the ``btlanm_sp.dat`` bank-0 records (``MtxAnmData``: sprite rectangles,
      animations of loops and keys of parts) -- the engine evaluates them like
      ``MtxAnmData::Draw``;
    * per job (boot §6 ``+0x11 + v`` model, ``+0x14 + v`` record; v = chara_set byte
      173) and per character (chara_set byte 186 own model, 187 own palette, 189
      own record, 190 job palette, 173 variant) -- ``BattleClass::ReadBtlPlayerModel``
      c:79170;
    * per monster the bank-0 record + 1 for party-style models >= 512
      (body[59]; ``SetBtlEnemyModel`` c:79285).

    Returns ``{(img, palette)}``: every ``fldchr`` sheet those rules can load
    (job sheets with every palette file present, own sheets, the Toad / Mini
    models 2 / 4, party-style monsters)."""
    sheets = set()

    def _get(nm):
        return files.get(nm) if hasattr(files, "get") else (files[nm] if nm in files else None)

    def _sheet(model, pal):
        # LoadCharaImage falls back to palette 0 when fldchr{model}_{pal} is missing;
        # FFSmith's spriteTex does the same, so only bake the files that exist.
        if f"fldchr{model}_{pal}.png" in files:
            sheets.add((model, pal))
        elif f"fldchr{model}_0.png" in files:
            sheets.add((model, 0))
    try:
        from ..effects.archive import Archive, AnmRecord, anm_record_end
        from ..jobs.parser import parse_jobs_android
        from ..characters.parser import parse_chara_set_android
        from ..ports.android import monster_records
        anm, boot, cs = _get("btlanm_sp.dat"), _get("boot_data.dat"), _get("chara_set.dat")
        if not (anm and boot and cs):
            print("[bake] battle characters skipped: needs btlanm_sp.dat, boot_data.dat, chara_set.dat")
            return sheets
        arc = Archive(anm)
        recs = []
        for e in range(arc.entry_count(0)):
            raw, off = arc.record(0, e)
            recs.append(AnmRecord.parse(raw, off, anm_record_end(arc, 0, e)))
        jobs = [(j.get("id", i), j.get("body", b"")) for i, j in enumerate(parse_jobs_android(boot)) if j]
        chars = [c for c in parse_chara_set_android(cs) if c]
        mons = [(r["id"], boot[r["body_offset"] + 59]) for r in monster_records(boot) if r["model"] >= 512]

        out = bytearray(b"FBCH")
        out += struct.pack("<HH", 1, len(recs))
        for r in recs:
            out += struct.pack("<H", len(r.sprites))
            for _img, u, v, w, h in r.sprites:
                out += struct.pack("<HHHH", u & 0xffff, v & 0xffff, w & 0xffff, h & 0xffff)
            out += struct.pack("<H", len(r.anims))
            for nk, fk, nl, fl in r.anims:
                out += struct.pack("<B", nl)
                for st, en, lim in r.loops[fl:fl + nl]:
                    out += struct.pack("<hhh", st, en, lim)
                out += struct.pack("<H", nk)
                for dur, np_, fp in r.keys[fk:fk + nk]:
                    out += struct.pack("<hB", dur, max(0, np_))
                    for spr, x, y, _u6, _u8, orient, _col, _rot in r.parts[fp:fp + max(0, np_)]:
                        out += struct.pack("<hhhB", spr, x, y, orient & 0xff)
        out += struct.pack("<H", len(jobs))
        for jid, b in jobs:
            g = tuple(b[1:5]) if len(b) >= 5 else (0, 0, 0, 0)
            out += struct.pack("<HBBBB", jid & 0xffff, *g)
            for m in (g[0], g[2]):
                if m:
                    for p in range(16):
                        if f"fldchr{m}_{p}.png" in files:
                            sheets.add((m, p))
        out += struct.pack("<H", len(chars))
        for c in chars:
            model, pal_own, rec_own, pal_job, var = (c.get("f186", 0), c.get("f187", 0), c.get("f189", 0),
                                                     c.get("f190", 0), c.get("f173", 0))
            out += struct.pack("<HHBBBB", c["id"] & 0xffff, model & 0xffff, pal_own & 0xff, rec_own & 0xff,
                               pal_job & 0xff, var & 0xff)
            if model:
                _sheet(model, pal_own)
            for m in (2, 4):                                  # Toad / Mini (status 0x20 / 0x10)
                _sheet(m, pal_job)
        out += struct.pack("<H", len(mons))
        for mid, sub in mons:
            out += struct.pack("<HB", mid & 0xffff, sub & 0xff)
        for r in monster_records(boot):
            if r["model"] >= 512:
                _sheet(r["model"] - 512, r["variant"])
        with open(Path(out_dir) / "data" / "btlchr.bin", "wb") as f:
            f.write(bytes(out))
    except Exception as e:
        print("[bake] battle characters skipped:", e)
    return sheets


def _bake_battle_effects(files, out_dir):
    """Bake what FFSmith needs to pose actors with the original battle effects
    (FFOracle ``docs/formats/battle_presentation.md``):

    * ``data/btlefc.bin`` -- ``btlefc_sp.dat`` byte for byte (the effect archive;
      layout ``docs/formats/effects.md`` §1.1).  FFSmith evaluates the layers bound to
      actors (``SetViewParam``'s object writes, ARM-verified);
    * ``data/btlact.bin`` ("FBAC" v1) -- per item ``+0x56`` motion, ``+0x58`` hit effect,
      ``+0x5a`` variant (``PlayAttackMotion`` / ``PlayAttackEffect``) and per spell
      ``+0x10`` start effect, ``+0x46`` target effect, ``+0x4e`` variant, ``+0x56`` flags
      (``PlayMagicStartEffect`` / ``PlayTargetMagicEffect``), from the
      ``GameClass::LoadItemData`` / ``LoadMagicData`` structs.

    Returns ``{"effects": bytes written, "items": n, "magic": n}``."""
    counts = {"effects": 0, "items": 0, "magic": 0}

    def _get(nm):
        return files.get(nm) if hasattr(files, "get") else (files[nm] if nm in files else None)
    try:
        efc = _get("btlefc_sp.dat")
        if efc:
            with open(Path(out_dir) / "data" / "btlefc.bin", "wb") as f:
                f.write(bytes(efc))
            counts["effects"] = len(efc)
        boot = _get("boot_data.dat")
        if not boot:
            print("[bake] battle effect tables skipped: needs boot_data.dat")
            return counts
        from ..items.parser import parse_items_android
        from ..abilities.parser import parse_magic_android
        from ..battle.actor import Item, Magic
        items, magic = [], []
        for iid, it in enumerate(parse_items_android(boot)):
            if it and it.get("body"):
                x = Item.from_body(it["body"])
                items.append((iid, x.get(0x56, "i16"), x.get(0x58, "i16"), x.get(0x5a, "i16")))
        for mid, m in enumerate(parse_magic_android(boot)):
            if m and m.get("body"):
                x = Magic.from_body(m["body"])
                magic.append((mid, x.b[0x10], x.get(0x46, "i16"), x.b[0x4e], x.get(0x56, "u16")))
        out = bytearray(b"FBAC")
        out += struct.pack("<HH", 1, len(items))
        for iid, mot, hit, var in items:
            out += struct.pack("<Hhhh", iid & 0xffff, mot, hit, var)
        out += struct.pack("<H", len(magic))
        for mid, start, tgt, var, flags in magic:
            out += struct.pack("<HBhBH", mid & 0xffff, start & 0xff, tgt, var & 0xff, flags & 0xffff)
        with open(Path(out_dir) / "data" / "btlact.bin", "wb") as f:
            f.write(bytes(out))
        counts["items"], counts["magic"] = len(items), len(magic)
    except Exception as e:
        print("[bake] battle effects skipped:", e)
    return counts


def _bake_messages(files, out_dir, banks):
    """Bake text/msg{N}.bin for each area bank N (= map group)."""
    total = 0
    for bank in sorted(set(banks)):
        msgs = _read_msg_bank(files, bank)
        if not msgs:
            continue
        with open(Path(out_dir) / "text" / f"msg{bank}.bin", "wb") as f:
            f.write(b"FMS2"); f.write(struct.pack("<I", len(msgs)))
            for mid, text in sorted(msgs.items()):
                b = text.encode("utf-8")
                f.write(struct.pack("<II", mid, len(b))); f.write(b)
        names = _read_msg_bank(files, bank, 3)
        with open(Path(out_dir) / "text" / f"names{bank}.bin", "wb") as f:
            f.write(b"FMS2"); f.write(struct.pack("<I", len(names)))
            for mid, name in sorted(names.items()):
                b = name.encode("utf-8")
                f.write(struct.pack("<II", mid, len(b))); f.write(b)
        total += len(msgs)
    return total


def _bake_font(out_dir):
    try:
        from PIL import Image, ImageFont, ImageDraw
        import glob as _glob
        cands = (_glob.glob("/usr/share/fonts/**/DejaVuSansMono.ttf", recursive=True)
                 or _glob.glob("/usr/share/fonts/**/*Mono*.ttf", recursive=True))
        font = ImageFont.truetype(cands[0], 12) if cands else ImageFont.load_default()
        cols, cw, ch = _FONT_COLS, _FONT_CW, _FONT_CH
        n = _FONT_LAST - _FONT_FIRST
        rows = (n + cols - 1) // cols
        atlas = Image.new("RGBA", (cols * cw, rows * ch), (0, 0, 0, 0))
        d = ImageDraw.Draw(atlas)
        for c in range(_FONT_FIRST, _FONT_LAST):
            gx = ((c - _FONT_FIRST) % cols) * cw
            gy = ((c - _FONT_FIRST) // cols) * ch
            d.text((gx, gy - 1), chr(c), font=font, fill=(255, 255, 255, 255))
        _write_tex(Path(out_dir) / "text" / "font.tex", atlas.width, atlas.height, atlas.tobytes())
        with open(Path(out_dir) / "text" / "font.meta", "wb") as f:
            f.write(b"FMET")
            f.write(struct.pack("<HHHHH", cw, ch, cols, _FONT_FIRST, n))
        return True
    except Exception as e:
        print("[bake] font skipped:", e); return False




def _pstr_at_content(data, needle):
    """Extract the length-prefixed (u8) string in `data` that STARTS with `needle`."""
    nb = needle.encode("utf-8"); idx = data.find(nb)
    if idx < 1:
        return None
    L = data[idx - 1]
    if 0 < L <= 255 and idx + L <= len(data):
        try:
            st = data[idx:idx + L].decode("utf-8")
            if st.startswith(needle):
                return st
        except Exception:
            return None
    return None


def _bake_intro(files, out_dir):
    """Bake the New Game intro strings (data/intro.bin): the prologue crawl + chapter label,
    extracted by content from msg0.msd (slot indices drift, so we match on text)."""
    msd = files["msg0.msd"] if "msg0.msd" in files else b""
    prologue = (_pstr_at_content(msd, "In an age long past") or "") if msd else ""
    chapter = (_pstr_at_content(msd, "Prologue") or "Prologue") if msd else "Prologue"
    pb = prologue.encode("utf-8"); cb = chapter.encode("utf-8")
    with open(Path(out_dir) / "data" / "intro.bin", "wb") as f:
        f.write(b"FINT")
        f.write(struct.pack("<H", len(pb))); f.write(pb)
        f.write(struct.pack("<H", len(cb))); f.write(cb)
    return 1 if prologue else 0



def _bake_sprite_geo(files, out_dir):
    """Bake per-sprite field geometry (data/spritegeo.bin, magic ``FSG2``) so
    FFSmith draws object sprites (doors / crystals / chests / effects) with their
    REAL frames instead of the hardcoded 48x48 character grid or a mis-keyed
    field_anm sub-rect.

    Geometry is keyed by sprite IMG id (``fldchrN``) from the per-sheet
    classification table (``ffd/animation/sheet_anim.py`` -> ``data/sheet_anim.json``):
    there are ~218 sheets but only ~63 field_anm entries, so the old entry-indexed
    seed mis-aligned every object.  Modes -> code: char(0, 48x48 grid path, no geo),
    static(1, whole opaque bbox; isObject 1=frame0 / 2=loop), grid(2, in-sheet frame strip / effect boxes),
    multifile(3, frames are sibling ``fldchr{img}_{k}`` textures), special(4, left
    on the grid path).  Optional ``sprite_grid.json`` overrides still merge on top.
    """
    from ..animation.sheet_anim import load_table
    table = {}
    if "sheet_anim.json" in files:
        try:
            table = json.loads(files["sheet_anim.json"].decode("utf-8"))
        except Exception:
            table = {}
    if not table:
        data_path = Path(__file__).resolve().parents[2] / "data" / "sheet_anim.json"
        table = load_table(str(data_path))
    _MODE = {"char": 0, "static": 1, "grid": 2, "multifile": 3, "special": 4,
             "battlechar": 5, "directional": 6}
    geo = {}
    for key, rec in table.items():
        m = re.match(r"fldchr(\d+)$", key)
        if not m:
            continue
        img = int(m.group(1))
        mode = rec.get("mode", "static")
        code = _MODE.get(mode, 1)
        if mode in ("char", "battlechar"):  # both use the 48x48 grid path, not a field object
            geo[img] = {"mode": code, "isObject": 0, "px": 0, "py": 0, "frames": []}
            continue
        if mode == "multifile":
            if rec.get("frames"):          # explicit per-file crop (e.g. airship cell)
                frames = [list(map(int, f)) for f in rec["frames"]]
            else:
                szs = rec.get("frame_sizes") or [rec.get("size", [0, 0])]
                frames = [[0, 0, int(w), int(h)] for (w, h) in szs]
        else:
            frames = [list(map(int, f)) for f in rec.get("frames", [])]
            if not frames:
                w, h = rec.get("size", [0, 0])
                frames = [[0, 0, int(w), int(h)]]
        f0 = frames[0]
        # isObject tri-state: 0 = not an object (char grid path), 1 = object shown
        # at frame 0 (doors/chests/props -- state sheets, no auto-cycle), 2 = object
        # that loops its frames (ambient effects: fire/flames -- "anim" in the table).
        is_obj = (0 if mode in ("char", "battlechar", "special")
                  else (2 if rec.get("anim") else 1))
        # Anchor: the table carries the FFD part-offset (whole objects) or a
        # centre-bottom default; the engine draws at (tile-centre+px, tile-bottom+py).
        px = int(rec.get("px", -(f0[2] // 2)))
        py = int(rec.get("py", -f0[3]))
        geo[img] = {"mode": code, "isObject": is_obj,
                    "px": px, "py": py, "frames": frames}
    # merge legacy manual overrides (Animation tab authoring)
    if "sprite_grid.json" in files:
        try:
            ov = json.loads(files["sprite_grid.json"].decode("utf-8"))
            for k, v in ov.items():
                g = geo.setdefault(int(k),
                                   {"mode": 1, "isObject": 0, "px": 0, "py": 0,
                                    "frames": [[0, 0, 0, 0]]})
                if "isObject" in v:
                    g["isObject"] = int(v["isObject"])
                if "px" in v:
                    g["px"] = int(v["px"])
                if "py" in v:
                    g["py"] = int(v["py"])
                if all(kk in v for kk in ("fx", "fy", "fw", "fh")):
                    g["frames"] = [[int(v["fx"]), int(v["fy"]),
                                    int(v["fw"]), int(v["fh"])]]
                    if g["mode"] == 0:
                        g["mode"] = 1
        except Exception:
            pass
    with open(Path(out_dir) / "data" / "spritegeo.bin", "wb") as f:
        f.write(b"FSG2")
        f.write(struct.pack("<H", len(geo)))
        for img in sorted(geo):
            g = geo[img]
            frames = g["frames"][:255]
            f.write(struct.pack("<HBBhhH", img, g["mode"], g["isObject"],
                                g["px"], g["py"], len(frames)))
            for (x, y, w, h) in frames:
                f.write(struct.pack("<hhHH", int(x), int(y), int(w), int(h)))
    return len(geo)


def _bake_common_events(files, out_dir):
    """data/common_events.ffmap: the shared CallEvent pool (map 10000, named by
    field_constant.dat @0x8d; FieldClass::LoadCommonEvent).  Identical in every
    group, event-only (no tile layers) — baked once as a 1x1 FFM4 shell."""
    for (g, p, mid, raw) in iter_android_maps(files):
        if mid != 10000:
            continue
        events = _build_events(raw)
        if not events:
            return 0
        shell = {"w": 1, "h": 1, "layers": [], "_event": b""}
        _write_ffmap(Path(out_dir) / "data" / "common_events.ffmap", shell, None, None, events,
                     None)
        return len(events)
    return 0


def _bake_start(files, out_dir):
    """data/start.bin (FSTR): the New Game start table from boot_data scenario
    section 1 (GameClass::LoadScenarioData).  One record per story bank:
    u16 map, u8 x, u8 y, u8 before_story.  New Game = record 0."""
    if "boot_data.dat" not in files:
        return 0
    from ..boot.scenario import parse_scenario_android
    recs = parse_scenario_android(files["boot_data.dat"])
    if not recs:
        return 0
    with open(Path(out_dir) / "data" / "start.bin", "wb") as f:
        f.write(b"FSTR")
        f.write(struct.pack("<H", len(recs)))
        for r in recs:
            f.write(struct.pack("<HBBB", r["map"] & 0xFFFF, r["x"] & 0xFF,
                                r["y"] & 0xFF, r["before_story"] & 0xFF))
    return len(recs)


def _bake_encounters(files, out_dir):
    """Bake form.bin (BattleClass::LoadFormation, c:103535) -> data/encounters.bin.

    FENC (LE): "FENC" u8 n_banks; per bank: u8 bank, u16 n_recs; per rec:
    u16 formation_id, u8 no_escape, i16 battle_script, u8 n_enemies x
    { u16 enemy_id, i16 x, i16 y, u8 flags }, u8 n_entries x
    { u8 slot, u8 value, i16 param }.
    """
    from ..formats.form_bin import parse_form_bin_android
    raw = files.get("form.bin") if hasattr(files, "get") else (
        files["form.bin"] if "form.bin" in files else None)
    if not raw:
        print("[bake] form.bin missing -- no encounters baked")
        return 0
    banks = parse_form_bin_android(raw)
    n = 0
    with open(Path(out_dir) / "data" / "encounters.bin", "wb") as f:
        f.write(b"FENC")
        f.write(struct.pack("<B", len(banks)))
        for bank in sorted(banks):
            recs = banks[bank]
            f.write(struct.pack("<BH", bank, len(recs)))
            for fid in sorted(recs):
                r = recs[fid]
                f.write(struct.pack("<HBh", fid, r["no_escape"] & 0xFF,
                                    r["battle_script"]))
                f.write(struct.pack("<B", len(r["enemies"])))
                for e in r["enemies"]:
                    f.write(struct.pack("<HhhB", e["enemy_id"] & 0xFFFF,
                                        e["x"], e["y"], e["flags"] & 0xFF))
                f.write(struct.pack("<B", len(r["entries"])))
                for m in r["entries"]:
                    f.write(struct.pack("<BBh", m["slot"] & 0xFF,
                                        m["value"] & 0xFF, m["param"]))
                n += 1
    return n


def _bake_audio(files, out_dir):
    """Transcode the Android Ogg Vorbis BGM (bank 0) + SFX (bank 2) to IMA-ADPCM
    WAV into <out>/audio/, and bake the per-BGM loop-flag table into data/audio.bin.

    IMA-ADPCM WAV (~2x the OGG, vs ~9x for raw PCM) is decoded natively by SDL2's
    SDL_LoadWAV, so FFSmith needs no OGG decoder and no new deps.  See
    [[ffd_android_audio]]: ReserveBGM(id) -> audio/snd0_{id}.wav (looped per
    bgm_loop.dat), ReserveSE(id) -> audio/snd2_{id}.wav.  bgm_loop.dat = BE u16
    count + one loop-flag byte per BGM index (nonzero = loop the whole track).
    audio.bin (FAUD): magic + u16 loop_count + loop_count flag bytes.

    Requires ffmpeg on PATH at bake time; if absent, audio is skipped (warned).
    """
    import re as _re, shutil as _sh, subprocess as _sp, tempfile as _tf, os as _os
    adir = Path(out_dir) / "audio"
    adir.mkdir(parents=True, exist_ok=True)
    ffmpeg = _sh.which("ffmpeg")
    rx = _re.compile(r"^snd([02])_(\d+)\.ogg$", _re.IGNORECASE)
    names = [n for n in files if rx.match(Path(n).name)]
    n_bgm = n_sfx = 0
    if ffmpeg:
        root = getattr(files, "root", None)
        for name in names:
            base = Path(name).name
            m = rx.match(base)
            src = str(Path(root) / base) if root is not None else None
            tmp = None
            if not src or not _os.path.exists(src):
                tmp = _tf.NamedTemporaryFile(suffix=".ogg", delete=False)
                tmp.write(files[name]); tmp.close(); src = tmp.name
            dst = str(adir / (base[:-4] + ".wav"))
            try:
                _sp.run([ffmpeg, "-y", "-v", "error", "-i", src,
                         "-acodec", "adpcm_ima_wav", dst], check=True)
                if m.group(1) == "0":
                    n_bgm += 1
                else:
                    n_sfx += 1
            except Exception:
                pass
            finally:
                if tmp:
                    _os.unlink(tmp.name)
    else:
        print("[bake] WARNING: ffmpeg not found on PATH; audio NOT baked. "
              "Install ffmpeg and re-bake to enable music/SFX.")
    loop = b""
    if "bgm_loop.dat" in files:
        raw = files["bgm_loop.dat"]
        if len(raw) >= 2:
            cnt = (raw[0] << 8) | raw[1]
            loop = bytes(raw[2:2 + cnt])
    with open(Path(out_dir) / "data" / "audio.bin", "wb") as f:
        f.write(b"FAUD")
        f.write(struct.pack("<H", len(loop)))
        f.write(loop)
    return {"bgm": n_bgm, "sfx": n_sfx, "bgm_loop": len(loop),
            "format": "adpcm_ima_wav" if ffmpeg else "none",
            "se": {"decide": 1, "success": 2, "error": 3}}


def bake(obb_path=None, out_dir=".", *, proper_dir=None, limit=None, only=None,
         src_files=None):
    if src_files is not None:
        files = src_files; source_name = "files"
    elif proper_dir is not None:
        files = _FolderFiles(proper_dir); source_name = Path(proper_dir).name
    elif obb_path is not None:
        files = load_obb_as_dict(obb_path, mode="proper"); source_name = Path(obb_path).name
    else:
        raise ValueError("bake() needs obb_path, proper_dir, or src_files")

    capk = parse_capk(files["capk.dat"]) if "capk.dat" in files else None

    out = Path(out_dir)
    (out / "maps").mkdir(parents=True, exist_ok=True)
    (out / "tex").mkdir(parents=True, exist_ok=True)
    (out / "sprites").mkdir(parents=True, exist_ok=True)
    (out / "text").mkdir(parents=True, exist_ok=True)
    (out / "ui").mkdir(parents=True, exist_ok=True)
    (out / "data").mkdir(parents=True, exist_ok=True)

    manifest = {"version": BUNDLE_VERSION, "source": source_name,
                "collision": bool(capk), "maps": [], "tilesheets": [], "sprites": []}
    # chip-animation table (per-tileset animated chips; FieldClass::GetUpdateChipID).
    chipanim = parse_capk_anim(files["capk.dat"]) if "capk.dat" in files else {}
    with open(out / "data" / "chipanim.bin", "wb") as f:
        f.write(b"FCAN"); f.write(struct.pack("<I", len(chipanim)))
        for _mc in sorted(chipanim):
            _lst = chipanim[_mc]
            f.write(struct.pack("<HH", _mc, len(_lst)))
            for _inner, _typ, _frames, _speed in _lst:
                f.write(struct.pack("<HBBB", _inner, _typ, _frames, _speed))
    manifest["chipanim"] = sum(len(v) for v in chipanim.values())
    # chip floor-attribute table (damage floors etc.; FieldClass::GetFloorAttributeOfChara).
    chipfloor = parse_capk_floor(files["capk.dat"]) if "capk.dat" in files else {}
    with open(out / "data" / "chipfloor.bin", "wb") as f:
        f.write(b"FCFL"); f.write(struct.pack("<I", len(chipfloor)))
        for _mc in sorted(chipfloor):
            _rows = chipfloor[_mc]
            f.write(struct.pack("<HH", _mc, len(_rows)))
            for _inner, _fl in _rows:
                f.write(struct.pack("<HB", _inner, _fl & 0xff))
    manifest["chipfloor"] = sum(len(v) for v in chipfloor.values())
    # capk.dat verbatim: FFSmith runs LoadChipAttribute on it (formats/maps.md "Chips").
    # chipfloor.bin above stays for older engines; its "floor attribute" is the terrain
    # battle background, not a damage floor (contradictions #64).
    if "capk.dat" in files:
        with open(out / "data" / "capk.bin", "wb") as f:
            f.write(bytes(files["capk.dat"]))
    needed_tex = set()
    groups_seen = set()
    needed_sprites = set()
    n = 0
    for (g, p, mid, raw) in iter_android_maps(files):
        key = f"g{g}_p{p}_m{mid}"
        if only and key != only:
            continue
        parsed = parse_android_map_chunk(raw)
        if not parsed:
            continue
        end_field = parsed.get("end_field", 0)
        if 0 < end_field <= len(raw):
            parsed["_event"] = raw[end_field:]
        engine = parse_android_map_engine(raw) if len(raw) > 30 else None
        pass_grid = _build_pass_grid(parsed, engine, capk)
        events = _build_events(raw)
        for ev in events:
            if ev["img"] > 0: needed_sprites.add((ev["img"], ev["var"]))
        _write_ffmap(out / "maps" / f"{key}.ffmap", parsed, engine, pass_grid, events,
                     _map_info(raw))
        groups_seen.add(g)

        s0 = (engine["mc_id_slot0"], engine["variant_slot0"]) if engine else (-1, 0)
        s1 = (engine["mc_id_slot1"], engine["variant_slot1"]) if engine else (-1, 0)
        for (mc, v) in (s0, s1):
            if mc is not None and mc >= 0:
                needed_tex.add((mc, v))
        manifest["maps"].append({
            "id": key, "file": f"maps/{key}.ffmap",
            "w": parsed["w"], "h": parsed["h"], "n_layers": parsed["n_layers"],
            "slot0": [int(s0[0]), int(s0[1])], "slot1": [int(s1[0]), int(s1[1])],
            "events": len(events)})
        n += 1
        if limit and n >= limit:
            break

    baked_tex = set()
    for (mc, v) in sorted(needed_tex):
        res = _load_tex_rgba(files, mc, v)
        if res is None:
            continue
        w, h, resolved_v, rgba = res
        stem = f"mc{mc}_{resolved_v}"
        if stem in baked_tex:
            continue
        _write_tex(out / "tex" / f"{stem}.tex", w, h, rgba)
        baked_tex.add(stem)
        manifest["tilesheets"].append({"stem": stem, "w": w, "h": h})

    # battle: party / party-style monster sheets + data/btlchr.bin (FBCH)
    battle_sheets = _bake_battle_chars(files, out)
    needed_sprites |= battle_sheets
    manifest["battle_sheets"] = len(battle_sheets)
    efc_counts = _bake_battle_effects(files, out)
    manifest["battle_effects"] = efc_counts

    baked_sprites = set()
    for (img, var) in sorted(needed_sprites):
        from PIL import Image as _Img
        rgba = None; w = h = 0
        for nm in (f"fldchr{img}_{var}.png", f"fldchr{img}_0.png", f"fldchr{img}.png"):
            if nm in files:
                im = _Img.open(io.BytesIO(files[nm])).convert("RGBA")
                w, h, rgba = im.width, im.height, im.tobytes(); break
        if rgba is None: continue
        stem = f"fldchr{img}_{var}"
        if stem in baked_sprites: continue
        _write_tex(out / "sprites" / f"{stem}.tex", w, h, rgba)
        baked_sprites.add(stem)
        manifest["sprites"].append({"stem": stem, "img": img, "var": var, "w": w, "h": h})

    n_msgs = _bake_messages(files, out, groups_seen)
    has_font = _bake_font(out)
    ui_imgs = _bake_ui(files, out)
    menu_counts = _bake_menu_data(files, out)
    _bake_intro(files, out)
    manifest["start"] = _bake_start(files, out)
    manifest["encounters"] = _bake_encounters(files, out)
    manifest["common_events"] = _bake_common_events(files, out)
    _bake_sprite_geo(files, out)
    manifest["audio"] = _bake_audio(files, out)
    # field_constant.dat verbatim -> data/field_constant.bin (NPC movement
    # timing: walk-duration table @0x37 by speed, wander-wait table @0x42 by
    # frequency; CalcCharaAnimeSpeed c:118074 / SetCharaAction c:117759).
    if "field_constant.dat" in files:
        with open(out / "data" / "field_constant.bin", "wb") as f:
            f.write(bytes(files["field_constant.dat"]))
    manifest["text"] = {"messages": n_msgs, "font": has_font,
                        "banks": sorted(groups_seen)}
    manifest["ui"] = ui_imgs
    manifest["menu_data"] = menu_counts

    with open(out / "manifest.json", "w") as f:
        json.dump(manifest, f, indent=2)
    return manifest
# (end of ffsmith_bake.py)

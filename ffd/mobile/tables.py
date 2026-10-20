"""FFL Mobile master data — ``boot_data.dat`` decoded the way the jar decodes it.

Every layout here is transcribed from the Mobile game's own loaders
(``j`` = decompile ``class_20``: ``method_853`` items, ``method_938`` magic,
``method_945`` abilities, ``method_943`` commands, ``method_941`` jobs,
``method_947`` §6, ``method_936`` monsters, ``method_951`` chapters,
``method_1117`` / ``method_1143`` map / chip pack directories, ``method_1134``
help pages, ``method_933`` §14 string pairs) and verified record-for-record
against the objects the original code builds in memory, under the JVM oracle
(``tools/mobile_oracle.py tables``; HIGH).

Readers (all big-endian): ``s8`` = ``method_1030`` (signed byte), ``u8`` =
``method_1031``, ``s16`` = ``method_1032`` (signed), ``s32`` = ``method_1033``,
``pstr`` = ``method_1034`` (u8 length + bytes), ``u24`` = ``s16 & 0xffff |
u8 << 16`` (the jar's 3-byte composites).

The record bodies have the same byte layout as the Android bodies FFOracle
already maps (magic 54, ability 24, command 25, item 54, job 126, monster 64 —
``battle_resolution.md`` §3, ``job_progression.md`` §1), so
:func:`body_offsets` lets the Android field names be applied to Mobile data;
the Java adds the exact widths and **signedness** the Mobile code reads.

Mobile boot_data sections vs Android (HIGH, from the loaders):

====  =========================================  =================
§     Mobile content (TOC byte offset)            Android section
====  =========================================  =================
0     chapter table (``method_951``)  @0          — (Android has none)
1     magic, body 54 (``method_938``) @4           §2
2     abilities, body 24 (``method_945``) @8       §3
3     command abilities, body 25 (``method_943``) @12  §4
4     items 640, body 54 (``method_853``) @16      §5
5     jobs, body 126 (``method_941``) @20          §6
6     9-byte records keyed by id (``method_947``) @24  (§7/§8 region)
7     level table, 9-byte rows (``field_994``) @28  §8 rows
8     monsters, body 64 (``method_936``) @32       §9
9     map pack directory (``method_1117``) @36     —
10    raw blob → ``j.field_1042``                  —
11    help pages (``method_1134``) @44             —
12    chip pack directory (``method_1143``) @48    §12 (preload packs)
13    raw blob → ``j.field_1075``
14    location name pairs (``method_933``) @56 → ``i.method_301``
15–18 raw blobs → ``field_1041/1044/1045/1046`` (18 = field constants)
19    field-chara animation records → ``field_1043`` (``ffd.mobile.field_chara``)
20    field-chara motion sets → ``field_1047`` (``ffd.mobile.field_chara``)
====  =========================================  =================
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

SECTION_LABELS = {
    0: "chapter table (method_951): 4 names, flags, ids; the current chapter's 46-byte detail block",
    1: "magic / actions, body 54 (method_938) — Android §2",
    2: "abilities, body 24 (method_945) — Android §3",
    3: "command abilities, body 25 (method_943) — Android §4",
    4: "items (640), body 54 (method_853) — Android §5",
    5: "jobs, body 126 (method_941) — Android §6",
    6: "9-byte records keyed by id (method_947 / method_949)",
    7: "level table: u16 count?, 9-byte rows (HP u16, MP u16, base stat u8, EXP s32)",
    8: "monsters, name + body 64, 0xff = empty slot (method_936) — Android §9",
    9: "map pack directory (method_1117): map id -> mpk{n}.dat offset/size",
    10: "raw blob (j.field_1042)",
    11: "help pages (method_1134): groups of pascal strings, 17 lines per page",
    12: "chip pack directory (method_1143): chip-set id -> cpk{n}.dat offset/size",
    13: "raw blob (j.field_1075)",
    14: "location name pairs (method_933) -> FieldClass.method_301",
    15: "raw blob (j.field_1041)",
    16: "raw blob (j.field_1044)",
    17: "raw blob (j.field_1045)",
    18: "field constants (j.field_1046 = i.field_437): u8 NPC speed range at 49 / 51, s16 map id range at 136 / 138",
    19: "field-chara animation records (j.field_1043): BE s32 TOC -> class_18 blobs (ffd.mobile.field_chara)",
    20: "field-chara motion sets (j.field_1047 = i.field_438): 2-byte head, 9-byte sets (ffd.mobile.field_chara)",
}

#: TOC byte offset of each record table
TOC = {"chapters": 0, "magic": 4, "abilities": 8, "commands": 12, "items": 16, "jobs": 20,
       "sec6": 24, "levels": 28, "monsters": 32, "map_packs": 36, "help": 44, "chip_packs": 48,
       "names": 56}

_SIZES = {"s8": 1, "u8": 1, "s16": 2, "s32": 4, "u24": 3}


class Cursor:
    """The jar's sequential big-endian reader (``method_1028`` .. ``method_1035``)."""

    def __init__(self, data: bytes, pos: int = 0):
        self.d = data
        self.p = pos

    def s8(self):
        v = self.d[self.p]; self.p += 1
        return v - 256 if v & 0x80 else v

    def u8(self):
        v = self.d[self.p]; self.p += 1
        return v

    def s16(self):
        v = (self.d[self.p] << 8) | self.d[self.p + 1]; self.p += 2
        return v - 0x10000 if v & 0x8000 else v

    def s32(self):
        v = int.from_bytes(self.d[self.p:self.p + 4], "big", signed=True); self.p += 4
        return v

    def u24(self):
        return (self.s16() & 0xFFFF) | (self.u8() << 16)

    def pstr(self) -> str:
        n = self.d[self.p]
        s = bytes(self.d[self.p + 1:self.p + 1 + n]).decode("cp932", errors="replace")
        self.p += 1 + n
        return s

    def pstr16(self) -> str:
        n = (self.d[self.p] << 8) | self.d[self.p + 1]
        s = bytes(self.d[self.p + 2:self.p + 2 + n]).decode("cp932", errors="replace")
        self.p += 2 + n
        return s

    def read(self, kind: str):
        return getattr(self, kind)()


def be32(d: bytes, p: int) -> int:
    return int.from_bytes(d[p:p + 4], "big", signed=True)


def section(boot: bytes, idx: int) -> bytes:
    """Raw section ``idx`` (``method_940``: TOC[idx] .. TOC[idx + 1])."""
    a, b = be32(boot, idx * 4), be32(boot, idx * 4 + 4)
    return boot[a:b]


# --------------------------------------------------------------------------
# Record layouts in read order: (decompile field, kind). "f[i]" = array slot.
# --------------------------------------------------------------------------
#: items — class_9 / ``k`` (method_853); 640 slots, no empty-slot sentinel
ITEM = [("field_256", "pstr"), ("field_257", "pstr"),
        ("field_258", "s8"), ("field_259", "s32"), ("field_260", "s8"), ("field_261", "u8"),
        ("field_262", "s16"), ("field_263", "s16"), ("field_264", "u8"), ("field_265", "s8"),
        ("field_266", "s16"), ("field_267", "s16"), ("field_268", "s16"), ("field_269", "s16"),
        ("field_270[1]", "u8"), ("field_270[2]", "u8"), ("field_270[3]", "u8"), ("field_270[4]", "u8"),
        ("field_271", "s16"), ("field_272", "u8"), ("field_273", "s8"), ("field_274", "u24"),
        *[(f"field_275[{i}]", "u8") for i in range(0, 4)],
        *[(f"field_275[{i}]", "s8") for i in range(4, 9)],
        *[(f"field_275[{i}]", "u8") for i in range(9, 16)],
        ("field_275[16]", "s16"), ("field_275[17]", "s8"), ("field_276", "u24")]

#: magic — class_6 / ``n`` (method_938)
MAGIC = [("field_148", "pstr"), ("field_149", "pstr"),
         ("field_150", "u8"), ("field_151", "u8"), ("field_152", "s32"), ("field_153", "u8"),
         ("field_154", "u8"), ("field_155", "u8"), ("field_156", "s16"), ("field_157", "s16"),
         ("field_158", "u8"), ("field_165", "u8"),
         *[(f"field_159[{i}]", "u8") for i in range(7)], ("field_159[7]", "s32"),
         ("field_159[8]", "u8"), ("field_159[9]", "u8"), ("field_159[10]", "s16"),
         ("field_160", "u8"), ("field_161", "u8"), ("field_162", "u8"),
         ("field_163", "s16"), ("field_164", "s16"),
         ("field_166[0]", "s16"), ("field_167[0]", "u8"), ("field_166[1]", "s16"), ("field_167[1]", "u8"),
         ("field_166[2]", "s16"), ("field_167[2]", "u8"), ("field_166[3]", "u8"), ("field_167[3]", "u8"),
         ("field_168", "u8"), ("field_169[0]", "s8"), ("field_169[1]", "s8"), ("field_169[2]", "s8"),
         ("field_170", "s16")]

#: magic in **app-data version 6** scratchpads (header byte 6 = 6: the
#: Prologue / Online dumps): body 51 — the three ``field_166`` slots that v8
#: widened to s16 are single bytes. Inferred by aligning same-named spells
#: across versions (every other byte identical); the v8 jar cannot read it.
MAGIC_V6 = [(n, "u8" if n in ("field_166[0]", "field_166[1]", "field_166[2]") else k) for n, k in MAGIC]

#: abilities — class_3 / ``q`` (method_945)
ABILITY = [("field_34", "pstr"), ("field_35", "pstr"),
           *[(f"field_{i}", "u8") for i in range(36, 43)],
           ("field_43", "s16"), ("field_44", "s32"), ("field_45", "s16"), ("field_46", "s16"),
           ("field_47", "u8"), ("field_48[0]", "u8"), ("field_49[0]", "u8"),
           ("field_48[1]", "u8"), ("field_49[1]", "u8"), ("field_50", "s8"), ("field_51", "s8")]

#: command abilities — class_14 / ``e`` (method_943)
COMMAND = [("field_500", "pstr"), ("field_501", "pstr"),
           ("field_502", "s16"), ("field_503", "u8"), ("field_504", "s16"), ("field_505", "u8"),
           ("field_506", "s16"), ("field_507", "s16"), ("field_508", "u8"), ("field_509", "s16"),
           ("field_510", "s32"), ("field_511", "s16"), ("field_512", "u8"), ("field_513", "s16"),
           ("field_514", "u8"), ("field_515", "u8"), ("field_516", "u8")]

#: jobs — class_8 / ``l`` (method_941)
JOB = [("field_241", "pstr"), ("field_242", "pstr"), ("field_243", "u8"),
       ("field_244[0]", "u8"), ("field_245[0]", "u8"), ("field_244[1]", "u8"), ("field_245[1]", "u8"),
       ("field_246", "s32"), *[(f"field_248[{i}]", "u8") for i in range(7)],
       ("field_247", "u8"), ("field_249", "u8"), *[(f"field_250[{i}]", "u8") for i in range(6)],
       *[x for i in range(20) for x in ((f"field_251[{i}]", "s16"), (f"field_252[{i}]", "u8"),
                                        (f"field_253[{i}]", "s16"))],
       ("field_254", "s8"), ("field_255", "u8")]

#: §6 — class_11 / ``h`` (method_947)
SEC6 = [("field_439", "s16"), ("field_440", "u8"), ("field_441[0]", "u8"), ("field_441[1]", "s16"),
        ("field_441[2]", "u8"), ("field_441[3]", "s16")]

#: monsters — class_13 / ``f`` (method_936); a 0xff byte = empty slot (null)
MONSTER = [("field_479", "pstr"), ("field_480", "s8"), ("field_481", "s8"),
           ("field_482", "s32"), ("field_483", "s32"), ("field_484", "s32"), ("field_485", "u8"),
           *[(f"field_486[{i}]", "u8") for i in range(18)],
           ("field_487", "s16"), ("field_488", "s8"), ("field_489", "s16"),
           ("field_490", "s32"), ("field_491", "s32"), ("field_492", "u8"),
           *[x for i in range(3) for x in ((f"field_493[{i}]", "u8"), (f"field_494[{i}]", "s16"))],
           ("field_495", "s16"), ("field_496", "s8"), ("field_497", "s8"),
           ("field_498", "s16"), ("field_499", "s16")]

#: array lengths of the record classes (for building the in-memory mirror)
ARRAYS = {"field_270": 5, "field_275": 18, "field_159": 11, "field_166": 4, "field_167": 4,
          "field_169": 3, "field_48": 2, "field_49": 2, "field_244": 3, "field_245": 3,
          "field_248": 7, "field_250": 6, "field_251": 20, "field_252": 20, "field_253": 20,
          "field_441": 4, "field_486": 18, "field_493": 3, "field_494": 3}

LAYOUTS = {"items": ITEM, "magic": MAGIC, "abilities": ABILITY, "commands": COMMAND,
           "jobs": JOB, "sec6": SEC6, "monsters": MONSTER}


def _new_record(layout) -> dict:
    rec = {}
    for name, kind in layout:
        base = name.split("[")[0]
        if "[" in name:
            rec.setdefault(base, [0] * ARRAYS[base])
        else:
            rec[base] = "" if kind == "pstr" else 0
    return rec


def read_record(cur: Cursor, layout) -> dict:
    rec = _new_record(layout)
    for name, kind in layout:
        v = cur.read(kind)
        if "[" in name:
            base, i = name[:-1].split("[")
            rec[base][int(i)] = v
        else:
            rec[name] = v
    return rec


def body_offsets(layout) -> Dict[str, Tuple[int, int, str]]:
    """``{field: (body offset, size, kind)}`` — offsets after the name/desc strings."""
    out, p = {}, 0
    for name, kind in layout:
        if kind.startswith("pstr"):
            continue
        out[name] = (p, _SIZES[kind], kind)
        p += _SIZES[kind]
    return out


def _fits(boot: bytes, sec: int, body: int, nstr: int = 2) -> bool:
    s = section(boot, sec)
    if len(s) < 2:
        return False
    n = int.from_bytes(s[:2], "big")
    p = 2
    for _ in range(n):
        for _ in range(nstr):
            if p >= len(s):
                return False
            p += 1 + s[p]
        p += body
        if p > len(s):
            return False
    return p == len(s)


def data_version(boot: bytes) -> int:
    """App-data version of a boot_data: 8 (the jar we have) or 6 (51-byte magic body).

    Scratchpad header byte 6 records the same number; the jar compares it with
    its ``AppParam`` (``008``) and re-downloads a chapter that does not match.
    """
    if _fits(boot, 1, 51) and not _fits(boot, 1, 54):
        return 6
    return 8


def parse_table(boot: bytes, what: str, version: Optional[int] = None) -> List[Optional[dict]]:
    """Parse one record table (``items`` / ``magic`` / ``abilities`` / ``commands`` /
    ``jobs`` / ``sec6`` / ``monsters``) exactly as the jar does.

    ``version`` 6 selects the older magic layout (auto-detected when None).
    """
    if version is None:
        version = data_version(boot)
    layout = MAGIC_V6 if (what == "magic" and version == 6) else LAYOUTS[what]
    cur = Cursor(boot, be32(boot, TOC[what]))
    n = cur.s16()
    out: List[Optional[dict]] = []
    for _ in range(n):
        if what == "monsters" and boot[cur.p] == 0xFF:
            cur.p += 1
            out.append(None)
            continue
        start = cur.p
        rec = read_record(cur, layout)
        # raw body bytes (after the strings) for the Android-style decoders
        c2 = Cursor(boot, start)
        for name, kind in layout:
            if not kind.startswith("pstr"):
                break
            c2.read(kind)
        rec["_body"] = bytes(boot[c2.p:cur.p])
        if what == "items":
            rec["field_270"][0] = rec["field_270"][1]      # the jar copies slot 1 into slot 0
        out.append(rec)
    return out


def parse_levels(boot: bytes) -> List[dict]:
    """§7 level table (``field_994``): rows of (HP u16, MP u16, base stat u8, EXP s32).

    ``method_931(level, k)`` reads row ``2 + level·9``: k0 u16, k1 u16, k2 u8, k3 s32.
    """
    raw = section(boot, 7)
    rows = []
    p = 2
    while p + 9 <= len(raw):
        rows.append({"hp": int.from_bytes(raw[p:p + 2], "big", signed=True),
                     "mp": int.from_bytes(raw[p + 2:p + 4], "big", signed=True),
                     "stat": raw[p + 4],
                     "exp": int.from_bytes(raw[p + 5:p + 9], "big", signed=True)})
        p += 9
    return rows


#: chapter record (method_951): the common part, then 46 detail bytes that only
#: the current chapter parses
CHAPTER = [("names[0]", "pstr"), ("names[1]", "pstr"), ("names[2]", "pstr"), ("names[3]", "pstr"),
           ("v958", "s16"), ("v959", "s16"), ("v960", "s16"), ("flags", "u8"),
           ("v936", "u8"), ("v937", "u8"), ("v963", "s32"), ("v964", "s32"), ("v965", "u8")]
CHAPTER_DETAIL = [("v944", "s16"), ("v961", "s16"), ("v962", "u8"), ("v951", "u8"), ("v952", "u8"),
                  ("v953", "u8"), ("v954", "u8"), ("v946", "u8"), ("v949", "u8"), ("v950", "s32"),
                  ("v948", "u8"), ("v947", "u8"), ("v943", "s16"),
                  *[(f"v942[{i}]", "u8") for i in range(8)],
                  ("v945[0]", "s32"), ("v945[1]", "s32"), ("v938", "u8"), ("v939", "u8"),
                  *[x for i in range(3) for x in ((f"v940[{i}]", "s8"), (f"v941[{i}][0]", "u8"),
                                                  (f"v941[{i}][1]", "u8"))]]


def parse_chapters(boot: bytes) -> List[dict]:
    """§0: every chapter's common fields and its 46-byte detail block (parsed for all)."""
    cur = Cursor(boot, be32(boot, 0))
    n = cur.s16()
    out = []
    for i in range(n):
        rec = {"id": i, "names": []}
        for name, kind in CHAPTER:
            v = cur.read(kind)
            if name.startswith("names"):
                rec["names"].append(v)
            else:
                rec[name] = v
        det = {}
        for name, kind in CHAPTER_DETAIL:
            det[name] = cur.read(kind)
        rec["detail"] = det
        out.append(rec)
    return out


def parse_pack_directory(boot: bytes, what: str = "map_packs") -> Dict[int, Tuple[int, int, int]]:
    """§9 / §12 (``method_1117`` / ``method_1143``): id -> (pack number, offset, size).

    Header: 4 skipped bytes, then widths (w_count, w_id, w_size) and the pack
    count; per pack a ``w_count``-byte entry count and entries of
    (``w_id``-byte id, ``w_size``-byte size); offsets accumulate per pack.
    Pack ``n`` lives in ``mpk{n}.dat`` / ``cpk{n}.dat`` (``method_1123``).
    """
    cur = Cursor(boot, be32(boot, TOC[what]))
    for _ in range(4):
        cur.s8()
    w_count, w_id, w_size, packs = cur.s8(), cur.s8(), cur.s8(), cur.s8()

    def rd(w):
        v = int.from_bytes(boot[cur.p:cur.p + w], "big")
        cur.p += w
        return v

    out = {}
    for pack in range(packs):
        n = rd(w_count)
        off = 0
        for _ in range(n):
            ident, size = rd(w_id), rd(w_size)
            out[ident] = (pack, off, size)
            off += size
    return out


def parse_help(boot: bytes) -> List[List[str]]:
    """§11 (``method_1134``): groups of strings; element 0 = title, then lines (17 per page)."""
    cur = Cursor(boot, be32(boot, 44))
    groups = []
    for _ in range(cur.s8()):
        groups.append([cur.pstr() for _ in range(cur.s8())])
    return groups


def parse_names(boot: bytes) -> List[Tuple[str, str]]:
    """§14 (``method_933``): u16 count, then 2·count pascal strings (pairs)."""
    p = be32(boot, 56)
    n = int.from_bytes(boot[p:p + 2], "big")
    cur = Cursor(boot, p + 2)
    flat = []
    for _ in range(2 * n):
        if cur.p >= len(boot):
            break
        flat.append(cur.pstr())
    return [(flat[i], flat[i + 1] if i + 1 < len(flat) else "") for i in range(0, len(flat), 2)]


def parse_all(boot: bytes) -> dict:
    v = data_version(boot)
    out = {k: parse_table(boot, k, v) for k in LAYOUTS}
    out["data_version"] = v
    out["levels"] = parse_levels(boot)
    out["chapters"] = parse_chapters(boot)
    return out

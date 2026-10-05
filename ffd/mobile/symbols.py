"""Symbols of the FFL Mobile jar (obfuscated names <-> decompiler names <-> meaning).

Three layers:

* **obfuscated identity** — what the JVM oracle needs: class letter, member
  name and JVM descriptor (``("j", "a", "(I)I")``). The jar reuses names
  heavily (``a``, ``b`` …) and overloads fields by type, so the descriptor is
  always part of the identity.
* **decompiler name** — the Vineflower renaming in the local research
  decompile (``Mobile/Decompiled_Java_Classes/class_N.java``: ``class_20``,
  ``method_1055``, ``field_871``). :func:`build_index` reads the ``// $VF:
  renamed from: …`` comments of that decompile (never stored in the repo) and
  maps both ways.
* **meaning** — :data:`SYMBOLS`, the names FFOracle has decoded, each with its
  obfuscated identity and decompiler name, so code and docs can cite either.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional, Tuple

#: decompiler class name -> obfuscated class name (stable for this jar build)
CLASS_MAP = {
    "class_0": "t", "class_1": "s", "class_2": "r", "class_3": "q", "class_4": "p",
    "class_5": "o", "class_6": "n", "class_7": "m", "class_8": "l", "class_9": "k",
    "class_10": "i", "class_11": "h", "class_12": "g", "class_13": "f", "class_14": "e",
    "class_15": "d", "class_16": "c", "class_17": "b", "class_18": "a", "class_19": "FFL",
    "class_20": "j",
}
OBF_TO_CLASS = {v: k for k, v in CLASS_MAP.items()}

#: one-line role of every class (decoded 2026-10-01; see docs/formats/mobile_runtime.md)
CLASS_ROLES = {
    "FFL": "IApplication entry: creates the Canvas and runs its main loop",
    "j": "GameClass + Canvas: main loop (15 fps), modes, resources, scratchpad I/O, RNG, master data, party/member state, saves",
    "c": "BattleClass: battle scene, actors, commands, damage, battle-script VM (bsc.dat)",
    "b": "BTLACT: one battle actor (party member or enemy)",
    "i": "FieldClass: field/map mode, event VM, encounters, field 3D (world map)",
    "o": "MenuClass: main menu, status/equip/abilities/items, shops, save menu",
    "m": "MEMBER_STATUS: one character record (20 slots in j)",
    "k": "item/magic/ability record (640 entries, boot_data §4)",
    "f": "monster record (boot_data §8)",
    "n": "job record (boot_data §1)",
    "l": "boot_data §5 record",
    "e": "boot_data §3 record",
    "q": "boot_data §2 record",
    "h": "boot_data §6 record",
    "d": "resource pack loader (chpk/btlanm/bip/btlefc/ene/bg/bganm/bsc/img_etc/form.bin)",
    "a": "sprite / animation object",
    "g": "battle effect / damage-number object",
    "p": "position / motion helper",
    "r": "image + 3D texture loader",
    "s": "sound (3 AudioPresenter ports: BGM/jingle, SE, SE2; snd.dat 3 banks)",
    "t": "off-screen buffers + text/window drawing helpers",
}

_PRIM = {"int": "I", "long": "J", "short": "S", "byte": "B", "boolean": "Z", "char": "C",
         "float": "F", "double": "D", "void": "V"}


def java_type_to_desc(t: str) -> str:
    t = t.strip()
    dims = 0
    while t.endswith("[]"):
        dims += 1
        t = t[:-2]
    if t in _PRIM:
        d = _PRIM[t]
    else:
        d = "L" + t.replace(".", "/") + ";"
    return "[" * dims + d


def method_desc(params: str, ret: str) -> str:
    ps = [p for p in (x.strip() for x in params.split(",")) if p]
    return "(" + "".join(java_type_to_desc(p) for p in ps) + ")" + java_type_to_desc(ret)


_RE_RENAME = re.compile(r"//\s*\$VF: renamed from:\s*(\S+)(?:\s+(.*))?$")
_RE_FIELD = re.compile(r"\b(field_\d+)\b")
_RE_METHOD = re.compile(r"\b(method_\d+\w*)\s*\(")
_RE_CLASS = re.compile(r"\bclass\s+(class_\d+)\b")


def build_index(decompile_dir) -> Dict[str, Dict[str, Tuple[str, str, str]]]:
    """Read ``class_N.java`` files and return ``{"fields": {...}, "methods": {...}}``.

    Keys are ``"class_20.method_1055"``; values ``(obf_class, obf_name, descriptor)``.
    Methods the researchers renamed by hand (``method_1014_ReadScratchpadFile``)
    keep their full decompiler name as key and also get a short alias
    (``class_20.method_1014``).
    """
    out = {"fields": {}, "methods": {}, "classes": {}}
    for path in sorted(Path(decompile_dir).glob("class_*.java")):
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        pending = None
        cname = path.stem
        obf_cls = CLASS_MAP.get(cname, "?")
        for line in lines:
            m = _RE_RENAME.search(line)
            if m:
                pending = (m.group(1), (m.group(2) or "").strip())
                continue
            if pending is None:
                continue
            name, sig = pending
            mc = _RE_CLASS.search(line)
            if mc and not sig:
                out["classes"][mc.group(1)] = name
                pending = None
                continue
            mm = _RE_METHOD.search(line)
            if mm and sig.startswith("("):
                ps, ret = sig[1:].split(")", 1)
                d = method_desc(ps, ret.strip())
                full = f"{cname}.{mm.group(1)}"
                out["methods"][full] = (obf_cls, name, d)
                short = re.match(r"(method_\d+)", mm.group(1)).group(1)
                out["methods"].setdefault(f"{cname}.{short}", (obf_cls, name, d))
                pending = None
                continue
            mf = _RE_FIELD.search(line)
            if mf:
                out["fields"][f"{cname}.{mf.group(1)}"] = (obf_cls, name, java_type_to_desc(sig))
                pending = None
                continue
    return out


@dataclass(frozen=True)
class Sym:
    """A decoded symbol: obfuscated identity + decompiler name + confidence."""
    cls: str
    name: str
    desc: str
    decomp: str = ""
    note: str = ""

    @property
    def spec(self) -> str:
        """``name:desc`` field spec for :class:`ffd.mobile.jvm.MobileJVM` paths."""
        return f"{self.name}:{self.desc}"

    def path(self, *rest):
        return [self.cls, self.spec, *rest]


#: Decoded symbols (meaning -> identity). Grows with every decode; each entry
#: cites the decompiler name so the research decompile can be read alongside.
SYMBOLS: Dict[str, Sym] = {
    # ---- GameClass (j) -----------------------------------------------------
    "rand": Sym("j", "g", "(I)I", "class_20.method_1055",
                "Rand(n) = n==0 ? 0 : abs(((rng.nextInt() & 0x7fffffff) >> 1) % n)"),
    "rng": Sym("j", "a", "Ljava/util/Random;", "class_20.field_1035"),
    "mode": Sym("j", "O", "I", "class_20.field_897", "current game mode (0 boot, 1 title, 3 field, 4 battle, 5 chapter list, 6 error, 7/8 load)"),
    "next_mode": Sym("j", "P", "I", "class_20.field_898"),
    "keys_held": Sym("j", "F", "I", "class_20.field_885"),
    "keys_pressed": Sym("j", "G", "I", "class_20.field_886"),
    "keys_repeat": Sym("j", "I", "I", "class_20.field_888"),
    "play_time_ms": Sym("j", "a", "J", "class_20.field_973"),
    "members": Sym("j", "a", "[Lm;", "class_20.field_993", "20 MEMBER_STATUS records"),
    "chapter": Sym("j", "k", "I", "class_20.field_931", "current chapter id (scratchpad header byte 8)"),
}


# --------------------------------------------------------------------------
# The research decompile was made from a slightly different build of the jar
# (the jar in Mobile/ has e.g. j.a([BZ)V where the decompile has a([B)V, and a
# few inserted fields that shift the obfuscator's names in c and j). The
# ``// $VF: renamed from`` names therefore do NOT always name members of the
# jar the oracle runs. :func:`build_jar_index` aligns the decompile's members
# with the jar's own class files (declaration order + descriptors) and is the
# index to use with the oracle.
# --------------------------------------------------------------------------

def class_members(data: bytes):
    """Fields and methods of one class file in declaration order:
    ``(fields, methods)``, each a list of ``(name, descriptor, access)``."""
    import struct
    p = 10
    count = struct.unpack_from(">H", data, 8)[0]
    utf = {}
    i = 1
    while i < count:
        tag = data[p]
        if tag == 1:
            n = struct.unpack_from(">H", data, p + 1)[0]
            utf[i] = data[p + 3:p + 3 + n].decode("utf-8", errors="replace")
            p += 3 + n
        elif tag in (3, 4):
            p += 5
        elif tag in (5, 6):
            p += 9
            i += 1
        elif tag in (7, 8, 16):
            p += 3
        elif tag in (9, 10, 11, 12, 18):
            p += 5
        elif tag == 15:
            p += 4
        else:
            raise ValueError(f"constant tag {tag}")
        i += 1
    p += 6                                  # access, this, super
    n_if = struct.unpack_from(">H", data, p)[0]
    p += 2 + 2 * n_if

    def members():
        nonlocal p
        n = struct.unpack_from(">H", data, p)[0]
        p += 2
        out = []
        for _ in range(n):
            acc, ni, di, na = struct.unpack_from(">HHHH", data, p)
            p += 8
            for _ in range(na):
                ln = struct.unpack_from(">I", data, p + 2)[0]
                p += 6 + ln
            out.append((utf[ni], utf[di], acc))
        return out
    fields = members()
    methods = members()
    return fields, methods


def jar_members(jar_path) -> Dict[str, tuple]:
    import zipfile
    out = {}
    with zipfile.ZipFile(jar_path) as z:
        for n in z.namelist():
            if n.endswith(".class"):
                out[n[:-6]] = class_members(z.read(n))
    return out


def _research_order(path: Path):
    """``[(kind, decomp_name, research_obf_name, descriptor)]`` in source order."""
    lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    out, pending = [], None
    for line in lines:
        m = _RE_RENAME.search(line)
        if m:
            pending = (m.group(1), (m.group(2) or "").strip())
            continue
        if pending is None:
            continue
        name, sig = pending
        mm = _RE_METHOD.search(line)
        if mm and sig.startswith("("):
            ps, ret = sig[1:].split(")", 1)
            out.append(("m", re.match(r"(method_\d+)", mm.group(1)).group(1), name, method_desc(ps, ret.strip())))
            pending = None
            continue
        mf = _RE_FIELD.search(line)
        if mf and sig and not sig.startswith("("):
            out.append(("f", mf.group(1), name, java_type_to_desc(sig)))
            pending = None
            continue
        if _RE_CLASS.search(line):
            pending = None
    return out


def build_jar_index(decompile_dir, jar_path) -> dict:
    """Map decompile names to members of *this* jar by aligning declaration order.

    Returns ``{"fields": {...}, "methods": {...}, "unmatched": [...]}`` with
    values ``(class, name, descriptor)`` valid for the JVM oracle. Members are
    aligned per class with :class:`difflib.SequenceMatcher` over descriptors
    (the obfuscator keeps source order; inserted members shift its names).
    """
    import difflib
    jm = jar_members(jar_path)
    out = {"fields": {}, "methods": {}, "unmatched": []}
    for path in sorted(Path(decompile_dir).glob("class_*.java")):
        cname = path.stem
        obf = CLASS_MAP.get(cname)
        if obf not in jm:
            continue
        jf, jmeth = jm[obf]
        jmeth = [x for x in jmeth if x[0] not in ("<init>", "<clinit>")]
        order = _research_order(path)
        for kind, jl in (("f", jf), ("m", jmeth)):
            rs = [x for x in order if x[0] == kind]
            if kind == "m":                 # un-renamed overrides (paint, processEvent, ...) are not in the decompile index
                jl = [x for x in jl if not (x[2] & 0x0001 and x[0] in ("paint", "processEvent", "start", "resume", "mediaAction", "run"))]
            a = [x[3] for x in rs]
            b = [x[1] for x in jl]
            sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
            matched = set()
            for blk in sm.get_matching_blocks():
                for k in range(blk.size):
                    r = rs[blk.a + k]
                    j = jl[blk.b + k]
                    key = f"{cname}.{r[1]}"
                    (out["fields"] if kind == "f" else out["methods"])[key] = (obf, j[0], j[1])
                    matched.add(blk.a + k)
            for k, r in enumerate(rs):
                if k not in matched:
                    out["unmatched"].append(f"{cname}.{r[1]} ({r[2]} {r[3]})")
    return out


#: data classes whose decompile field numbers are consecutive in declaration
#: order (so their map can be rebuilt from the jar alone): first field number
FIRST_FIELD = {"class_7": 171, "class_17": 683, "class_9": 256, "class_13": 479, "class_6": 148,
               "class_8": 241, "class_14": 500, "class_3": 34, "class_11": 439, "class_4": 52,
               "class_12": 442, "class_18": 820, "class_15": 517}


def decl_field_map(jar_path, decomp_class: str) -> Dict[str, str]:
    """``{"name:desc": "field_N"}`` for a data class, from the jar's declaration order."""
    obf = CLASS_MAP[decomp_class]
    fields = jar_members(jar_path)[obf][0]
    first = FIRST_FIELD[decomp_class]
    return {f"{n}:{d}": f"field_{first + i}" for i, (n, d, _a) in enumerate(fields)}


def to_decomp(obj: dict, fmap: Dict[str, str]) -> dict:
    """JVM-oracle object (``name:desc`` keys) -> decompile-named dict (drops ``__class``)."""
    return {fmap[k]: v for k, v in obj.items() if k in fmap}


def to_obf(rec: dict, fmap: Dict[str, str], only=None) -> dict:
    """Decompile-named dict -> ``name:desc`` keys (for :meth:`MobileJVM.set`)."""
    inv = {v: k for k, v in fmap.items()}
    return {inv[k]: v for k, v in rec.items() if k in inv and (only is None or k in only)}


def resolve(index: dict, decomp_name: str) -> Optional[Tuple[str, str, str]]:
    """``"class_20.method_1055"`` -> ``("j", "a", "(I)I")`` using a built index."""
    return index["methods"].get(decomp_name) or index["fields"].get(decomp_name)

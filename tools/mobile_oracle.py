#!/usr/bin/env python3
"""mobile_oracle.py — verify FFOracle's Mobile models against the original jar.

The Mobile twin of the ARM oracles (``battle_oracle.py`` & co.): every check
runs the user's own *Final Fantasy Legends* i-appli (``Mobile/
Final_Fantasy_Legends.jar``) under the JVM oracle (``tools/jvm_oracle``, client
:mod:`ffd.mobile.jvm`) and compares what the original code does with the
FFOracle model. Nothing from the jar or the scratchpads is stored; exported
vectors hold synthetic inputs and observed outputs only.

Families
--------
``boot``     run a chapter for N frames, optional key script, screenshot + trace
``rand``     ``GameClass.Rand(n)`` against :mod:`ffd.mobile.rng` (seeded fuzz)
``tables``   every boot_data table the jar loads vs :mod:`ffd.mobile.tables`
             (all bootable retail chapters; diff only, nothing exported)
``saves``    retail slots: decode vs the jar's reader, the jar's writer vs the
             dump; synthetic slots: random images through the original reader
``symbols``  align the research decompile with this jar (local JSON cache)
``progression`` SetJobStatus -> equipment totals vs :mod:`ffd.mobile.progression`
``ap``       AddAp (job points, job levels, learning) vs ``progression.add_ap``
``battle``   8 battle routines vs :mod:`ffd.mobile.battle` (``--kind``, ``--export``)
``maps``     map records + the map loader + capk.dat vs :mod:`ffd.mobile.maps`
``fieldvm``  field event dispatcher, data / flow ops vs :mod:`ffd.mobile.field_vm`
``text``     sysmes.dat + tag expansion vs :mod:`ffd.mobile.text`
``images``   every picture of every pack vs :mod:`ffd.mobile.images`
``bganm``    battle backgrounds vs :func:`ffd.mobile.images.battle_background`
``effects``  battle effects frame by frame vs :mod:`ffd.mobile.effects` (``--random`` caller sweeps)
``fieldchr`` field charas: animation ids / motion sets, class_18 over synthetic records, every
             retail §19 record (``--part ids,draw,retail``) vs :mod:`ffd.mobile.field_chara`
``xplat``    no JVM: Mobile model vs Android model on the same inputs (:mod:`ffd.mobile.xplat`)
``export-vectors`` the Rand fixture (battle / fieldvm export with their ``--export``)

Examples::

    python tools/mobile_oracle.py boot --sp Chapter3 --frames 160 --shot title.png
    python tools/mobile_oracle.py boot --sp Chapter3 --frames 200 --keys "160:select,180:select"
    python tools/mobile_oracle.py rand --n 2000
    python tools/mobile_oracle.py tables
    python tools/mobile_oracle.py saves --n 40
    python tools/mobile_oracle.py export-vectors
    python tools/mobile_oracle.py battle --sp Chapter3 --n 200 --kind phys,normal,spell --export x.json
    python tools/mobile_oracle.py fieldvm --n 600 --export tests/fixtures/mobile_fieldvm_vectors.json
    python tools/mobile_oracle.py maps --load 0          # every map through the loader
    python tools/mobile_oracle.py xplat --n 1500         # platform deltas (no Java needed)
    python tools/mobile_oracle.py symbols --decompile ../Mobile/Decompiled_Java_Classes --out /tmp/jar_index.json

Requirements: a JDK 11+ (see :mod:`ffd.mobile.jvm`) and the user's jar + scratchpads.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from ffd.mobile import jvm as J                     # noqa: E402
from ffd.mobile import rng as R                     # noqa: E402
from ffd.mobile import saves as S                   # noqa: E402
from ffd.mobile import tables as T                  # noqa: E402
from ffd.mobile import field_vm as FV                # noqa: E402
from ffd.mobile.fuzz import bits as _bits, random_actor, random_vm_op  # noqa: E402
from ffd.mobile.symbols import SYMBOLS              # noqa: E402
from ffd.mobile import vectors as V                  # noqa: E402

FIXTURES = HERE.parent / "tests" / "fixtures"
BOOTABLE = ("Chapter1", "Chapter3", "Chapter4", "Chapter5", "ChapterGladiatorHall")
#: frames until the boot code has loaded every table (logos are still showing)
TABLES_READY = 40

# jar identities used below (see ffd.mobile.symbols; decompile names in comments)
RAND = SYMBOLS["rand"]
SLOT_READ = ("j", "i", "([B)Z")           # class_20.method_1091
SLOT_WRITE = ("j", "a", "([BZ)V")         # class_20.method_1090 (this build adds the bool: marker 13 / 0xff)
SLOT_LOAD = ("j", "q", "(I)Z")            # class_20.method_1094
#: record classes -> static array in j (class_20 field)
TABLE_ARRAYS = {
    "items": ("j", "a:[Lk;"), "monsters": ("j", "a:[Lf;"), "magic": ("j", "a:[Ln;"),
    "jobs": ("j", "a:[Ll;"), "commands": ("j", "a:[Le;"), "abilities": ("j", "a:[Lq;"),
    "sec6": ("j", "a:[Lh;"),
}
#: decompile field name -> jar field spec, per record class (identical in both builds)
RECORD_FIELDS = {
    "items": {"field_256": "a:Ljava/lang/String;", "field_257": "b:Ljava/lang/String;", "field_258": "a:I",
              "field_259": "b:I", "field_260": "c:I", "field_261": "d:I", "field_262": "e:I", "field_263": "f:I",
              "field_264": "g:I", "field_265": "h:I", "field_266": "i:I", "field_267": "j:I", "field_268": "k:I",
              "field_269": "l:I", "field_270": "a:[I", "field_271": "m:I", "field_272": "n:I", "field_273": "o:I",
              "field_274": "p:I", "field_275": "b:[I", "field_276": "q:I"},
}


def _sp(name):
    return J.default_sp(name)


def _jvm(args):
    return J.MobileJVM(jar=getattr(args, "jar", None))


# ------------------------------------------------------------------ boot
def cmd_boot(args):
    with _jvm(args) as jvm:
        jvm.boot(_sp(args.sp), seed=args.seed)
        script = []
        for part in filter(None, (args.keys or "").split(",")):
            f, k = part.split(":")
            script.append((int(f), k))
        done = 0
        for f, k in sorted(script):
            if f > done:
                jvm.step(f - done)
                done = f
            jvm.press(k, 1)
            done += 1
        if args.frames > done:
            jvm.step(args.frames - done)
        if args.shot:
            jvm.screenshot(Path(args.shot).resolve())
        st = jvm.state()
        tr = jvm.trace()
    print(json.dumps({"state": st, "trace": tr[-40:]}, indent=1, ensure_ascii=False))
    return 0


# ------------------------------------------------------------------ rand
def rand_cases(n, seed):
    g = random.Random(seed)
    cases = []
    for _ in range(n):
        s = g.choice([0, 1, g.randrange(1 << 48), -g.randrange(1 << 40)])
        ns = [g.choice([0, 1, 2, 3, 4, 7, 8, 10, 99, 100, 255, 256, 9999, 10000,
                        g.randrange(1, 1 << 31), -g.randrange(1, 1 << 20)]) for _ in range(g.randrange(1, 12))]
        cases.append({"seed": s, "n": ns})
    return cases


def run_rand(jvm, cases):
    out = []
    for c in cases:
        jvm.rng(seed=c["seed"], reset_count=True)
        vals = [jvm.call(RAND.cls, RAND.name, RAND.desc, n)["ret"] for n in c["n"]]
        out.append(dict(c, values=vals, draws=jvm.rng()["draws"]))
    return out


def check_rand(vecs):
    bad = 0
    for v in vecs:
        r = R.JavaRandom(v["seed"])
        got = [R.rand(r, n) for n in v["n"]]
        if got != v["values"] or r.draws != v["draws"]:
            bad += 1
            if bad <= 5:
                print("MISMATCH", v, got, r.draws)
    return bad


def cmd_rand(args):
    with _jvm(args) as jvm:
        jvm.load(_sp(args.sp))
        vecs = run_rand(jvm, rand_cases(args.n, args.seed))
    bad = check_rand(vecs)
    print(f"rand: {len(vecs)} cases, {sum(len(v['n']) for v in vecs)} calls, {bad} mismatches")
    return 1 if bad else 0


# ---------------------------------------------------------------- tables
def _record_view(obj: dict, layout_name: str, jar_index) -> dict:
    """JVM object (``name:desc`` keys) -> decompile-named dict."""
    rev = jar_index.get(layout_name)
    return {rev[k]: v for k, v in obj.items() if k in rev}


def _reverse_fields(cls_decomp: str, idx: dict) -> dict:
    return {f"{n}:{d}": k.split(".")[1] for k, (c, n, d) in idx["fields"].items() if k.startswith(cls_decomp + ".")}


#: record classes in the decompile (fields are identical in both builds)
RECORD_CLASS = {"items": "class_9", "monsters": "class_13", "magic": "class_6", "jobs": "class_8",
                "commands": "class_14", "abilities": "class_3", "sec6": "class_11"}
#: field names of the record classes in the jar, in declaration order (from the class files)
#: — used when no decompile is available: (decomp name, jar spec)


def record_specs(jar_path):
    """Map decompile field names of the record classes to jar specs using declaration order.

    The record classes have the same fields in the same order in every build, and
    their decompile numbering (field_N) is consecutive in declaration order, so the
    map can be rebuilt from the jar alone.
    """
    from ffd.mobile.symbols import jar_members, CLASS_MAP
    jm = jar_members(jar_path)
    first = {"class_9": 256, "class_13": 479, "class_6": 148, "class_8": 241, "class_14": 500,
             "class_3": 34, "class_11": 439}
    out = {}
    for what, cdec in RECORD_CLASS.items():
        obf = CLASS_MAP[cdec]
        fields = jm[obf][0]
        out[what] = {f"{n}:{d}": f"field_{first[cdec] + i}" for i, (n, d, _a) in enumerate(fields)}
    return out


def check_tables(jvm, boot: bytes, specs) -> tuple:
    py = T.parse_all(boot)
    total = bad = 0
    for what, (cls, spec) in TABLE_ARRAYS.items():
        arr = jvm.get([cls, spec], depth=3)
        rev = specs[what]
        for i, o in enumerate(arr or []):
            p = py[what][i] if i < len(py[what]) else None
            if o is None or p is None:
                if (o is None) != (p is None) and what != "items":
                    bad += 1
                continue
            for k, v in o.items():
                if k == "__class":
                    continue
                total += 1
                if p.get(rev[k]) != v:
                    bad += 1
                    if bad <= 10:
                        print(f"  {what}[{i}].{rev[k]}: jar {v!r} model {p.get(rev[k])!r}")
    return total, bad


def cmd_tables(args):
    from ffd.containers.sp import parse_sp
    specs = record_specs(J.DEFAULT_JAR if not args.jar else args.jar)
    worst = 0
    for ch in (args.sp.split(",") if args.sp else BOOTABLE):
        boot = parse_sp(str(_sp(ch)))["boot_data.dat"]
        with _jvm(args) as jvm:
            jvm.boot(_sp(ch), seed=1)
            jvm.step(TABLES_READY)
            total, bad = check_tables(jvm, boot, specs)
        print(f"{ch}: data v{T.data_version(boot)}, {total} fields compared, {bad} mismatches")
        worst = max(worst, bad)
    return 1 if worst else 0


# ----------------------------------------------------------------- saves
def _slot_memory(jvm) -> dict:
    """The subset of state the original reader (``method_1091``) restores verbatim."""
    m = jvm.get(["j", "a:[Lm;"], depth=2)
    return {
        "gil": jvm.get(["j", "E:[I"]),
        "bag": jvm.get(["j", "d:[[I"]),
        "party": jvm.get(["j", "c:[[I"]),
        "map_id": jvm.get(["i", "c:I"]),
        "map_name": jvm.get(["i", "a:Ljava/lang/String;"]),
        "flags": [jvm.get(["i", f]) for f in ("x:[I", "w:[I", "y:[I", "z:[I")],
        "vars": [jvm.get(["i", f]) for f in ("C:[I", "D:[I", "E:[I")],
        "members": [(o["a:Ljava/lang/String;"], o["e:I"], o["f:I"]) for o in m],
        "side": jvm.get(["j", "aB:I"]),
        "play_ms": jvm.get(["j", "a:J"]),
    }


def _slot_expect(s: dict) -> dict:
    bag = [[c if 0 < c else 0 for c in side] for side in s["bag"]]
    return {
        "gil": s["gil"], "map_id": s["map_id"], "map_name": s["map_name"],
        "flags": [s["event_flags"][b] for b in (1, 2, 3, 4)],
        "vars": [s["event_vars"][b] for b in (1, 3, 4)],
        "members": [(m["name"], m["job"], m["exp"]) for m in s["members"]],
        "party": s["party"], "side": s["side"], "play_ms": s["play_time_s"] * 1000,
        "bag_raw": bag,
    }


def compare_slot(mem: dict, exp: dict, item_types) -> list:
    errs = []
    for k in ("gil", "map_id", "map_name", "flags", "vars", "party", "side", "play_ms"):
        if mem[k] != exp[k]:
            errs.append(k)
    if [tuple(x) for x in mem["members"]] != [tuple(x) for x in exp["members"]]:
        errs.append("members")
    # the reader drops bag entries whose item type >= 25 (method_883)
    for side in range(2):
        for i, c in enumerate(exp["bag_raw"][side]):
            want = 0 if item_types[i] >= 25 else c
            if mem["bag"][side][i] != want:
                errs.append(f"bag[{side}][{i}]")
                break
    return errs


def random_slot(g: random.Random, base: dict) -> dict:
    """A synthetic slot derived from a decoded template: every verbatim field randomised."""
    s = json.loads(json.dumps(base))
    s["gil"] = [g.randrange(0, 1 << 31), g.randrange(0, 1 << 31)]
    s["play_time_s"] = g.randrange(0, 3599940)
    s["map_id"] = g.randrange(0, 1 << 15)
    s["map_name"] = g.choice(["", "テスト", "ABC", "城下町"])
    s["side"] = g.randrange(2)
    for b, n in S.FLAG_BANKS:
        s["event_flags"][b] = [g.randrange(-1 << 31, 1 << 31) for _ in range(n)]
    for b, n in S.VAR_BANKS:
        s["event_vars"][b] = [g.randrange(-1 << 31, 1 << 31) for _ in range(n)]
    s["bag"] = [[g.choice([0, 0, 0, 1, 5, 99, 120]) for _ in range(640)] for _ in range(2)]
    s["party"] = [[g.choice([-1, 0, 1, 2, 3, 4, 5, 6, 7]) for _ in range(5)] for _ in range(2)]
    for m in s["members"]:
        m["exp"] = g.randrange(0, 1 << 31)
    return s


def cmd_saves(args):
    from ffd.containers.sp import parse_sp
    total_bad = 0
    for ch in (args.sp.split(",") if args.sp else BOOTABLE):
        raw = Path(_sp(ch)).read_bytes()[64:]
        dec = S.scratchpad_saves(raw)
        items = T.parse_table(parse_sp(str(_sp(ch)))["boot_data.dat"], "items")
        types = [it["field_258"] if it else 25 for it in items] + [25] * (640 - len(items))
        with _jvm(args) as jvm:
            jvm.boot(_sp(ch), seed=1)
            jvm.step(TABLES_READY)
            for slot, s in enumerate(dec["slots"]):
                if s is None:
                    continue
                assert S.encode_slot(s) == raw[S.SLOT_OFFSETS[slot]:S.SLOT_OFFSETS[slot] + S.SLOT_SIZE]
                ok = jvm.call(*SLOT_LOAD, slot)["ret"]
                errs = compare_slot(_slot_memory(jvm), _slot_expect(s), types) if ok else ["reader rejected"]
                img = bytes(v & 255 for v in jvm.call(*SLOT_WRITE, [0] * S.SLOT_SIZE, False, args_out=True)["args"][0])
                orig = raw[S.SLOT_OFFSETS[slot]:S.SLOT_OFFSETS[slot] + S.SLOT_SIZE]
                diff = [k for k in range(S.SLOT_SIZE) if img[k] != orig[k]]
                print(f"{ch} slot {slot}: model round-trip identical; reader {('OK' if not errs else errs)}; "
                      f"game re-write differs at {len(diff)} bytes {diff[:6]}")
                total_bad += len(errs)
            if args.n:
                g = random.Random(args.seed + hash(ch) % 1000)
                base = next((s for s in dec["slots"] if s), None)
                for _ in range(args.n if base else 0):
                    s = random_slot(g, base)
                    img = S.encode_slot(s)
                    ok = jvm.call(*SLOT_READ, list(img))["ret"]
                    errs = compare_slot(_slot_memory(jvm), _slot_expect(s), types) if ok else ["reader rejected"]
                    total_bad += len(errs)
                    if errs:
                        print("  synthetic slot mismatch:", errs[:5])
                    # a corrupted checksum must be rejected
                    bad_img = bytearray(img)
                    bad_img[4449] ^= 0x55
                    rej = jvm.call(*SLOT_READ, list(bad_img))["ret"]
                    if rej:
                        total_bad += 1
                        print("  corrupted checksum accepted?!")
                print(f"  {args.n if base else 0} synthetic slots through the original reader")
    print("saves:", "OK" if not total_bad else f"{total_bad} problems")
    return 1 if total_bad else 0


# ----------------------------------------------------------- progression
JOB_STATUS = ("j", "a", "(Lm;Z)V")         # class_20.method_907 (SetJobStatus -> method_918)
MEMBERS = ("j", "a:[Lm;")                 # class_20.field_993


def progression_ctx(jvm, tables):
    from ffd.mobile.progression import Ctx
    sb = lambda v: bytes(x & 255 for x in v)
    jobs_bits = jvm.get(["j", "j:[B"])
    return Ctx(tables, tables["levels"], magic_tree=sb(jvm.get(["j", "m:[B"])),
               side=jvm.get(["j", "aB:I"]),
               side_magic=[sb(x) for x in jvm.get(["j", "c:[[B"])],
               side_abilities=[sb(x) for x in jvm.get(["j", "d:[[B"])],
               unlocked_jobs=int.from_bytes(sb(jobs_bits), "little"),
               memory_pool=jvm.get(["j", "F:[I"]))


def random_member_edit(g, m, tables):
    """Randomise the inputs SetJobStatus / SetMemberEquipStatus read."""
    items = tables["items"]
    real_jobs = [j for j in range(min(20, len(tables["jobs"])))]
    e = {}
    e["field_176"] = g.choice(real_jobs)
    lv_exp = [r["exp"] for r in tables["levels"]]
    e["field_177"] = g.choice([0, g.randrange(0, max(1, max(lv_exp))), max(lv_exp) + g.randrange(10)])
    e["field_197"] = [g.choice([0, 0, 1, 3, 7, 12, 20]) for _ in range(20)]
    e["field_178"] = g.choice([0, 0, g.randrange(0, 16384)])
    e["field_179"] = g.choice([0, 0, g.randrange(0, 1024)])
    e["field_175"] = g.randrange(2)
    eq = []
    for slot in range(5):
        pool = [i for i, it in enumerate(items) if it and it["field_256"]]
        eq.append(0 if g.random() < 0.3 else g.choice(pool))
    e["field_181"] = eq
    e["field_232"] = [g.choice([0, 0, g.randrange(0, len(tables["abilities"]))]) for _ in range(6)]
    e["field_201"] = g.randrange(0, 10000)
    e["field_202"] = g.randrange(0, 1000)
    e["field_183"] = [g.choice([0, 0, g.randrange(-128, 128)]) for _ in range(32)]
    e["field_184"] = [g.choice([0, 0, g.randrange(-128, 128)]) for _ in range(16)]
    return e


def cmd_progression(args):
    from ffd.containers.sp import parse_sp
    from ffd.mobile import progression as P
    from ffd.mobile.symbols import decl_field_map, to_decomp, to_obf
    fmap = decl_field_map(J.DEFAULT_JAR if not args.jar else args.jar, "class_7")
    total = bad = 0
    for ch in (args.sp.split(",") if args.sp else BOOTABLE):
        boot = parse_sp(str(_sp(ch)))["boot_data.dat"]
        tables = T.parse_all(boot)
        g = random.Random(args.seed + len(ch))
        with _jvm(args) as jvm:
            jvm.boot(_sp(ch), seed=1)
            jvm.step(TABLES_READY)
            jvm.call(*SLOT_LOAD, 0)
            for trial in range(args.n):
                idx = g.choice(range(8)) if g.random() < 0.8 else g.randrange(20)
                path = [MEMBERS[0], MEMBERS[1], idx]
                edit = random_member_edit(g, None, tables)
                jvm.set(path, to_obf(edit, fmap))
                before = to_decomp(jvm.get(path, depth=3), fmap)
                ctx = progression_ctx(jvm, tables)
                reset = g.random() < 0.5
                err = None
                try:
                    jvm.call(*JOB_STATUS, {"path": path}, reset)
                except J.OracleError as e:
                    err = str(e).splitlines()[0]
                after = to_decomp(jvm.get(path, depth=3), fmap)
                model = json.loads(json.dumps(before))
                merr = None
                try:
                    P.job_status(ctx, model, reset)
                except Exception as e:                   # noqa: BLE001
                    merr = repr(e)
                total += 1
                if (err is None) != (merr is None):
                    bad += 1
                    print(f"{ch} #{trial}: exception mismatch jar={err} model={merr}")
                    continue
                if err:
                    continue
                diffs = [k for k in after if after[k] != model.get(k)]
                if diffs:
                    bad += 1
                    if bad <= 8:
                        print(f"{ch} #{trial} member {idx} job {edit['field_176']} reset={reset}: {diffs[:8]}")
                        for k in diffs[:3]:
                            print(f"    {k}: jar {after[k]}\n    {' ' * len(k)}  model {model.get(k)}")
        print(f"{ch}: {args.n} SetJobStatus runs")
    print(f"progression: {total} cases, {bad} mismatches")
    return 1 if bad else 0


ADD_AP = ("j", "b", "(II)Z")             # class_20.method_926 (AddAp)
PARTY, PARTY_SIDE, JOB_CAP = ("j", "c:[[I"), ("j", "aA:I"), ("j", "r:I")
AP_REPORT = (("j", "d:I"), ("j", "e:[I"), ("j", "d:[I"))   # field_915 count, field_920 kinds, field_919 ids


def cmd_ap(args):
    """AddAp (j.b(II)Z): job points, job levels and what they teach, vs progression.add_ap."""
    from ffd.containers.sp import parse_sp
    from ffd.mobile import progression as P
    from ffd.mobile.symbols import decl_field_map, to_decomp, to_obf
    fmap = decl_field_map(J.DEFAULT_JAR if not args.jar else args.jar, "class_7")
    total = bad = 0
    for ch in (args.sp.split(",") if args.sp else BOOTABLE):
        boot = parse_sp(str(_sp(ch)))["boot_data.dat"]
        tables = T.parse_all(boot)
        g = random.Random(args.seed + len(ch))
        cbad = 0
        with _jvm(args) as jvm:
            jvm.boot(_sp(ch), seed=1)
            jvm.step(TABLES_READY)
            jvm.call(*SLOT_LOAD, 0)
            for trial in range(args.n):
                side = jvm.get(list(PARTY_SIDE))
                party = jvm.get(list(PARTY))[side]
                slot = g.choice([0, 1, 2, 3, 4, 0, 1, 5])
                mid = party[slot] if slot < 5 else -1
                if mid >= 0:
                    edit = random_member_edit(g, None, tables)
                    j = edit["field_176"]
                    lv = g.randrange(0, 21)
                    edit["field_197"][j] = lv
                    edit["field_198"] = [g.choice([lv, lv + 1, lv + 3, 20]) for _ in range(20)]
                    edit["field_199"] = [g.randrange(0, 200) for _ in range(20)]
                    edit["field_184"] = [g.choice([0, -1, g.randrange(-128, 128)]) for _ in range(16)]
                    jvm.set([MEMBERS[0], MEMBERS[1], mid], to_obf(edit, fmap))
                    jvm.call(*JOB_STATUS, {"path": [MEMBERS[0], MEMBERS[1], mid]}, True)
                cap = g.choice([20, 20, g.randrange(1, 21)])
                jvm.set(list(JOB_CAP), cap)
                ap = g.choice([0, 1, 5, 30, 100, 999, 40000, -5])
                before = [to_decomp(x, fmap) for x in jvm.get(list(MEMBERS), depth=3)]
                ctx = progression_ctx(jvm, tables)
                jvm.set(list(AP_REPORT[0]), 0)
                err = None
                try:
                    ret = jvm.call(*ADD_AP, slot, ap)["ret"]
                except J.OracleError as e:
                    err, ret = str(e).splitlines()[0], None
                after = [to_decomp(x, fmap) for x in jvm.get(list(MEMBERS), depth=3)]
                n = jvm.get(list(AP_REPORT[0]))
                jrep = list(zip(jvm.get(list(AP_REPORT[1]))[:n], jvm.get(list(AP_REPORT[2]))[:n]))
                model = json.loads(json.dumps(before))
                merr = None
                try:
                    mret, mrep = P.add_ap(ctx, party, model, slot, ap, cap)
                except Exception as e:               # noqa: BLE001
                    merr, mret, mrep = repr(e), None, []
                total += 1
                problems = []
                if (err is None) != (merr is None):
                    problems.append(f"exception jar={err} model={merr}")
                elif err is None:
                    if ret != mret:
                        problems.append(f"ret jar={ret} model={mret}")
                    if [list(x) for x in jrep] != [list(x) for x in mrep]:
                        problems.append(f"report jar={jrep} model={mrep}")
                    for i, (a, b) in enumerate(zip(after, model)):
                        for k in a:
                            if a[k] != b.get(k):
                                problems.append(f"member{i}.{k}")
                if problems:
                    bad += 1
                    cbad += 1
                    if cbad <= args.show:
                        print(f"{ch} #{trial} slot {slot} ap {ap}: {problems[:6]}")
        print(f"{ch}: {args.n} AddAp calls, {cbad} mismatches")
    print(f"ap: {total} cases, {bad} mismatches")
    return 1 if bad else 0


# ---------------------------------------------------------------- battle
PHYS_DAMAGE = ("c", "a", "(Lb;Lb;I)I")    # class_16.method_710 (CalcPhysicAttackDmg)
NORMAL_ATTACK = ("c", "b", "(Lb;Z)V")     # class_16.method_711 (SetNormalPhysicAttack)
SPELL_ATTACK = ("c", "a", "(Lb;ZZI)V")    # class_16.method_712 (SetNormalMagicAttack)
MAGIC_HIT = ("c", "a", "(Lb;Lb;Z)Z")      # class_16.method_713 (IsMagicHit)
ABILITY_DAMAGE = ("c", "a", "(Lb;Lb;)I")  # class_16.method_715 (CalcMagicDmg)
SIDE_MODS = ("c", "m:[I")                 # class_16.field_539 (c.n:[I is the new second table)
BATTLE_FLAGS = ("c", "S:I")               # class_16.field_609
SELECTED, SELECTED_N = ("c", "d:[Lb;"), ("c", "ap:I")    # class_16.field_637 / field_636
COVER = ("c", "e:[Lb;")                                   # class_16.field_639
TARGETS_N = ("c", "ao:I")                                 # class_16.field_634
MAGIC_DAMAGE = ("c", "a", "(Lb;Lb;)V")    # class_16.method_720 (SetMagicDamage)
MAGIC_ATTACK = ("c", "D", "(Lb;)V")       # class_16.method_721
SIDE_REBUILD = ("c", "N", "()V")          # class_16.method_816
ACTORS = ("c", "a:[Lb;")                  # class_16.field_540
SIDE_MODS2 = ("c", "n:[I")                # second modifier table
FIELD_MAGIC = ("c", "N:I")                # class_16.field_597
SPEED = ("c", "Q:I")                      # class_16.field_605
BATTLE_KINDS = ("phys", "normal", "spell", "mhit", "ability", "mdamage", "magic", "sidemods")
NEEDS_ACTORS = ("mdamage", "magic", "sidemods")






def _actor_problems(name, jx, mx):
    out = []
    for k in jx:
        if k not in mx or k in ("field_685",):
            continue
        if k == "field_789":
            if (jx[k] is None) != (mx[k] is None):
                out.append(f"{name}.{k} jar={'set' if jx[k] is not None else None} "
                           f"model={'set' if mx[k] is not None else None}")
            continue
        if jx[k] != mx[k]:
            out.append(f"{name}.{k} jar={jx[k]} model={mx[k]}")
    return out


def cmd_battle(args):
    """Battle routines on random actors: --kind phys|normal|spell|mhit|ability (or all)."""
    from ffd.containers.sp import parse_sp
    from ffd.mobile import battle as B
    from ffd.mobile.symbols import decl_field_map, to_decomp, to_obf
    jar = J.DEFAULT_JAR if not args.jar else args.jar
    fa = decl_field_map(jar, "class_17")
    fm = decl_field_map(jar, "class_7")
    kinds = BATTLE_KINDS if args.kind == "all" else tuple(args.kind.split(","))
    total = bad = 0
    exported = [] if args.export else None
    for ch in (args.sp.split(",") if args.sp else BOOTABLE):
        boot = parse_sp(str(_sp(ch)))["boot_data.dat"]
        tables = T.parse_all(boot)
        n_magic = len(tables["magic"])
        with _jvm(args) as jvm:
            jvm.boot(_sp(ch), seed=1)
            jvm.step(TABLES_READY)
            jvm.call(*SLOT_LOAD, 0)
            names = ["A", "T0", "T1", "T2", "C0", "C1", "C2"]
            slots = [f"S{i}" for i in range(13)]
            for h in names + slots:
                jvm.new("b", h)
            for i, h in enumerate(slots):
                jvm.set([*ACTORS, i], {"h": h})
            mg = tables["magic"]
            special = [i for i, m in enumerate(mg) if m["field_159"][0] in (3, 4, 5) or m["field_162"] in (2, 3)
                       or m["field_159"][9] or m["field_159"][7] or m["field_159"][1] in (2, 3, 4)
                       or m["field_164"] & 0x2c2]
            for kind in kinds:
                g = random.Random(args.seed + len(ch) + 7919 * BATTLE_KINDS.index(kind))
                kbad = 0
                for trial in range(args.n):
                    n_sel = 1 if kind in ("phys", "mhit") else g.choice([1, 1, 2, 3])
                    sides = {h: g.random() < 0.5 for h in names}
                    idxs = {h: g.randrange(8) for h in names}
                    f209s = {}
                    for idx in set(idxs[h] for h in names if sides[h]):
                        f209 = [0] * 32
                        f209s[idx] = f209
                        for k in (3, 4, 19, 20, 22, 23, 24, 26, 27):
                            if g.random() < 0.3:
                                f209[k] = g.choice([-50, 10, 25, 50, 150])
                        jvm.set(["j", "a:[Lm;", idx, "c:[I"], f209)
                        jvm.set(["j", "a:[Lm;", idx, "A:I"], g.choice([0, 0, 16]))
                    recs = {h: random_actor(g, tables["items"], sides[h], idxs[h], n_magic) for h in names}
                    if g.random() < 0.5:
                        recs["A"]["field_779"] = g.choice(special)
                    for i in range(3):                       # cover substitution only for selected targets
                        if g.random() < 0.15:
                            recs[f"T{i}"]["field_723"] |= 4
                        else:
                            recs[f"T{i}"]["field_723"] &= ~4
                    side = [g.choice([0, 0, 0, 10, -20, 50]) for _ in range(12)] + [
                        0, 0, _bits(g, 9, 0.3), g.choice([50, 100, 150]), g.choice([0, 0, 3])]
                    flags = g.choice([0, 0x10000, 512, _bits(g, 20, 0.1)])
                    seed = g.randrange(1 << 40)
                    for h in names:
                        vals = to_obf(recs[h], fa)
                        vals["a:Lm;"] = {"path": ["j", "a:[Lm;", idxs[h]]} if sides[h] else None
                        jvm.fill(["@" + h], vals)
                    srecs = {}
                    if kind in NEEDS_ACTORS:
                        for i, h in enumerate(slots):
                            r = random_actor(g, tables["items"], i < 5, i % 8, n_magic)
                            r["field_683"] = g.random() < 0.7
                            r["field_687"] = 0 if i < 5 else 1
                            if g.random() < 0.4:
                                r["field_722"] |= 0x200000
                                r["field_792"] = g.choice(special)
                            srecs[h] = r
                            vals = to_obf(r, fa)
                            vals["a:Lm;"] = None
                            jvm.fill(["@" + h], vals)
                    side2 = [g.choice([0, 0, 0, 5, -10]) for _ in range(12)] + [0] * 5
                    speed = g.choice([30, 38, 45, 50, 56, 62])
                    fmagic = g.choice([0, 0, g.randrange(n_magic)])
                    jvm.set(list(SIDE_MODS2), side2)
                    jvm.set(list(SPEED), speed)
                    jvm.set(list(FIELD_MAGIC), fmagic)
                    for i in range(13):
                        jvm.set([*SELECTED, i], {"h": f"T{i}"} if i < n_sel else None)
                        jvm.set([*COVER, i], {"h": f"C{i}"} if i < n_sel else None)
                    jvm.set(list(SELECTED_N), n_sel)
                    jvm.set(list(SIDE_MODS), side)
                    jvm.set(list(BATTLE_FLAGS), flags)
                    # ---- the call
                    if kind == "phys":
                        pct = g.choice([0, 100, 100, 50, 150])
                        call, margs = PHYS_DAMAGE, ({"h": "A"}, {"h": "T0"}, pct)
                    elif kind == "normal":
                        heal = g.random() < 0.2
                        call, margs = NORMAL_ATTACK, ({"h": "A"}, heal)
                    elif kind == "spell":
                        use_int, heal, power = g.random() < 0.5, g.random() < 0.2, g.choice([0, 5, 20, 60, 120, 400])
                        call, margs = SPELL_ATTACK, ({"h": "A"}, use_int, heal, power)
                    elif kind == "mhit":
                        retry = g.random() < 0.3
                        call, margs = MAGIC_HIT, ({"h": "A"}, {"h": "T0"}, retry)
                    elif kind == "ability":
                        call, margs = ABILITY_DAMAGE, ({"h": "A"}, {"h": "T0"})
                    elif kind == "mdamage":
                        call, margs = MAGIC_DAMAGE, ({"h": "A"}, {"h": "T0"})
                    elif kind == "magic":
                        call, margs = MAGIC_ATTACK, ({"h": "A"},)
                    else:
                        call, margs = SIDE_REBUILD, ()
                    jvm.rng(seed=seed, reset_count=True)
                    err = ret = None
                    try:
                        ret = jvm.call(*call, *margs)["ret"]
                    except J.OracleError as e:
                        err = str(e).splitlines()[0]
                    draws = jvm.rng()["draws"]
                    jx = {h: to_decomp(jvm.get(["@" + h], depth=2), fa) for h in names}
                    sx = {h: to_decomp(jvm.get(["@" + h], depth=2), fa) for h in srecs}
                    n_targets = jvm.get(list(TARGETS_N))
                    jstat = {"side": jvm.get(list(SIDE_MODS)), "side2": jvm.get(list(SIDE_MODS2)),
                             "flags": jvm.get(list(BATTLE_FLAGS)), "field_magic": jvm.get(list(FIELD_MAGIC))}
                    members = [to_decomp(x, fm) for x in jvm.get(list(MEMBERS), depth=3)]
                    # ---- the model
                    bt = B.MBattle(tables["items"], B.JavaRandom(seed), members, tables["magic"])
                    bt.side, bt.flags = list(side), flags
                    bt.side2, bt.speed, bt.field_magic = list(side2), speed, fmagic
                    mx = json.loads(json.dumps(recs))
                    ms = json.loads(json.dumps(srecs))
                    for h in ms:
                        ms[h]["field_685"] = None
                    bt.actors = [ms[h] for h in slots] if ms else []
                    for h in names:
                        mx[h]["field_685"] = members[idxs[h]] if sides[h] else None
                    bt.selected = [mx[f"T{i}"] for i in range(n_sel)]
                    bt.cover = [mx[f"C{i}"] for i in range(n_sel)] + [None] * (13 - n_sel)
                    merr = mret = None
                    try:
                        if kind == "phys":
                            mret = B.phys_damage(bt, mx["A"], mx["T0"], margs[2])
                        elif kind == "normal":
                            B.normal_attack(bt, mx["A"], margs[1])
                        elif kind == "spell":
                            B.spell_attack(bt, mx["A"], *margs[1:])
                        elif kind == "mhit":
                            mret = B.magic_hit(bt, mx["A"], mx["T0"], margs[2])
                        elif kind == "ability":
                            mret = B.ability_damage(bt, mx["A"], mx["T0"])
                        elif kind == "mdamage":
                            B.magic_damage(bt, mx["A"], mx["T0"])
                        elif kind == "magic":
                            B.magic_attack(bt, mx["A"])
                        else:
                            B.rebuild_side_mods(bt)
                    except Exception as e:                   # noqa: BLE001
                        merr = repr(e)
                    total += 1
                    problems = []
                    if (err is None) != (merr is None):
                        problems.append(f"exception jar={err} model={merr}")
                    elif err is None:
                        if ret != mret:
                            problems.append(f"ret jar={ret} model={mret}")
                        if draws != bt.rng.draws:
                            problems.append(f"draws jar={draws} model={bt.rng.draws}")
                        if kind in ("normal", "spell", "magic") and n_targets != len(bt.targets):
                            problems.append(f"targets jar={n_targets} model={len(bt.targets)}")
                        for k, mv in (("side", bt.side), ("side2", bt.side2), ("flags", bt.flags),
                                      ("field_magic", bt.field_magic)):
                            if jstat[k] != mv:
                                problems.append(f"{k} jar={jstat[k]} model={mv}")
                        for h in names:
                            problems += _actor_problems(h, jx[h], mx[h])
                        for h in sx:
                            problems += _actor_problems(h, sx[h], ms[h])
                    if problems:
                        bad += 1
                        kbad += 1
                        if kbad <= args.show:
                            print(f"{ch} {kind} #{trial}: {problems[:5]}")
                    elif exported is not None and kind in V.VECTOR_KINDS and len(exported) < args.export_n * (
                            1 + V.VECTOR_KINDS.index(kind)) and (kind == "spell" or not sides["A"]):
                        vec = {"kind": kind, "seed": seed, "side": side, "side2": side2, "flags": flags,
                               "selected": n_sel,
                               "args": {"phys": lambda: {"pct": margs[2]}, "normal": lambda: {"heal": margs[1]},
                                        "spell": lambda: {"use_int": margs[1], "heal": margs[2],
                                                          "power": margs[3]}}[kind](),
                               "actors": {}}
                        used = ["A", "T0"] if kind == "phys" else (
                            ["A"] + [f"T{i}" for i in range(n_sel)] + [f"C{i}" for i in range(n_sel)])
                        for h in used:
                            r = json.loads(json.dumps(recs[h]))
                            r.pop("field_816", None)
                            r["member_209"] = f209s[idxs[h]] if sides[h] else None
                            vec["actors"][h] = r
                        after = {h: {k: ("A" if (k == "field_789" and mx[h][k] is not None) else mx[h][k])
                                     for k in recs[h] if k not in ("field_685", "field_816")} for h in used}
                        out = {"ret": ret, "error": True if err else None, "draws": draws,
                               "n_targets": n_targets if kind in ("normal", "spell") else None,
                               "changed": {h: {k: v for k, v in after[h].items() if v != recs[h].get(k)}
                                           for h in used}}
                        same = V.check_battle(vec, out)
                        if same:
                            vec["out"] = out
                            exported.append(vec)
                print(f"{ch}: {kind} {args.n} runs, {kbad} mismatches")
    print(f"battle {','.join(kinds)}: {total} cases, {bad} mismatches")
    if exported is not None:
        doc = {"schema": "fforacle.mobile.battle/1",
               "source": "FFL Mobile jar under the JVM oracle (tools/mobile_oracle.py battle --export)",
               "note": "synthetic actors; outputs recorded from the jar; replay: ffd.mobile.vectors.replay_battle",
               "vectors": exported}
        Path(args.export).write_text(json.dumps(doc, separators=(",", ":"), ensure_ascii=False) + "\n",
                                     encoding="utf-8")
        print("wrote", args.export, len(exported), "vectors")
    return 1 if bad else 0


# ------------------------------------------------------------------ maps
MAP_BYTES = ("j", "a", "(I)[B")           # class_20.method_1120
MAP_LOAD = ("i", "a", "([I)Z")            # class_10.method_190
MAP_FIELDS = {                            # class_10 statics after method_190
    "w": "y:I", "h": "z:I", "bgm": "A:I", "flags_a": "B:I", "field_358": "D:I", "field_302": "i:I",
    "field_299": "h:I", "flags": "C:I", "name": "a:Ljava/lang/String;",
    "layers": "a:[[S", "attrs": "a:[[B", "n_npcs": "F:I", "n_triggers": "g:I", "triggers": "d:[I",
    "npc_records": "b:[[B", "npc_commands": "a:[[[B", "npc_counts": "J:[I",
    "capk": "a:[[[I", "capk_trailer": "m:[[I", "tilesets": "l:[[I",
}


def _sb(v):
    return None if v is None else bytes(x & 255 for x in v)


def cmd_maps(args):
    """Map records: bytes (j.a(I)[B) for every map; parse (i.a([I)Z) for --load maps per chapter."""
    from ffd.containers.sp import parse_sp
    from ffd.mobile import maps as M
    total = bad = 0
    for ch in (args.sp.split(",") if args.sp else BOOTABLE):
        files = parse_sp(str(_sp(ch)))
        d = T.parse_pack_directory(files["boot_data.dat"])
        ids = sorted(d)
        g = random.Random(args.seed + len(ch))
        load = ids if args.load <= 0 else sorted(g.sample(ids, min(args.load, len(ids))))
        cbad = 0
        failed = []

        def session():
            j = _jvm(args).__enter__()
            j.boot(_sp(ch), seed=1)
            j.step(TABLES_READY)
            j.call(*SLOT_LOAD, 0)
            return j

        jvm = session()
        try:
            for mid in ids + [-1, max(ids) + 1]:
                total += 1
                jb = _sb(jvm.call(*MAP_BYTES, mid)["ret"])
                if jb != M.map_bytes(files, mid, d):
                    bad += 1
                    cbad += 1
                    print(f"{ch} map {mid}: bytes differ")
            for mid in load:
                m = M.parse_map(M.map_bytes(files, mid, d))
                try:
                    ok = jvm.call(*MAP_LOAD, [mid, -1, 0, 0, 0, 0])["ret"]
                except J.OracleError as e:          # the loader needs game state this harness lacks
                    failed.append((mid, str(e).splitlines()[0][-80:]))
                    jvm.close()
                    jvm = session()
                    continue
                total += 1
                lo, hi = M.map_id_range(files["boot_data.dat"])
                if ok != (lo <= mid <= hi):
                    bad += 1
                    cbad += 1
                    print(f"{ch} map {mid}: loader returned {ok}, id range {lo}..{hi}")
                if not ok:
                    continue
                got = {k: jvm.get(["i", v], depth=3) for k, v in MAP_FIELDS.items()}
                n = m["npcs"]
                exp = {"w": m["w"], "h": m["h"], "bgm": m["bgm"], "flags_a": m["flags_a"],
                       "field_358": m["field_358"], "field_302": m["field_302"], "field_299": m["field_299"],
                       "flags": m["flags"], "name": m["name"], "n_npcs": len(n), "n_triggers": len(m["triggers"]),
                       "triggers": [v for t in m["triggers"] for v in (t["id"], t["type"], t["x0"], t["y0"], t["x1"], t["y1"])],
                       "layers": [x if x is not None else None for x in m["layers"]],
                       "attrs": [None if a is None else [b - 256 if b > 127 else b for b in a] for a in m["attrs"]]}
                problems = []
                for k, v in exp.items():
                    if got[k] != v:
                        problems.append(k)
                recs = got["npc_records"][:len(n)]
                cmds = got["npc_commands"][:len(n)]
                for i, npc in enumerate(n):
                    if _sb(recs[i])[:60] != npc["record"]:
                        problems.append(f"npc{i}.record")
                    if [_sb(c) for c in (cmds[i] or [])] != npc["commands"]:
                        problems.append(f"npc{i}.commands")
                    if got["npc_counts"][i] != len(npc["commands"]):
                        problems.append(f"npc{i}.count")
                capk = files["capk.dat"]
                for slot, ts in enumerate(t for t in m["tilesets"] if t != -1):
                    c = M.parse_capk(capk, ts, slot)
                    if got["capk"][slot][:len(c["tiles"])] != c["tiles"]:
                        problems.append(f"capk{slot}.tiles")
                    if got["capk_trailer"][slot][:4] != c["trailer"]:
                        problems.append(f"capk{slot}.trailer")
                if problems:
                    bad += 1
                    cbad += 1
                    if cbad <= args.show:
                        print(f"{ch} map {mid}: {problems[:6]}")
        finally:
            jvm.close()
        if failed:
            print(f"{ch}: {len(failed)} maps not loadable from a title-screen state: {failed[:3]}")
        print(f"{ch}: {len(ids)} map records, {len(load)} loaded, {cbad} mismatches")
    print(f"maps: {total} checks, {bad} mismatches")
    return 1 if bad else 0


# ------------------------------------------------------------- field VM
EVENT_OP = ("i", "b", "([B[I)V")          # class_10.method_482 (the field event dispatcher)
G5_VARS, G5_FLAGS = (("j", "s:I"), ("j", "t:I")), ("j", "u:I")     # field_987 / 988, field_990
GIL, GIL_SIDE, GIL_MAX = ("j", "E:[I"), ("j", "aB:I"), ("j", "ax:I")
AREAS, AREA_N = ("i", "d:[I"), ("i", "g:I")
SHOP = (("j", "h:I"), ("j", "j:I"), ("j", "i:I"), ("j", "g:[I"))     # field_925 type, 927 title, 926 n, 928 ids










def cmd_fieldvm(args):
    """Field event VM data/flow ops (i.b([B[I)V) on random state vs ffd.mobile.field_vm."""
    from ffd.mobile.symbols import decl_field_map, to_decomp
    fm = decl_field_map(J.DEFAULT_JAR if not args.jar else args.jar, "class_7")
    total = bad = skipped = 0
    exported = [] if args.export else None
    for ch in (args.sp.split(",") if args.sp else BOOTABLE):
        g = random.Random(args.seed + len(ch))
        with _jvm(args) as jvm:
            jvm.boot(_sp(ch), seed=1)
            jvm.step(TABLES_READY)
            jvm.call(*SLOT_LOAD, 0)
            members = [to_decomp(x, fm) for x in jvm.get(list(MEMBERS), depth=3)]
            cbad = 0
            for trial in range(args.n):
                f = FV.MField()
                f.members = members
                for bnk, n in FV.VAR_SIZES.items():
                    f.vars[bnk] = [g.choice([0, 0, 1, 5, -3, g.randrange(-1000, 1000), g.randrange(32)]) for _ in range(n)]
                for bnk, n in FV.FLAG_WORDS.items():
                    f.flags[bnk] = [FV.s32(g.getrandbits(32)) for _ in range(n)]
                f.g5_vars = [g.randrange(-10, 50), g.randrange(-10, 50)]
                f.g5_flags = FV.s32(g.getrandbits(32))
                na = g.randrange(1, 5)
                f.areas = [g.randrange(0, 64) for _ in range(6 * na)]
                f.side = g.randrange(2)
                f.gil = [g.randrange(0, 10 ** 6), g.randrange(0, 10 ** 6)]
                f.gil_max = g.choice([99999999, 9999999])
                op = random_vm_op(g)
                frame = [g.randrange(5) for _ in range(17)]
                seed = g.randrange(1 << 40)
                for bnk in FV.VAR_SIZES:
                    jvm.set(["i", FV.VAR_STATICS[bnk]], f.vars[bnk])
                    jvm.set(["i", FV.FLAG_STATICS[bnk]], f.flags[bnk])
                jvm.set(list(G5_VARS[0]), f.g5_vars[0])
                jvm.set(list(G5_VARS[1]), f.g5_vars[1])
                jvm.set(list(G5_FLAGS), f.g5_flags)
                jvm.set(list(AREAS), f.areas)
                jvm.set(list(AREA_N), na)
                jvm.set(list(GIL), f.gil)
                jvm.set(list(GIL_SIDE), f.side)
                jvm.set(list(GIL_MAX), f.gil_max)
                state0 = V.fieldvm_state(f)
                # model first: skip cases it does not cover
                f.rng = FV.JavaRandom(seed)
                mframe = list(frame)
                merr = None
                try:
                    FV.run_op(f, op, mframe)
                except NotImplementedError:
                    skipped += 1
                    continue
                except Exception as e:                   # noqa: BLE001
                    merr = type(e).__name__
                jvm.rng(seed=seed, reset_count=True)
                err = None
                try:
                    r = jvm.call(*EVENT_OP, [b - 256 if b > 127 else b for b in op], frame, args_out=True)
                    jframe = r["args"][1]
                except J.OracleError as e:
                    err, jframe = str(e).splitlines()[0], None
                total += 1
                problems = []
                if (err is None) != (merr is None):
                    problems.append(f"exception jar={err} model={merr}")
                elif err is None:
                    if jframe != mframe:
                        problems.append(f"frame jar={jframe} model={mframe}")
                    if jvm.rng()["draws"] != f.rng.draws:
                        problems.append("draws")
                    for bnk in FV.VAR_SIZES:
                        if jvm.get(["i", FV.VAR_STATICS[bnk]]) != f.vars[bnk]:
                            problems.append(f"vars{bnk}")
                        if jvm.get(["i", FV.FLAG_STATICS[bnk]]) != f.flags[bnk]:
                            problems.append(f"flags{bnk}")
                    if [jvm.get(list(G5_VARS[0])), jvm.get(list(G5_VARS[1]))] != f.g5_vars:
                        problems.append("bank5 vars")
                    if jvm.get(list(G5_FLAGS)) != f.g5_flags:
                        problems.append("bank5 flags")
                    if jvm.get(list(GIL)) != f.gil:
                        problems.append(f"gil jar={jvm.get(list(GIL))} model={f.gil}")
                    if op[0] == 0x4f:
                        js = [jvm.get(list(x)) for x in SHOP]
                        ms = [f.shop["type"], f.shop["title"], f.shop["count"], f.shop["ids"]]
                        if js != ms:
                            problems.append(f"shop jar={js} model={ms}")
                if problems:
                    bad += 1
                    cbad += 1
                    if cbad <= args.show:
                        print(f"{ch} #{trial} op {op.hex(' ')}: {problems[:4]}")
                elif exported is not None and len(exported) < args.export_n and not (
                        (op[0] == 0x03 and op[1] == 4) or (op[0] == 0x3d and 4 in (op[3], op[13]))):
                    vec = {"op": list(op), "frame": frame, "seed": seed, "state": state0}
                    out = {"error": True if err else None, "frame": jframe if err is None else None,
                           "draws": f.rng.draws, "changes": V.state_changes(state0, V.fieldvm_state(f)),
                           "shop": f.shop if op[0] == 0x4f else None}
                    if V.check_fieldvm(vec, out):
                        vec["out"] = out
                        exported.append(vec)
            print(f"{ch}: {args.n} field-VM ops, {cbad} mismatches")
    print(f"fieldvm: {total} cases, {bad} mismatches, {skipped} skipped (outside the model)")
    if exported is not None:
        doc = {"schema": "fforacle.mobile.fieldvm/1",
               "source": "FFL Mobile jar under the JVM oracle (tools/mobile_oracle.py fieldvm --export)",
               "note": "synthetic VM state (sparse: non-zero entries) and ops; outputs recorded from i.b([B[I)V; "
                       "replay: ffd.mobile.vectors.check_fieldvm",
               "vectors": exported}
        Path(args.export).write_text(json.dumps(doc, separators=(",", ":"), ensure_ascii=False) + "\n",
                                     encoding="utf-8")
        print("wrote", args.export, len(exported), "vectors")
    return 1 if bad else 0


# ------------------------------------------------------------------ text
SYSMES = ("j", "a:[Ljava/lang/String;")   # class_20.field_1040
MESSAGE = ("j", "a", "(I)Ljava/lang/String;")                     # class_20.method_950
EXPAND = ("j", "a", "(Ljava/lang/String;)Ljava/lang/String;")     # class_20.method_1052


def cmd_text(args):
    """sysmes.dat table (j.field_1040) and tag expansion (j.method_950) vs ffd.mobile.text."""
    import zipfile
    from ffd.mobile import text as TX
    z = zipfile.ZipFile(str(args.jar or J.DEFAULT_JAR))
    msgs = TX.parse_sysmes(z.read("sysmes.dat"))
    total = bad = 0
    for ch in (args.sp.split(",") if args.sp else BOOTABLE):
        with _jvm(args) as jvm:
            jvm.boot(_sp(ch), seed=1)
            jvm.step(TABLES_READY)
            jvm.call(*SLOT_LOAD, 0)
            total += 1
            if jvm.get(list(SYSMES), depth=1) != msgs:
                bad += 1
                print(f"{ch}: sysmes table differs")
            cache = {}

            def res(tag, n):
                if (tag, n) not in cache:
                    cache[(tag, n)] = jvm.call(*EXPAND, f"<{tag}{n}>")["ret"]
                return cache[(tag, n)]
            for i, m in enumerate(msgs):
                total += 1
                try:
                    j, je = jvm.call(*MESSAGE, i)["ret"], None
                except J.OracleError as e:
                    j, je = None, str(e).splitlines()[0]
                try:
                    mm, me = TX.expand(m, res), None
                except Exception as e:               # noqa: BLE001
                    mm, me = None, repr(e)
                if (je is None) != (me is None) or j != mm:
                    bad += 1
                    print(f"{ch} message {i}: jar {j!r} model {mm!r}")
        print(f"{ch}: {len(msgs)} messages")
    print(f"text: {total} checks, {bad} mismatches")
    return 1 if bad else 0


# ------------------------------------------------------------ pictures
IMG_LOAD = ("r", "b", "([BIIII)Z")       # class_2.method_46(pack, base, entry, palette, slot)
IMG_SLOTS = ("j", "a:[Lcom/nttdocomo/ui/PalettedImage;")   # class_20.field_1033
READ_FILE = ("j", "a", "(Ljava/lang/String;)[B")          # class_20.method_1024
BG_LOAD = ("c", "a", "(II)Z")             # class_16.method_608(bg id, palette)
BG_DRAW = ("c", "c", "(Lcom/nttdocomo/ui/Graphics;)V")    # class_16.method_609
IMAGE_PACKS = ("ene.dat", "bg.dat", "feimg.dat", "img_etc.dat", "chpk.dat", "bip.dat")


def _jar_image(jvm, w, h, draw):
    """Draw into a fresh DoJa Image (white) and read it back as RGBA."""
    import tempfile
    from PIL import Image
    jvm.call("com.nttdocomo.ui.Image", "createImage", "(II)Lcom/nttdocomo/ui/Image;", w, h, store="img", depth=0)
    jvm.call("com.nttdocomo.ui.Image", "getGraphics", "()Lcom/nttdocomo/ui/Graphics;", self_obj={"h": "img"},
             store="g", depth=0)
    draw()
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "i.png"
        jvm.image("img", out)
        return Image.open(out).convert("RGBA")


def cmd_images(args):
    """Every picture of every pack, every palette: class_2.method_46 into an image slot,
    drawn by the stub Graphics, vs ffd.mobile.images.entry_image (pixel-exact)."""
    from PIL import Image, ImageChops
    from ffd.containers.sp import parse_sp
    from ffd.mobile.images import entry_image, iter_entries, bip_groups
    packs = args.packs.split(",") if args.packs else IMAGE_PACKS
    total = bad = 0
    for ch in (args.sp.split(",") if args.sp else BOOTABLE):
        files = parse_sp(_sp(ch))
        with _jvm(args) as jvm:
            jvm.boot(_sp(ch), seed=1)
            jvm.step(TABLES_READY)
            for name in packs:
                if name not in files:
                    continue
                jvm.call(*READ_FILE, name, store="pk", depth=0)
                data = files[name]
                if name == "bip.dat":
                    offs = [int.from_bytes(data[4 * k:4 * k + 4], "big") for k in range(3)]
                    groups = list(zip(offs, bip_groups(data)))
                else:
                    groups = [(0, data)]
                n = 0
                for base, pack in groups:
                    for e, pals, _kind in iter_entries(pack):
                        for v in range(pals):
                            total += 1
                            n += 1
                            mine = entry_image(pack, e, v)
                            ok = jvm.call(*IMG_LOAD, {"h": "pk"}, base, e, v, 100, depth=0)["ret"]
                            if not ok or mine is None:
                                bad += 1
                                print(f"{ch} {name}@{base} #{e} p{v}: jar {ok} model {mine is not None}")
                                continue
                            jvm.hold(list(IMG_SLOTS) + [100], "pi")
                            got = _jar_image(jvm, mine.width, mine.height, lambda: jvm.call(
                                "com.nttdocomo.ui.Graphics", "drawImage", "(Lcom/nttdocomo/ui/Image;II)V",
                                {"h": "pi"}, 0, 0, self_obj={"h": "g"}, depth=0))
                            exp = Image.new("RGBA", mine.size, (255, 255, 255, 255))
                            exp.alpha_composite(mine)
                            d = ImageChops.difference(got, exp).getbbox()
                            if d is not None:
                                bad += 1
                                if bad <= args.show:
                                    print(f"{ch} {name}@{base} #{e} p{v}: differs in {d}")
                print(f"{ch} {name}: {n} pictures")
    print(f"images: {total} checks, {bad} mismatches")
    return 1 if bad else 0


def cmd_bganm(args):
    """Battle backgrounds: class_16.method_608 + method_609 (bganm over bg.dat, 240x184)
    vs ffd.mobile.images.battle_background (pixel-exact)."""
    from PIL import ImageChops
    from ffd.containers.sp import parse_sp
    from ffd.mobile.images import battle_background, battle_background_ids, BATTLE_BG_SIZE
    total = bad = 0
    for ch in (args.sp.split(",") if args.sp else BOOTABLE):
        files = parse_sp(_sp(ch))
        with _jvm(args) as jvm:
            jvm.boot(_sp(ch), seed=1)
            jvm.step(TABLES_READY)
            for bg, pals in battle_background_ids(files):
                for v in range(pals):
                    total += 1
                    ok = jvm.call(*BG_LOAD, bg, v)["ret"]
                    got = _jar_image(jvm, *BATTLE_BG_SIZE, lambda: jvm.call(*BG_DRAW, {"h": "g"}, depth=0))
                    mine = battle_background(files, bg, v)
                    d = ImageChops.difference(got, mine).getbbox() if ok and mine is not None else "missing"
                    if d is not None:
                        bad += 1
                        print(f"{ch} bg {bg} palette {v}: {d}")
        print(f"{ch}: {total} backgrounds so far")
    print(f"bganm: {total} checks, {bad} mismatches")
    return 1 if bad else 0


# --------------------------------------------------------- battle effects
# jar identities (decompile names in comments)
EF_START = ("c", "a", "(IILp;Lp;III)Lg;")           # class_16.method_637
EF_FLAGS = ("g", "a", "(I)V")                       # class_12.method_534
EF_POOL_OBJ = ["c", "a:[Lp;"]                       # class_16.field_652 (258 class_4)
EF_POOL_EFC = ["c", "b:[Lg;"]                       # class_16.field_656 (64 class_12)
EF_IMAGES = ["j", "a:[Lcom/nttdocomo/ui/PalettedImage;"]   # class_20.field_1033
EF_FLASH = ["c", "h:[I"]                            # class_16.field_534
EF_SIDE = ["c", "f:I"]                              # class_16.field_607


def _ef_setup_ops(spec):
    """Battle reset with fresh pools, a party member (base) and a monster (target)."""
    oc = J.MobileJVM.op_call
    (bx, by), (tx, ty) = spec["base"], spec["target"]
    mw, mh = spec["monster_size"]
    return [
        {"op": "renew", "path": EF_POOL_OBJ}, {"op": "renew", "path": EF_POOL_EFC},
        {"op": "clear", "path": EF_IMAGES, "from": 5, "to": 128},
        oc("c", "a", "()V"),                                            # method_551 (battle reset)
        {"op": "set", "path": EF_SIDE, "value": 4 if spec["party_left"] else 0},
        oc("c", "a", "()Lp;", store="base"), oc("c", "a", "()Lp;", store="tgt"),   # method_624
        {"op": "fill", "path": ["@base"], "value": {"b:Z": True}},      # field_53: actor objects
        {"op": "fill", "path": ["@tgt"], "value": {"b:Z": True}},
        oc("p", "b", "(II)V", bx, by, self_obj={"h": "base"}), oc("p", "a", "(II)V", bx, by, self_obj={"h": "base"}),
        oc("p", "b", "(II)V", tx, ty, self_obj={"h": "tgt"}), oc("p", "a", "(II)V", tx, ty, self_obj={"h": "tgt"}),
        {"op": "hold", "path": ["@base", "a:La;"], "store": "bpic"},
        {"op": "hold", "path": ["@tgt", "a:La;"], "store": "tpic"},
        oc("c", "a", "(III)Z", 5, spec["chpk"], 0),                     # method_646: party sheet -> slot 5
        oc("c", "a", "(La;II)V", {"h": "bpic"}, 0, spec["anim"]),       # method_633: btlanm bank 0
        oc("a", "a", "(II)V", 0, 5, self_obj={"h": "bpic"}),            # method_828
        {"op": "fill", "path": ["@bpic"], "value": {"f:I": 16, "g:I": 24, "v:I": 2,
                                                     "w:I": 1 if spec["party_left"] else 0}},
        oc("c", "b", "(III)Z", 10, spec["monster"], 0),                 # method_655: monster -> slot 10
        {"op": "fill", "path": ["@tpic"], "value": {"a:Z": True}},
        oc("a", "a", "(IIII)V", 0, 0, mw, mh, self_obj={"h": "tpic"}),
        oc("a", "a", "(II)V", 0, 10, self_obj={"h": "tpic"}),
        {"op": "fill", "path": ["@tpic"], "value": {"v:I": 1, "w:I": 1 if spec["party_left"] else 0}},
    ]


def _ef_model(files, spec, look):
    from ffd.mobile import effects as E
    eng = E.Engine(files["btlefc.dat"], files["btlanm.dat"], party_left=spec["party_left"], weapon=look)
    imgs = E.PackImages(files, eng)
    eng.exists = imgs.exists
    base = eng.party_actor(*spec["base"], spec["chpk"], 0, spec["anim"], 0)
    tgt = eng.monster_actor(*spec["target"], spec["monster"], 0, spec["monster_size"])
    return eng, imgs, base, tgt


def _ef_specs(files, records, g: random.Random, extra: int):
    """One plain run per record, then ``extra`` runs with random caller parameters."""
    from ffd.mobile import effects as E
    from ffd.mobile.images import entry_image, entry_count
    ene = files["ene.dat"]
    models = [e for e in range(entry_count(ene)) if E._has_entry(ene, e)]
    items = T.parse_table(files["boot_data.dat"], "items")
    weapons = [i for i, it in enumerate(items) if it and it["field_275"][11] > 0]
    size = {}
    for bank, entry in records:
        rec = E.parse_record(files["btlefc.dat"], bank, entry)
        for k in range(1 + extra):
            m = models[0] if k == 0 else g.choice(models)
            if m not in size:
                size[m] = entry_image(ene, m, 0).size
            spec = dict(bank=bank, entry=entry, variant=-1, eflags=0, party_left=False, weapon=-1,
                        prio=7, base=(60, 100), target=(180, 90), chpk=0, anim=0, monster=m,
                        monster_size=size[m], margins=(0, 0))
            if k:
                spec.update(variant=g.randrange(-1, max(rec.n_variants, 1)),
                            eflags=g.choice((0, 2, 8, 10, 4, 16, 20, 30, 512, 522, 256)),
                            party_left=g.random() < 0.3,
                            weapon=g.choice(weapons) if weapons and g.random() < 0.8 else -1,
                            prio=g.randrange(1, 12),
                            base=(g.randrange(-20, 260), g.randrange(-20, 200)),
                            target=(g.randrange(-20, 260), g.randrange(-20, 200)),
                            margins=(g.randrange(0, 40), g.randrange(0, 30)))
            yield spec


def cmd_effects(args):
    """Battle effects: class_16.method_637 + the frame loop (method_631 / 626 / 632 / 598) and
    the draw (method_599 + method_627 + class_0.method_3) vs ffd.mobile.effects, frame by frame
    (MD5 of the 240x184 frame; mismatching frames saved with --save)."""
    import hashlib
    from ffd.containers.sp import parse_sp
    from ffd.mobile import effects as E
    oc = J.MobileJVM.op_call
    BG = (24, 40, 72)
    color = 0xff000000 | BG[0] << 16 | BG[1] << 8 | BG[2]
    g = random.Random(args.seed)
    runs = frames = bad = crashes = 0
    for ch in (args.sp.split(",") if args.sp else BOOTABLE):
        files = parse_sp(_sp(ch))
        look = E.weapon_lookup(files["boot_data.dat"])
        records = list(E.iter_records(files["btlefc.dat"]))
        if args.records:
            want = set()
            for part in args.records.split(";"):
                b, e = part.split(":")
                lo, hi = (e.split("-") + [None])[:2]
                want.update((int(b), k) for k in range(int(lo), int(hi or lo) + 1))
            records = [r for r in records if r in want]
        with _jvm(args) as jvm:
            jvm.boot(_sp(ch), seed=1)
            jvm.step(TABLES_READY)
            jvm.hold(EF_IMAGES, "imgs")
            jvm.hold(EF_FLASH, "f534")
            jvm.call("com.nttdocomo.ui.Image", "createImage", "(II)Lcom/nttdocomo/ui/Image;", 240, 184, store="img", depth=0)
            jvm.call("com.nttdocomo.ui.Image", "getGraphics", "()Lcom/nttdocomo/ui/Graphics;",
                     self_obj={"h": "img"}, store="g", depth=0)
            jvm.call("j", "a", "(Lcom/nttdocomo/ui/Graphics;)V", {"h": "g"}, depth=0)   # method_970: field_1032 = g
            update = [oc("c", "g", "()V"), oc("c", "e", "()V"), oc("c", "h", "()V"), oc("c", "a", "([I)V", {"h": "f534"})]
            draw = [oc("com.nttdocomo.ui.Graphics", "setColor", "(I)V", color, self_obj={"h": "g"}),
                    oc("com.nttdocomo.ui.Graphics", "fillRect", "(IIII)V", 0, 0, 240, 184, self_obj={"h": "g"}),
                    oc("t", "a", "()V"), oc("c", "a", "([III)V", {"h": "f534"}, 184, 0), oc("c", "f", "()V"),
                    oc("t", "a", "(Lcom/nttdocomo/ui/Graphics;[Lcom/nttdocomo/ui/PalettedImage;)V", {"h": "g"}, {"h": "imgs"}),
                    {"op": "pixels", "store": "img", "digest": True},
                    {"op": "get", "path": ["@ef", "d:Z"], "depth": 0}]
            n_ch = 0
            for spec in _ef_specs(files, records, g, args.random):
                runs += 1
                n_ch += 1
                tag = (f"{ch} {spec['bank']}:{spec['entry']} var {spec['variant']} flags {spec['eflags']} "
                       f"side {int(spec['party_left'])} weapon {spec['weapon']}")
                jvm.batch(_ef_setup_ops(spec) + update)
                eng, imgs, base, tgt = _ef_model(files, spec, look)
                eng.step()
                try:
                    jvm.batch([oc(*EF_START, spec["bank"], spec["entry"], {"h": "base"}, {"h": "tgt"},
                                  spec["variant"], spec["prio"], spec["weapon"], store="ef"),
                               oc(*EF_FLAGS, spec["eflags"], self_obj={"h": "ef"}),
                               {"op": "fill", "path": ["@ef"], "value": {"e:I": spec["margins"][0], "f:I": spec["margins"][1]}}])
                    jerr = None
                except J.OracleError as ex:
                    jerr = str(ex).split("\n")[0]
                try:
                    ef = eng.start(spec["bank"], spec["entry"], base, tgt, spec["variant"], spec["prio"],
                                   spec["weapon"], eflags=spec["eflags"])
                    ef.margin_x, ef.margin_y = spec["margins"]
                except E.EffectUnavailable:
                    ef = None
                if jerr or ef is None:
                    crashes += 1
                    if bool(jerr) != (ef is None):
                        bad += 1
                        print(f"{tag}: start differs: jar {jerr} / model {'ok' if ef else 'unavailable'}")
                    continue
                for f in range(args.max_frames):
                    try:
                        res = jvm.batch(update + draw)
                        jerr = None
                    except J.OracleError as ex:
                        res, jerr = None, str(ex).split("\n")[0]
                    try:
                        eng.step()
                        cv = E.render(eng, imgs, BG, as_canvas=True, strict=True)
                        merr = None
                    except (E.JarCrash, IndexError) as ex:     # Java: an exception (AIOOBE) as well
                        merr = repr(ex)
                    frames += 1
                    if jerr or merr:
                        crashes += 1
                        if bool(jerr) != bool(merr):
                            bad += 1
                            print(f"{tag} frame {f}: jar {jerr or 'ok'} / model {merr or 'ok'}")
                        break
                    if res[-2]["md5"] != hashlib.md5(cv.rgb_bytes()).hexdigest():
                        bad += 1
                        print(f"{tag}: frame {f} differs")
                        if args.save:
                            out = Path(args.save)
                            out.mkdir(parents=True, exist_ok=True)
                            stem = f"{ch}_{spec['bank']}_{spec['entry']}_{runs}_{f}"
                            jvm.image("img", out / f"{stem}_jar.png")
                            cv.image().save(out / f"{stem}_model.png")
                        break
                    if not res[-1] or not ef.alive:
                        if bool(res[-1]) != bool(ef.alive):
                            bad += 1
                            print(f"{tag}: frame {f}: alive jar {res[-1]} / model {ef.alive}")
                        break
            print(f"{ch}: {n_ch} runs ({len(records)} records)")
    print(f"effects: {runs} runs, {frames} frames, {crashes} jar crashes reproduced, {bad} mismatches")
    return 1 if bad else 0


# ------------------------------------------------- Mobile <-> Android


def cmd_xplat(args):
    """Mobile model vs Android model on identical random inputs (no JVM; ffd.mobile.xplat)."""
    from ffd.containers.sp import parse_sp
    from ffd.mobile import xplat as X
    boot = parse_sp(str(_sp(args.sp)))["boot_data.dat"]
    tables = T.parse_all(boot)
    kinds = X.KINDS if args.kind == "all" else tuple(args.kind.split(","))
    for kind in kinds:
        r = X.differential(tables, kind, args.n, args.seed, args.show)
        print(f"{kind}: {r['cases']} cases, {r['differ']} differ"
              + (f"  fields: {dict(list(r['fields'].items())[:8])}" if r["differ"] else ""))
        for t, d in r["examples"]:
            print(f"   #{t}: {d}")
    return 0


# --------------------------------------------------------------- vectors
def cmd_export(args):
    FIXTURES.mkdir(parents=True, exist_ok=True)
    with _jvm(args) as jvm:
        jvm.load(_sp(args.sp))
        vecs = run_rand(jvm, rand_cases(args.n, args.seed))
    doc = {"schema": "fforacle.mobile.rand/1",
           "source": "FFL Mobile jar under the JVM oracle (tools/mobile_oracle.py rand)",
           "routine": "GameClass.Rand(n) = j.g(I)I (class_20.method_1055)",
           "seed": args.seed, "cases": vecs}
    out = FIXTURES / "mobile_rand_vectors.json"
    out.write_text(json.dumps(doc, indent=0, ensure_ascii=False) + "\n", encoding="utf-8")
    print("wrote", out, len(vecs), "cases")
    return 0


# --------------------------------------------------------------- symbols
def cmd_symbols(args):
    from ffd.mobile.symbols import build_jar_index
    idx = build_jar_index(args.decompile, args.jar or J.DEFAULT_JAR)
    Path(args.out).write_text(json.dumps(idx, indent=0), encoding="utf-8")
    print(f"{len(idx['fields'])} fields, {len(idx['methods'])} methods mapped; "
          f"{len(idx['unmatched'])} decompile members have no counterpart in this jar: {idx['unmatched']}")
    return 0


# ------------------------------------------------- field charas (§19 / §20)
FC_DIRECTION = ("i", "a", "(I)I")          # class_10.method_210
FC_POSE = ("i", "b", "(I)I")               # class_10.method_211
FC_OFFSET = ("i", "e", "([I)I")            # class_10.method_245
FC_TABLE = ["i", "b:[B"]                   # class_10.field_438 (= class_20.field_1047, boot §20)
FC_ANIMS = ["j", "b:[B"]                   # class_20.field_1043 (boot §19)
PIC_LOAD = ("a", "a", "([BI)Z")            # class_18.method_832
PIC_BIND = ("a", "a", "(II)V")             # class_18.method_828
PIC_PLAY = ("a", "g", "(I)V")              # class_18.method_833
PIC_SPEED = ("a", "c", "(I)V")             # class_18.method_824
PIC_ALPHA = ("a", "d", "(I)V")             # class_18.method_825
PIC_TICK = ("a", "d", "()V")               # class_18.method_840
PIC_DRAW = ("a", "a", "(Lcom/nttdocomo/ui/Graphics;)V")   # class_18.method_841
PIC_XY = ("i:I", "j:I")                    # class_18.field_850 / field_851
FC_SLOT = 100
WHITE = 0xffffffff
FC_START = ("i", "d", "([II)V")            # class_10.method_244 (start a movement command)
FC_STEP = ("i", "b", "([I)Z")              # class_10.method_230 (one frame of it)
FC_CHARAS = ["i", "a:[[I"]                 # class_10.field_327
#: movement commands of class_10.field_322 (low nibble = the action)
FC_COMMANDS = (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25,
               26, 27, 28, 29, 32, 37, 42, 48, 49, 50, 51, 64, 65, 66, 67, 68, 69, 128, 136, 144, 145)


def _fc_chara(g, n_sets):
    ch = [g.choice((0, 0, g.randrange(-50, 300))) for _ in range(46)]
    ch[30] = g.choice(list(range(10)) * 6 + [-1, 10, 11])
    ch[39] = g.choice((0, 0, 1, 1, g.randrange(n_sets + 2), -1))
    ch[24] = g.choice((0, 1, 2, 3, 0, 1, 2, 3, g.randrange(-2, 9)))
    ch[32] = g.choice((0, 1, 2, 3, g.randrange(-5, 40)))
    ch[44] = g.choice((0, 1, 2, 5, 9, 13, g.randrange(60)))
    ch[45] = g.randrange(60)
    return ch


def _fc_ids_cases(g, n, boot_table):
    cases = []
    for _ in range(n):
        if g.random() < 0.6:
            table = list(boot_table)
        else:
            k = g.choice((1, 2, 3, 5))
            table = [g.randrange(256) for _ in range(2 + 9 * k)]
        cases.append({"anim": g.choice((0, 1, 2, 3, 4, 5, 8, 9, 52, -1, -7, -2 ** 31, 2 ** 31 - 1, -2 ** 31 + 1,
                                        g.randrange(-100, 300), g.randrange(-100, 300))),
                      "table": table, "chara": _fc_chara(g, (len(table) - 2) // 9)})
    return cases


def _fc_ids_model(c):
    from ffd.mobile import field_chara as FC
    out = {"direction": FC.direction(c["anim"]), "pose": FC.pose(c["anim"])}
    try:
        out["offset"] = FC.direction_offset(c["chara"], bytes(c["table"]))
    except IndexError:
        out["offset"] = "AIOOBE"
    return out


def _fc_ids_jar(jvm, c):
    out = {"direction": jvm.call(*FC_DIRECTION, c["anim"], depth=0)["ret"],
           "pose": jvm.call(*FC_POSE, c["anim"], depth=0)["ret"]}
    jvm.set(FC_TABLE, [v - 256 if v > 127 else v for v in c["table"]])
    try:
        out["offset"] = jvm.call(*FC_OFFSET, c["chara"], depth=0)["ret"]
    except J.OracleError as e:
        if "ArrayIndexOutOfBounds" not in str(e):
            raise
        out["offset"] = "AIOOBE"
    return out


def _fc_sheet(g):
    """A synthetic paletted sheet {w, h, palette [[r, g, b]...], z: base64(zlib(index bytes))}
    built from c×c cells (c 1 only on small sheets); index 0 is transparent."""
    import base64
    import zlib
    w, h = g.choice(((80, 144), (64, 72), (48, 72), (112, 48), (g.randrange(8, 129), g.randrange(8, 161))))
    nc = g.choice((2, 4, 8, 16, 33))
    pal = [[g.randrange(256) for _ in range(3)] for _ in range(nc)]
    c = g.choice((2, 4, 4) + ((1,) if w * h <= 2048 else ()))
    cells = {}
    idx = bytearray(w * h)
    for y in range(h):
        for x in range(w):
            k = (x // c, y // c)
            if k not in cells:
                cells[k] = g.choice((0, 0, g.randrange(1, nc))) if g.random() < 0.3 else g.randrange(nc)
            idx[y * w + x] = cells[k]
    return {"w": w, "h": h, "palette": pal, "z": base64.b64encode(zlib.compress(bytes(idx), 9)).decode()}


def _fc_sheet_index(sh):
    import base64
    import zlib
    return zlib.decompress(base64.b64decode(sh["z"]))


def _fc_sheet_rgba(sh):
    from ffd.mobile import vectors as MV
    return MV.sheet_image(sh)


def _fc_sheet_gif(sh):
    import io
    from PIL import Image
    im = Image.frombytes("P", (sh["w"], sh["h"]), _fc_sheet_index(sh))
    flat = [v for c in sh["palette"] for v in c]
    im.putpalette(flat + [0] * (768 - len(flat)))
    bio = io.BytesIO()
    im.save(bio, "GIF")
    return bio.getvalue()


def _fc_record(g, sheet):
    """A synthetic field-chara-like class_18 blob over *sheet* (sprites inside or past it)."""
    from ffd.mobile import field_chara as FC
    W, H = sheet["w"], sheet["h"]
    sprites = []
    for _ in range(g.randint(1, 12)):
        w, h = g.choice(((16, 24), (16, 16), (24, 24), (32, 32), (g.randint(1, 48), g.randint(1, 48))))
        sprites.append((g.randrange(max(1, W - w + 8)) & 255, g.randrange(max(1, H - h + 8)) & 255, w, h))
    anims = []
    for _ in range(g.randint(1, 9)):
        nf = g.choice((1, 1, 2, 4, 4, 6))
        frames = []
        for _f in range(nf):
            parts = []
            for _p in range(g.choice((0, 1, 1, 1, 1, 2, 2, 3))):
                if g.random() < 0.08:
                    parts.append(("f", g.randint(-20, 20), g.randint(-30, 10), g.randint(0, 30), g.randint(0, 30),
                                  g.randrange(256), g.randrange(256), g.randrange(256)))
                else:
                    parts.append(("s", g.randrange(len(sprites)),
                                  g.choice((-8, -8, -12, -16, 0, 8, -24, g.randint(-40, 40), g.randint(-200, 200))),
                                  g.choice((-24, -24, -16, -32, 0, 8, -48, g.randint(-60, 30), g.randint(-300, 300))),
                                  g.choice((0, 0, 0, 1, 1, 2, 3, 4, 5, 6, 7)), g.choice((255, 255, 255, 128, 64, 0, 200))))
            frames.append((g.choice((1, 2, 2, 4, 8, g.randint(1, 30))), parts))
        lo = g.randrange(nf)
        hi = g.randrange(lo, nf) if g.random() < 0.6 else lo
        anims.append({"loop": (lo, hi), "frames": frames})
    return FC.build_record(sprites, anims, image_ids=(g.choice((-1, 13, 2)),))


def _fc_draw_cases(g, n):
    """Half the cases bind the picture directly (load / bind / play / speed), half go through
    ``method_262`` with a synthetic chara (record word 43 of a several-record §19, sheet slot
    27 + word 1, animation word 7, speed = field_constant[73 + word 11])."""
    from ffd.mobile import field_chara as FC
    cases = []
    for _ in range(n):
        sheet = _fc_sheet(g)
        via = g.random() < 0.5
        blobs = [_fc_record(g, sheet) for _ in range(g.choice((1, 2, 3, 4)) if via else 1)]
        if via and len(blobs) > 1 and g.random() < 0.3:
            blobs[g.randrange(len(blobs) - 1)] = b""             # an empty entry (= the next blob)
        sec = FC.build_section(blobs)
        k = g.randrange(len(blobs)) if via else 0
        na = FC.parse_record(sec, k).anims
        c = {"sheet": sheet, "section": sec.hex(),
             "anim": g.choice([g.randrange(len(na))] * 6 + [len(na), -1]),
             "speed": g.choice((16, 16, 8, 24, 32, 4, g.randint(1, 64))),
             "alpha": g.choice((255, 255, 255, 128, 1, 0, g.randrange(256))),
             "x": g.choice([120, 0, 240, -10, g.randint(-50, 290)] + [g.randint(30, 210)] * 6),
             "y": g.choice([200, 24, 320, -5, g.randint(-50, 370)] + [g.randint(60, 290)] * 6),
             "ticks": g.choice((1, 8, 16, 40))}
        if via:
            cls = g.randrange(6)
            c["chara"] = {"1": g.randrange(32), "7": c.pop("anim"), "11": cls, "20": g.randrange(32), "43": k}
            c["const"] = {str(FC.SPEED_BASE + cls): c.pop("speed")}
        cases.append(c)
    return cases


def _fc_chara_words(c):
    ch = [0] * 50
    for w, v in c["chara"].items():
        ch[int(w)] = v
    return ch


FC_LOAD_CHARA = ("i", "d", "([I)V")        # class_10.method_262 (a chara's picture)
FC_PICTURES = ["i", "b:[La;"]               # class_10.field_328 (class_18 per chara word 20)
FC_CONST = ["i", "a:[B"]                    # class_10.field_437 (field_constant, boot §18)


def _fc_const(c):
    """field_constant bytes of a vector (only the bytes it names; the rest 0)."""
    d = {int(k): v for k, v in c["const"].items()}
    out = bytearray(max(d) + 1)
    for k, v in d.items():
        out[k] = v
    return bytes(out)


def _fc_draw_model(c, images=None, const=None):
    import hashlib
    from ffd.mobile import field_chara as FC
    sec = bytes.fromhex(c["section"])
    if "chara" in c:
        ch = _fc_chara_words(c)
        slot = FC.SHEET_SLOT_BASE + ch[FC.W_SHEET]
        p = FC.chara_picture(sec, ch, const if const is not None else _fc_const(c))
    else:
        slot = FC_SLOT
        p = FC.picture(sec, c.get("record", 0), FC_SLOT, c["anim"], c["speed"])
    img = _fc_sheet_rgba(c["sheet"]) if images is None else None
    look = images or (lambda s: img if s == slot else None)
    out = []
    for _t in range(c["ticks"]):
        cv = FC.draw(p, look, c["x"], c["y"], c["alpha"])
        out.append(hashlib.md5(cv.rgb_bytes()).hexdigest())
        p.tick()
    return out


def _fc_draw_jar(jvm, c, sec_handle=None):
    """The jar's frames: either ``load / bind / play / speed`` on a new class_18, or (a vector
    with ``chara``) ``method_262`` on a new class_18 placed at ``field_328[word 20]`` — with the
    synthetic §19 / sheet / speed byte installed first unless *sec_handle* says §19 is the jar's
    own (retail: the sheet is already in its slot, field_constant untouched)."""
    oc = J.MobileJVM.op_call
    sb = lambda v: v - 256 if v > 127 else v          # noqa: E731
    via = "chara" in c
    ch = _fc_chara_words(c) if via else None
    slot = 27 + ch[1] if via else FC_SLOT
    if sec_handle is None:
        gif = _fc_sheet_gif(c["sheet"])
        jvm.call("com.nttdocomo.ui.PalettedImage", "createPalettedImage", "([B)Lcom/nttdocomo/ui/PalettedImage;",
                 [sb(b) for b in gif], store="sheet", depth=0)
        jvm.call("com.nttdocomo.ui.PalettedImage", "setTransparentIndex", "(I)V", 0, self_obj={"h": "sheet"}, depth=0)
        jvm.call("com.nttdocomo.ui.Image", "setTransparentEnabled", "(Z)V", True, self_obj={"h": "sheet"}, depth=0)
        jvm.set(list(IMG_SLOTS) + [slot], {"h": "sheet"})
        sec = bytes.fromhex(c["section"])
        if via:
            jvm.set(FC_ANIMS, [sb(b) for b in sec])
            for k, v in c["const"].items():
                jvm.set(FC_CONST + [int(k)], sb(v))
    jvm.new("a", store="pic", depth=0)
    if via:
        jvm.set(FC_PICTURES + [ch[20]], {"h": "pic"})
        jvm.call(*FC_LOAD_CHARA, ch, depth=0)
    else:
        if sec_handle is None:
            from ffd.mobile import field_chara as FC
            jvm.call(*PIC_LOAD, [sb(b) for b in sec], FC.record_offset(sec, c.get("record", 0)),
                     self_obj={"h": "pic"}, depth=0)
        else:
            jvm.call(*PIC_LOAD, {"h": sec_handle}, c["offset"], self_obj={"h": "pic"}, depth=0)
        jvm.batch([oc(*PIC_BIND, 0, FC_SLOT, self_obj={"h": "pic"}),
                   oc(*PIC_PLAY, c["anim"], self_obj={"h": "pic"}),
                   oc(*PIC_SPEED, c["speed"], self_obj={"h": "pic"})])
    jvm.batch([oc(*PIC_ALPHA, c["alpha"], self_obj={"h": "pic"}),
               {"op": "fill", "path": ["@pic"], "value": {PIC_XY[0]: c["x"], PIC_XY[1]: c["y"]}}])
    step = [oc("com.nttdocomo.ui.Graphics", "setColor", "(I)V", WHITE, self_obj={"h": "g"}),
            oc("com.nttdocomo.ui.Graphics", "fillRect", "(IIII)V", 0, 0, 240, 320, self_obj={"h": "g"}),
            oc(*PIC_DRAW, {"h": "g"}, self_obj={"h": "pic"}),
            {"op": "pixels", "store": "img", "digest": True},
            oc(*PIC_TICK, self_obj={"h": "pic"})]
    out = []
    for _t in range(c["ticks"]):
        res = jvm.batch(step)
        out.append(res[3]["md5"])
    return out


def _fc_canvas(jvm):
    jvm.call("com.nttdocomo.ui.Image", "createImage", "(II)Lcom/nttdocomo/ui/Image;", 240, 320, store="img", depth=0)
    jvm.call("com.nttdocomo.ui.Image", "getGraphics", "()Lcom/nttdocomo/ui/Graphics;", self_obj={"h": "img"},
             store="g", depth=0)


def _fc_retail(jvm, ch, files, g, show):
    """Every §19 record × animation over the sheets the chapter pairs it with (party members,
    map NPCs; entry 13 palette 0 when nobody uses it), through ``method_262`` on a chara naming
    the record, a random sheet slot and speed class; diff only."""
    from ffd.mobile import field_chara as FC
    from ffd.mobile.images import entry_image
    from ffd.mobile.maps import all_maps
    sec = FC.anim_section(files["boot_data.dat"])
    const = T.section(files["boot_data.dat"], 18)
    users = FC.chara_set_users(files["chara_set.dat"]) if "chara_set.dat" in files else []
    try:
        users += FC.npc_users(all_maps(files))
    except Exception as e:                       # noqa: BLE001
        print(f"{ch}: map census skipped ({e})")
    chpk = files["chpk.dat"]
    pairs = {}
    for u in users:
        pairs.setdefault(u["record"], set()).add((u["sheet"], u["palette"]))
    jvm.hold(FC_ANIMS, "sec")
    jvm.call(*READ_FILE, "chpk.dat", store="pk", depth=0)
    cache = {}
    n = bad = 0
    for k, _off in FC.records(sec):
        an = FC.parse_record(sec, k)
        sheets = sorted(pairs.get(k, set())) or [(13, 0)]
        for e, v in sheets[:3]:
            if (e, v) not in cache:
                cache[(e, v)] = entry_image(chpk, e, v)
            img = cache[(e, v)]
            if img is None:
                continue
            s = g.randrange(32)
            ok = jvm.call(*IMG_LOAD, {"h": "pk"}, 0, e, v, 27 + s, depth=0)["ret"]
            if not ok:
                continue
            for a in range(len(an.anims)):
                fr = an.anims[a].frames
                span = sum(f.duration for f in fr) + (fr[-1].duration if fr else 0) + 2
                c = {"chara": {"1": s, "7": a, "11": g.randrange(5), "20": g.randrange(32), "43": k},
                     "alpha": g.choice((255, 255, 128)), "x": 120, "y": 200, "ticks": min(48, span),
                     "section": None}
                exp = _fc_draw_model(dict(c, section=sec.hex()), const=const,
                                     images=lambda slot: img if slot == 27 + s else None)
                got = _fc_draw_jar(jvm, c, sec_handle="sec")
                n += 1
                if got != exp:
                    bad += 1
                    if bad <= show:
                        t = next(i for i in range(len(got)) if got[i] != exp[i])
                        print(f"{ch} record {k} sheet {e}/{v} anim {a}: tick {t} differs")
    return n, bad


def _fc_choose(jvm, ch, files, g, n_maps, show):
    """Every live chara of a sample of maps, every movement command: the original method_244
    (then up to 6 frames of method_230) on a copy of the chara; while an action other than 0 runs
    (and flag 512 is clear) the animation must be the model's base + direction offset, else it
    must not change."""
    from ffd.mobile import field_chara as FC
    table = FC.motion_table(files["boot_data.dat"])
    ids = sorted(T.parse_pack_directory(files["boot_data.dat"]))
    n = bad = crash = 0
    jvm.call(*SLOT_LOAD, 0)
    for mid in g.sample(ids, min(n_maps, len(ids))):
        try:
            if not jvm.call(*MAP_LOAD, [mid, -1, 0, 0, 0, 0])["ret"]:
                continue
        except J.OracleError:
            continue
        for c, row in enumerate(jvm.get(FC_CHARAS, depth=2)):
            if not isinstance(row, list) or row[0] == -1:
                continue
            for cmd in FC_COMMANDS:
                try:
                    cur = jvm.call(*FC_START, list(row), cmd, args_out=True, depth=2)["args"][0]
                except J.OracleError:
                    crash += 1
                    continue
                prev = row
                for step in range(7):
                    n += 1
                    if cur[30] != 0 and not cur[18] & 512:
                        exp = (FC.action_anim(cur, table) if step == 0 else
                               FC._s32(cur[40] + FC.direction_offset(cur, table)))
                    else:
                        exp = prev[7]
                    if cur[7] != exp:
                        bad += 1
                        if bad <= show:
                            print(f"{ch} map {mid} chara {c} command {cmd} frame {step}: action {cur[30]} "
                                  f"anim {cur[7]}, model {exp}")
                        break
                    if step == 6 or cur[30] == 0:
                        break
                    prev = cur
                    try:
                        cur = jvm.call(*FC_STEP, list(cur), args_out=True, depth=2)["args"][0]
                    except J.OracleError:
                        crash += 1
                        break
                    if cur[30] != prev[30]:
                        break
    return n, bad, crash


#: chara words an ``action`` vector keeps (word 18 only as its flag 512)
FC_ACTION_WORDS = (7, 18, 24, 30, 32, 39, 40, 44, 45)


def _fc_action_case(g, row, boot_table):
    """A live chara row with synthetic motion words, a synthetic (or the boot) motion table
    and a movement command."""
    if g.random() < 0.5:
        table = list(boot_table)
    else:
        table = [g.randrange(2)] * 2 + [g.choice((0, 1, 2, 3, g.randrange(60), g.randrange(256)))
                                        for _ in range(9 * g.choice((1, 2, 3, 4)))]
    n_sets = (len(table) - 2) // 9
    syn = {7: g.randrange(-1, 60), 40: g.randrange(60), 39: g.randrange(n_sets),
           44: g.choice((0, 1, 2, 5, 9, 13, g.randrange(60))), 45: g.randrange(60),
           24: g.randrange(4), 32: g.choice((0, 1, 2, 3, g.randrange(40)))}
    ch = list(row)
    for w, v in syn.items():
        ch[w] = v
    ch[18] = (ch[18] | 512) if g.random() < 0.15 else (ch[18] & ~512)
    return {"table": table, "before": {str(w): ch[w] for w in (7, 40)}, "command": g.choice(FC_COMMANDS + (69, 145, 64, 11) * 4)}, ch


def _fc_action_check(c, table):
    """The relation the jar's chara must satisfy after ``method_244`` (``after`` = its words)."""
    from ffd.mobile import field_chara as FC
    a = {int(k): v for k, v in c["after"].items()}
    ch = [0] * 50
    for w, v in a.items():
        ch[w] = v
    if ch[30] != 0 and not ch[18] & 512:
        return a[7] == FC.action_anim(ch, bytes(c["table"])) and a[40] == FC.action_base(ch, bytes(c["table"]))
    return a[7] == c["before"]["7"] and a[40] == c["before"]["40"]


def _fc_action(jvm, ch, files, g, n_maps, per_row, show, export, export_n):
    """Synthetic motion words / tables on live charas of sample maps: after ``method_244`` the
    jar's animation and pose base must be the model's (diff + exportable relation vectors)."""
    from ffd.mobile import field_chara as FC
    boot_table = FC.motion_table(files["boot_data.dat"])
    ids = sorted(T.parse_pack_directory(files["boot_data.dat"]))
    n = bad = crash = 0
    jvm.call(*SLOT_LOAD, 0)
    for mid in g.sample(ids, min(n_maps, len(ids))):
        try:
            if not jvm.call(*MAP_LOAD, [mid, -1, 0, 0, 0, 0])["ret"]:
                continue
        except J.OracleError:
            continue
        for row in jvm.get(FC_CHARAS, depth=2):
            if not isinstance(row, list) or row[0] == -1:
                continue
            for _k in range(per_row):
                c, chv = _fc_action_case(g, row, boot_table)
                jvm.set(FC_TABLE, [v - 256 if v > 127 else v for v in c["table"]])
                try:
                    out = jvm.call(*FC_START, chv, c["command"], args_out=True, depth=2)["args"][0]
                except J.OracleError:
                    crash += 1
                    continue
                c["case"] = "action"
                c["after"] = {str(w): out[w] & 512 if w == 18 else out[w] for w in FC_ACTION_WORDS}
                n += 1
                if not _fc_action_check(c, c["table"]):
                    bad += 1
                    if bad <= show:
                        print(f"{ch} action map {mid} command {c['command']}: {c}")
                elif export is not None and len(export) < export_n and c["table"] != list(boot_table):
                    export.append(c)                 # synthetic tables only: no retail bytes in vectors
    jvm.set(FC_TABLE, [v - 256 if v > 127 else v for v in boot_table])
    return n, bad, crash


def cmd_fieldchr(args):
    """Field charas: method_210 / 211 / 245 on random charas and motion tables; class_18 over
    synthetic records and sheets (exportable); every retail §19 record × animation (diff only)."""
    import json as _json
    from ffd.containers.sp import parse_sp
    from ffd.mobile import field_chara as FC
    parts = args.part.split(",")
    g = random.Random(args.seed)
    total = bad = 0
    export = {"ids": [], "draw": [], "action": []}
    for ch in (args.sp.split(",") if args.sp else BOOTABLE):
        files = parse_sp(_sp(ch))
        with _jvm(args) as jvm:
            jvm.boot(_sp(ch), seed=1)
            jvm.step(TABLES_READY)
            if "ids" in parts:
                table = FC.motion_table(files["boot_data.dat"])
                n = b = 0
                for c in _fc_ids_cases(g, args.n, table):
                    got, exp = _fc_ids_jar(jvm, c), _fc_ids_model(c)
                    n += 1
                    if got != exp:
                        b += 1
                        if b <= args.show:
                            print(f"{ch} ids {c['anim']} {c['chara'][30]}/{c['chara'][39]}/{c['chara'][24]}: jar {got} model {exp}")
                    elif args.export and len(export["ids"]) < args.export_n and c["table"] != list(table):
                        export["ids"].append(dict(c, case="ids", expect=got))   # synthetic tables only
                jvm.set(FC_TABLE, [v - 256 if v > 127 else v for v in table])
                print(f"{ch} ids: {n} cases, {b} mismatches")
                total += n
                bad += b
            if "draw" in parts or "retail" in parts:
                _fc_canvas(jvm)
            if "draw" in parts:
                jvm.hold(FC_ANIMS, "sec0")
                const0 = jvm.get(FC_CONST, depth=1)
                n = b = 0
                for c in _fc_draw_cases(g, max(1, args.n // 4)):
                    got, exp = _fc_draw_jar(jvm, c), _fc_draw_model(c)
                    n += 1
                    if got != exp:
                        b += 1
                        if b <= args.show:
                            t = next(i for i in range(len(got)) if got[i] != exp[i])
                            print(f"{ch} draw anim {c['anim']} speed {c['speed']} alpha {c['alpha']}: tick {t} differs")
                    elif args.export and len(export["draw"]) < args.export_n:
                        export["draw"].append(dict(c, case="draw", expect=got))
                jvm.set(FC_ANIMS, {"h": "sec0"})
                jvm.set(FC_CONST, const0)
                print(f"{ch} draw: {n} synthetic records, {b} mismatches")
                total += n
                bad += b
            if "action" in parts:
                n, b, cr = _fc_action(jvm, ch, files, g, args.maps, 6, args.show,
                                      export["action"] if args.export else None, args.export_n)
                print(f"{ch} action: {n} synthetic motion words / tables, {b} mismatches ({cr} jar exceptions, skipped)")
                total += n
                bad += b
            if "choose" in parts:
                n, b, cr = _fc_choose(jvm, ch, files, g, args.maps, args.show)
                print(f"{ch} choose: {n} action / frame checks, {b} mismatches ({cr} jar exceptions, skipped)")
                total += n
                bad += b
            if "retail" in parts:
                n, b = _fc_retail(jvm, ch, files, g, args.show)
                print(f"{ch} retail: {n} record x animation runs, {b} mismatches")
                total += n
                bad += b
    if args.export:
        out = {"schema": "fforacle.mobile.field_chara/1",
               "source": "FFL Mobile jar under the JVM oracle (tools/mobile_oracle.py fieldchr --export)",
               "note": "synthetic charas, motion tables, class_18 records and paletted sheets (index bytes "
                       "base64(zlib)); case ids = i.a(I)I / i.b(I)I / i.e([I)I (AIOOBE recorded), case draw = "
                       "a.a([BI)Z, a(II)V, g, c, d(I)V, then per tick a.a(Graphics) on a white 240x320 frame "
                       "(MD5 of the RGB bytes) and a.d()V; case action = chara words after i.d([II)V on a "
                       "chara with synthetic motion words (a relation: animation = base + offset); "
                       "replay: ffd.mobile.vectors.replay",
               "seed": args.seed, "vectors": export["ids"] + export["draw"] + export["action"]}
        Path(args.export).write_text(_json.dumps(out, separators=(",", ":")))
        print(f"wrote {args.export}: {len(export['ids'])} ids + {len(export['draw'])} draw + "
              f"{len(export['action'])} action vectors")
    print(f"fieldchr: {total} checks, {bad} mismatches")
    return 1 if bad else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--jar", default=None, help="path to Final_Fantasy_Legends.jar (default: ../Mobile/)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("boot"); b.add_argument("--sp", default="Chapter3"); b.add_argument("--frames", type=int, default=160)
    b.add_argument("--keys", default=""); b.add_argument("--shot"); b.add_argument("--seed", type=int, default=1)
    r = sub.add_parser("rand"); r.add_argument("--n", type=int, default=500); r.add_argument("--seed", type=int, default=20261001)
    r.add_argument("--sp", default="Chapter3")
    t = sub.add_parser("tables"); t.add_argument("--sp", default=None)
    s = sub.add_parser("saves"); s.add_argument("--sp", default=None); s.add_argument("--n", type=int, default=10)
    s.add_argument("--seed", type=int, default=20261002)
    e = sub.add_parser("export-vectors"); e.add_argument("--n", type=int, default=150)
    e.add_argument("--seed", type=int, default=20261001); e.add_argument("--sp", default="Chapter3")
    y = sub.add_parser("symbols"); y.add_argument("--decompile", required=True); y.add_argument("--out", required=True)
    bb = sub.add_parser("battle"); bb.add_argument("--sp", default=None); bb.add_argument("--n", type=int, default=200)
    bb.add_argument("--seed", type=int, default=20261004); bb.add_argument("--kind", default="all")
    bb.add_argument("--show", type=int, default=6)
    bb.add_argument("--export", default=None, help="write replayable synthetic vectors (phys/normal/spell)")
    bb.add_argument("--export-n", type=int, default=30)
    p = sub.add_parser("progression"); p.add_argument("--sp", default=None); p.add_argument("--n", type=int, default=60)
    p.add_argument("--seed", type=int, default=20261003)
    mp = sub.add_parser("maps"); mp.add_argument("--sp", default=None); mp.add_argument("--load", type=int, default=0)
    mp.add_argument("--seed", type=int, default=20261006); mp.add_argument("--show", type=int, default=5)
    fv = sub.add_parser("fieldvm"); fv.add_argument("--sp", default=None); fv.add_argument("--n", type=int, default=300)
    fv.add_argument("--seed", type=int, default=20261007); fv.add_argument("--show", type=int, default=6)
    fv.add_argument("--export", default=None); fv.add_argument("--export-n", type=int, default=120)
    tx = sub.add_parser("text"); tx.add_argument("--sp", default=None)
    apx = sub.add_parser("ap"); apx.add_argument("--sp", default=None); apx.add_argument("--n", type=int, default=150)
    apx.add_argument("--seed", type=int, default=20261008); apx.add_argument("--show", type=int, default=6)
    x = sub.add_parser("xplat"); x.add_argument("--sp", default="Chapter3"); x.add_argument("--n", type=int, default=300)
    x.add_argument("--seed", type=int, default=20261005); x.add_argument("--kind", default="all")
    x.add_argument("--show", type=int, default=3)
    im = sub.add_parser("images"); im.add_argument("--sp", default=None); im.add_argument("--packs", default=None)
    im.add_argument("--show", type=int, default=6)
    bga = sub.add_parser("bganm"); bga.add_argument("--sp", default=None)
    efx = sub.add_parser("effects"); efx.add_argument("--sp", default=None)
    efx.add_argument("--records", default=None, help='e.g. "4:0-40;2:5"')
    efx.add_argument("--random", type=int, default=1, help="extra runs per record with random caller parameters")
    efx.add_argument("--seed", type=int, default=20261009); efx.add_argument("--max-frames", type=int, default=400)
    efx.add_argument("--save", default=None, help="folder for mismatching frames (jar / model PNG)")
    fc = sub.add_parser("fieldchr"); fc.add_argument("--sp", default=None)
    fc.add_argument("--part", default="ids,draw,action", help="ids, draw, action, choose, retail (comma-separated)")
    fc.add_argument("--n", type=int, default=200); fc.add_argument("--seed", type=int, default=20261021)
    fc.add_argument("--show", type=int, default=5); fc.add_argument("--export", default=None)
    fc.add_argument("--export-n", type=int, default=150)
    fc.add_argument("--maps", type=int, default=8, help="maps per chapter for --part action / choose")
    a = ap.parse_args(argv)
    return {"boot": cmd_boot, "rand": cmd_rand, "tables": cmd_tables, "saves": cmd_saves,
            "export-vectors": cmd_export, "symbols": cmd_symbols,
            "progression": cmd_progression, "battle": cmd_battle, "xplat": cmd_xplat,
            "maps": cmd_maps, "fieldvm": cmd_fieldvm, "text": cmd_text,
            "ap": cmd_ap, "images": cmd_images, "bganm": cmd_bganm,
            "effects": cmd_effects, "fieldchr": cmd_fieldchr}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())

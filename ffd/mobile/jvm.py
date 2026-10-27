"""Python client for the FFOracle **JVM oracle** (``tools/jvm_oracle``).

The JVM oracle is the Mobile twin of the ARM oracle (``tools/arm_harness.py``):
it runs the user's own *Final Fantasy Legends* i-appli jar
(``Mobile/Final_Fantasy_Legends.jar``, DoJa, class-file version 46) on
clean-room stub ``com.nttdocomo.*`` classes inside a normal JDK, with

* the user's ``.sp`` scratchpad served as ``scratchpad:///`` (in memory —
  the file on disk is never written),
* virtual time (``System.currentTimeMillis`` / ``Thread.sleep`` re-pointed at
  ``fforacle.jvm.Clock``; one game frame = 66 ms at the game's 15 fps pacing),
* the game's single ``java.util.Random`` replaced by a seeded / scriptable
  counting subclass,
* scripted key input, parked at every frame boundary
  (``Canvas.getKeypadState()``), so state can be read and written between
  frames,
* a software screen (screenshots) and a trace of sound plays, scratchpad
  writes and network attempts (all network access fails: offline).

Nothing from the jar or the scratchpad is stored or redistributed; exported
vectors hold synthetic inputs and observed outputs only.

Paths address game state: ``["j", "m:I"]`` is the static ``int`` field ``m``
of class ``j``; ``["j", "a:[Lm;", 3, "c:I"]`` walks into an array element's
instance field. Obfuscated names repeat with different types, so a field
spec is ``name:descriptor`` unless the bare name is unique.
``ffd.mobile.symbols`` names the fields and methods FFOracle has decoded.

Requirements: a JDK 11+ (``java`` on ``PATH`` or ``FFD_JAVA``; the oracle
compiles its sources on first use with ``javac`` or, on a JRE that ships the
``jdk.compiler`` module, ``java -m jdk.compiler/com.sun.tools.javac.Main``).
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

#: ``Python/`` (repository root of FFOracle)
REPO = Path(__file__).resolve().parents[2]
ORACLE_DIR = REPO / "tools" / "jvm_oracle"
SRC_DIR = ORACLE_DIR / "src"
BUILD_DIR = ORACLE_DIR / "build"
#: the project root that holds ``Mobile/`` next to ``Python/``
PROJECT = REPO.parent
DEFAULT_JAR = PROJECT / "Mobile" / "Final_Fantasy_Legends.jar"
DEFAULT_SP_DIR = PROJECT / "Mobile" / "Scratchpads"
#: the jam's ``AppParam`` (``008 0``): args[0] is the app-data version the
#: game compares with scratchpad header byte 6.
DEFAULT_ARGS = ("008", "0")

# DoJa key codes (com.nttdocomo.ui.Display.KEY_*); held masks are 1 << code.
KEY_0, KEY_1, KEY_2, KEY_3, KEY_4, KEY_5, KEY_6, KEY_7, KEY_8, KEY_9 = range(10)
KEY_ASTERISK, KEY_POUND = 10, 11
KEY_LEFT, KEY_UP, KEY_RIGHT, KEY_DOWN, KEY_SELECT = 16, 17, 18, 19, 20
KEY_SOFT1, KEY_SOFT2 = 21, 22
KEY_NAMES = {"left": KEY_LEFT, "up": KEY_UP, "right": KEY_RIGHT, "down": KEY_DOWN,
             "select": KEY_SELECT, "ok": KEY_SELECT, "soft1": KEY_SOFT1, "soft2": KEY_SOFT2,
             "back": KEY_SOFT2, **{str(i): i for i in range(10)}, "*": KEY_ASTERISK, "#": KEY_POUND}


def key_code(k) -> int:
    """``'select'`` / ``'up'`` / ``5`` -> DoJa key code."""
    if isinstance(k, int):
        return k
    return KEY_NAMES[str(k).lower()]


class OracleError(RuntimeError):
    """The oracle answered ``ok: false`` (carries the Java stack)."""

    def __init__(self, reply: dict):
        self.reply = reply
        super().__init__(f"{reply.get('error')}\n  cause: {reply.get('cause')}\n  "
                         + "\n  ".join(reply.get("stack") or []))


def find_java() -> Optional[str]:
    j = os.environ.get("FFD_JAVA")
    if j:
        return j
    home = os.environ.get("JAVA_HOME")
    if home:
        cand = Path(home) / "bin" / ("java.exe" if os.name == "nt" else "java")
        if cand.exists():
            return str(cand)
    return shutil.which("java")


def _javac_cmd(java: str) -> list:
    jc = shutil.which("javac")
    if jc is None:
        sib = Path(java).with_name("javac.exe" if os.name == "nt" else "javac")
        if sib.exists():
            jc = str(sib)
    if jc:
        return [jc]
    return [java, "-m", "jdk.compiler/com.sun.tools.javac.Main"]


def _clean_env() -> dict:
    env = dict(os.environ)
    env.pop("JAVA_TOOL_OPTIONS", None)      # agents that print banners would corrupt nothing, but keep it quiet
    return env


def ensure_built(java: Optional[str] = None, force: bool = False) -> Path:
    """Compile ``tools/jvm_oracle/src`` into ``tools/jvm_oracle/build`` when stale."""
    java = java or find_java()
    if java is None:
        raise RuntimeError("no Java runtime found (install a JDK 11+ or set FFD_JAVA)")
    sources = sorted(SRC_DIR.rglob("*.java"))
    stamp = BUILD_DIR / ".stamp"
    newest = max(p.stat().st_mtime for p in sources)
    if not force and stamp.exists() and stamp.stat().st_mtime >= newest:
        return BUILD_DIR
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    argfile = BUILD_DIR / "sources.txt"
    # javac @argfiles split on whitespace unless quoted (the project path has spaces)
    argfile.write_text("\n".join('"' + str(p).replace("\\", "\\\\") + '"' for p in sources),
                       encoding="utf-8")
    cmd = _javac_cmd(java) + ["-nowarn", "-encoding", "UTF-8", "--release", "11",
                              "-d", str(BUILD_DIR), f"@{argfile}"]
    r = subprocess.run(cmd, capture_output=True, text=True, env=_clean_env())
    if r.returncode != 0:
        raise RuntimeError("JVM oracle build failed:\n" + r.stdout + r.stderr)
    stamp.write_text("ok")
    return BUILD_DIR


def default_sp(name: str = "Chapter3") -> Path:
    p = Path(name)
    if p.suffix == ".sp" and p.exists():
        return p
    return DEFAULT_SP_DIR / (name if name.endswith(".sp") else name + ".sp")


def sp_header(sp_path) -> bytes:
    """The 23 header bytes the game keeps at scratchpad offset 0 (after the 64-byte dump header)."""
    with open(sp_path, "rb") as f:
        f.seek(64)
        return f.read(23)


def offline_patch(hdr: bytes, args: Sequence[str] = DEFAULT_ARGS) -> dict:
    """Header bytes to change (in memory only) so a dumped chapter boots offline.

    * byte 6 = app-data version: dumps made with an older app build (6) would
      be invalidated by this jar (``008``) and re-downloaded;
    * byte 11 = server-sync flag: 0 makes the boot fetch the server save
      (``j.method_1100(1)`` request 2) before the title.

    Both requests need the (long gone) Square Enix server; the data on the
    scratchpad are not changed. The Prologue and Online dumps need byte 6, the
    Online dump also byte 11.
    """
    patch = {}
    want = int(args[0]) & 0xFF
    if len(hdr) > 6 and hdr[6] != want:
        patch[6] = want
    if len(hdr) > 11 and hdr[11] == 0:
        patch[11] = 1
    return patch


class MobileJVM:
    """One running oracle process (one game instance).

    >>> with MobileJVM() as jvm:                      # doctest: +SKIP
    ...     jvm.boot(default_sp("Chapter3"), seed=1)
    ...     jvm.step(160)
    ...     jvm.screenshot("title.png")
    """

    def __init__(self, jar=None, java: Optional[str] = None, heap: str = "256m"):
        self.java = java or find_java()
        if self.java is None:
            raise RuntimeError("no Java runtime found (install a JDK 11+ or set FFD_JAVA)")
        self.jar = Path(jar) if jar else DEFAULT_JAR
        build = ensure_built(self.java)
        cmd = [self.java, f"-Xmx{heap}", "-Xss16m", "-Djava.awt.headless=true",
               # DoJa phones decode `new String(bytes)` as Shift_JIS; text widths
               # and message paging depend on it.
               "-Dfile.encoding=MS932", "-Dsun.jnu.encoding=MS932",
               "-cp", str(build), "fforacle.jvm.Oracle"]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                     env=_clean_env())
        self._n = 0
        self._lock = threading.Lock()
        self.booted = False

    # -- plumbing ---------------------------------------------------------
    def request(self, op: str, /, **kw) -> Any:
        with self._lock:
            self._n += 1
            kw.update(op=op, id=self._n)
            self.proc.stdin.write(json.dumps(kw) + "\n")
            self.proc.stdin.flush()
            line = self.proc.stdout.readline()
        if not line:
            err = self.proc.stderr.read() if self.proc.poll() is not None else ""
            raise RuntimeError("JVM oracle exited: " + err[-4000:])
        rep = json.loads(line)
        if not rep.get("ok"):
            raise OracleError(rep)
        return rep.get("result")

    def close(self):
        if self.proc.poll() is None:
            try:
                self.request("quit")
            except Exception:
                pass
            try:
                self.proc.wait(timeout=5)
            except Exception:
                self.proc.kill()
        for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            try:
                if stream:
                    stream.close()
            except Exception:
                pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # -- life cycle -------------------------------------------------------
    def _load_args(self, sp, accept_version: bool, args: Sequence[str], sp_patch: Optional[dict],
                   upconvert_v6: bool = True):
        patch = dict(sp_patch or {})
        if sp is not None and accept_version:
            for k, v in offline_patch(sp_header(sp), args).items():
                patch.setdefault(k, v)
        return dict(jar=str(self.jar), sp=str(sp) if sp else None, args=list(args),
                    sp_patch={str(k): v for k, v in patch.items()}, upconvert_v6=upconvert_v6)

    def load(self, sp=None, accept_version: bool = True, args=DEFAULT_ARGS, sp_patch=None,
             upconvert_v6: bool = True):
        """Load jar + scratchpad without starting the game (routine-only use)."""
        return self.request("load", **self._load_args(sp, accept_version, args, sp_patch, upconvert_v6))

    def boot(self, sp=None, seed: int = 0, accept_version: bool = True, args=DEFAULT_ARGS,
             sp_patch=None, audio: Optional[Sequence[int]] = None, upconvert_v6: bool = True):
        """Start ``FFL`` on a game thread and park at frame boundary 0.

        ``accept_version`` applies :func:`offline_patch`; ``upconvert_v6`` widens
        a version-6 boot_data (Prologue / Online dumps) to the layout this jar reads.
        """
        kw = self._load_args(sp, accept_version, args, sp_patch, upconvert_v6)
        r = self.request("load", **kw)
        if audio is not None:
            self.request("audio", complete_after=list(audio))
        r = self.request("boot", seed=seed)
        self.booted = True
        return r

    def step(self, frames: int = 1, input: Optional[Iterable] = None) -> dict:
        """Run ``frames`` frames. ``input`` = ``[[offset, held_mask|None, [keys]|None], ...]``."""
        inp = []
        for e in input or ():
            off, held, keys = (list(e) + [None, None])[:3]
            inp.append([off, held, [key_code(k) for k in keys] if keys else None])
        return self.request("step", frames=frames, input=inp)

    def press(self, key, frames: int = 1) -> dict:
        """Press ``key`` once and run ``frames`` frames."""
        return self.step(frames, input=[[0, None, [key]]])

    def press_seq(self, keys: Iterable, gap: int = 4) -> dict:
        r = None
        for k in keys:
            r = self.press(k, gap)
        return r

    # -- state ------------------------------------------------------------
    def get(self, path: Sequence, depth: int = 6):
        return self.request("get", path=list(path), depth=depth)

    def set(self, path: Sequence, value):
        return self.request("set", path=list(path), value=value)

    def call(self, cls: str, name: str, desc: str, *args, self_obj=None, store: Optional[str] = None,
             args_out: bool = False, depth: int = 6):
        kw = dict(cls=cls, name=name, desc=desc, args=list(args), depth=depth)
        if self_obj is not None:
            kw["self"] = self_obj
        if store:
            kw["store"] = store
        if args_out:
            kw["args_out"] = True
        return self.request("call", **kw)

    def new(self, cls: str, store: str, depth: int = 1) -> dict:
        """Instantiate game class ``cls`` (no-arg constructor) as handle ``store`` (path ``["@store", ...]``)."""
        return self.request("new", cls=cls, store=store, depth=depth)

    def hold(self, path: Sequence, store: str) -> None:
        """Keep the object at ``path`` as handle ``store`` (pass it to calls as ``{"h": store}``)."""
        self.request("hold", path=list(path), store=store)

    def image(self, store: str, path) -> str:
        """Write the DoJa ``Image`` held as ``store`` (a ``createImage`` target) to an ARGB PNG."""
        return self.request("image", store=store, path=str(path))

    def pixels(self, store: str):
        """The DoJa ``Image`` held as ``store`` as ``(w, h, rgb bytes)`` (no file round trip)."""
        r = self.request("pixels", store=store)
        return r["w"], r["h"], base64.b64decode(r["rgb"])

    def batch(self, ops: Sequence[dict]) -> list:
        """Run several requests (``{"op": ..., ...}`` dicts, e.g. from :meth:`op_call`) in one
        round trip; returns their results in order."""
        return self.request("batch", ops=list(ops))

    @staticmethod
    def op_call(cls: str, name: str, desc: str, *args, self_obj=None, store: Optional[str] = None,
                depth: int = 0) -> dict:
        """A ``call`` request for :meth:`batch`."""
        kw = dict(op="call", cls=cls, name=name, desc=desc, args=list(args), depth=depth)
        if self_obj is not None:
            kw["self"] = self_obj
        if store:
            kw["store"] = store
        return kw

    def renew(self, path: Sequence) -> int:
        """Replace every element of the object array at ``path`` with a fresh instance
        (pooled objects keep stale fields across uses; this gives a clean pool)."""
        return self.request("renew", path=list(path))

    def fill(self, path: Sequence, values: dict):
        """Write several fields (``{"name:desc": value}``) of the object at ``path`` in place."""
        return self.request("fill", path=list(path), value=values)

    def statics(self, cls: str, depth: int = 6) -> dict:
        return self.request("statics", cls=cls, depth=depth)

    def snapshot(self, classes: Sequence[str], depth: int = 6) -> dict:
        return self.request("snapshot", classes=list(classes), depth=depth)

    def rng(self, **kw) -> dict:
        """``seed=``, ``sequence=[nextInt values]``, ``log=True``, ``reset_count=True``."""
        return self.request("rng", **kw)

    def state(self) -> dict:
        return self.request("state")

    def trace(self) -> list:
        return self.request("trace")

    def ihash(self, paths: Sequence[Sequence]) -> list:
        """``System.identityHashCode`` of the object at each path (None for null)."""
        return self.request("ihash", paths=[list(p) for p in paths])

    def glog(self, on: Optional[bool] = None) -> list:
        """The display list: every DoJa drawing call since the last read, as ``[target, call,
        args...]`` (images / textures by tag, floats as hex bit patterns); *on* switches the
        logging (the stand-in's ``fforacle.jvm.GLog``)."""
        kw = {} if on is None else {"on": bool(on)}
        return self.request("glog", **kw)

    def screenshot(self, path) -> str:
        return self.request("screenshot", path=str(path))

    def sp_bytes(self, pos: int, length: int) -> bytes:
        return bytes.fromhex(self.request("sp", pos=pos, len=length))


def available(jar=None) -> bool:
    """True when a Java runtime and the user's jar are present (tests skip otherwise)."""
    jar = Path(jar) if jar else DEFAULT_JAR
    return find_java() is not None and jar.exists()

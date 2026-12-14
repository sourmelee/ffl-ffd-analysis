"""Load the Android base and every Mobile source once per process.

``main_mobile.obb`` and other repacked OBBs are deliberately not inputs: they
are outputs of the Ports pipeline and would let earlier conversions vouch for
themselves.
"""
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKSPACE = ROOT.parent
DEFAULTS = {
    "raw": WORKSPACE / "Android/raw_obb",
    "proper": WORKSPACE / "Android/proper_obb",
    "scratchpads": WORKSPACE / "Mobile/Scratchpads",
    "jar": WORKSPACE / "Mobile/Final_Fantasy_Legends.jar",
}


@lru_cache(maxsize=1)
def load(raw=None, proper=None, scratchpads=None, jar=None):
    from ..ports.android import AndroidBase
    from ..ports.session import slot_label
    from ..ports.sources import MobileSources, jar_files
    raw, proper = Path(raw or DEFAULTS["raw"]), Path(proper or DEFAULTS["proper"])
    sp_dir, jar = Path(scratchpads or DEFAULTS["scratchpads"]), Path(jar or DEFAULTS["jar"])
    base = AndroidBase.from_folders(raw if raw.is_dir() else None, proper if proper.is_dir() else None)
    paths = {slot_label(p.stem): str(p) for p in sorted(sp_dir.glob("*.sp"))}
    sources = MobileSources.from_paths(paths, base.raw if base.raw is not None else base.proper,
                                       jar_files(jar) if jar.is_file() else None)
    return base, sources, paths

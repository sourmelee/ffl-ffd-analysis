"""Non-GUI helpers behind the Bake and OBB views: read a packed OBB back, summarise a bake
manifest, and load a tool module from ``tools/`` for the analyzer views."""
from __future__ import annotations

import importlib.util
import json
import os
import sys
from typing import Dict, List, Tuple

from .settings import PY_DIR


def folder_entries(folder: str) -> Dict[str, str]:
    """{entry name: file path} the way ``folder_to_obb`` names them."""
    folder = os.path.normpath(folder)
    out = {}
    for root, _dirs, names in sorted(os.walk(folder)):
        for name in sorted(names):
            full = os.path.join(root, name)
            out[os.path.relpath(full, folder).replace(os.sep, '/')] = full
    return out


def verify_pack(folder: str, obb_path: str, limit: int = 20) -> Tuple[int, List[str]]:
    """Read ``obb_path`` back (raw mode) and compare it with ``folder``.
    Returns (entries read, problems) — no problems means every file came back byte-exact."""
    from ..containers.obb import load_obb_as_dict
    got = load_obb_as_dict(obb_path, mode='raw')
    want = folder_entries(folder)
    problems: List[str] = []
    if len(got) != len(want):
        problems.append(f'{len(got)} entries in the OBB, {len(want)} files in the folder')
    for name, path in want.items():
        if name not in got:
            problems.append(f'missing: {name}')
        else:
            with open(path, 'rb') as fh:
                if fh.read() != got[name]:
                    problems.append(f'different bytes: {name}')
        if len(problems) >= limit:
            problems.append('…')
            break
    return len(got), problems


def manifest_summary(manifest: dict) -> List[Tuple[str, str]]:
    """(key, text) rows for a bake ``manifest.json``."""
    rows = []
    for k, v in manifest.items():
        if isinstance(v, list):
            text = f'{len(v)} entries'
        elif isinstance(v, dict):
            if v and all(isinstance(x, (int, float, bool)) for x in v.values()):
                text = ', '.join(f'{a}={b}' for a, b in v.items())
            else:
                text = json.dumps(v, ensure_ascii=False)
                if len(text) > 160:
                    text = text[:157] + '…'
        else:
            text = str(v)
        rows.append((k, text))
    return rows


def read_manifest(out_dir: str):
    p = os.path.join(out_dir, 'manifest.json')
    if not os.path.isfile(p):
        return None
    with open(p, encoding='utf-8') as fh:
        return json.load(fh)


_MODS: dict = {}


def tool_module(name: str):
    """Import ``tools/<name>.py`` (its ``main`` is not run) under a private module name, so
    a view reuses the tool's own functions instead of copying them."""
    if name in _MODS:
        return _MODS[name]
    path = PY_DIR / 'tools' / f'{name}.py'
    spec = importlib.util.spec_from_file_location(f'_ffo_tool_{name}', str(path))
    if spec is None or spec.loader is None:
        raise ImportError(f'cannot load {path}')
    mod = importlib.util.module_from_spec(spec)
    tools_dir = str(PY_DIR / 'tools')
    added = tools_dir not in sys.path
    if added:
        sys.path.insert(0, tools_dir)                  # a tool may import its siblings
    try:
        spec.loader.exec_module(mod)
    finally:
        if added and tools_dir in sys.path:
            sys.path.remove(tools_dir)
    _MODS[name] = mod
    return mod

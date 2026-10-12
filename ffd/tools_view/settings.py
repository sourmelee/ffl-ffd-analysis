"""Where the command-line tools find the user's own files, and the environment they run in.

The paths live in the toolkit config (``.ffd_toolkit_config.json``, key ``tool_runner``;
never committed).  A path left empty falls back to its environment variable and then to the
project layout the tools already assume (``Android/…``, ``Mobile/…`` next to ``Python/``).
The files the analyzers read from the proper OBB folder are derived from that one folder.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Dict, Optional

#: ``Python/`` (FFOracle) and the project folder that holds ``Android/`` and ``Mobile/``
PY_DIR = Path(__file__).resolve().parents[2]
PROJECT = PY_DIR.parent

#: (key, label, 'file' | 'dir', environment variable, default under the project)
PATHS = (
    ('so', 'libjniproxy.so', 'file', 'FFD_LIBJNIPROXY',
     PROJECT / 'Android' / 'FF DIMENSIONS' / 'lib' / 'arm64-v8a' / 'libjniproxy.so'),
    ('proper_obb', 'Proper OBB folder', 'dir', 'FFD_PROPER_OBB', PROJECT / 'Android' / 'proper_obb'),
    ('main_obb', 'main.obb', 'file', None, PROJECT / 'Android' / 'main.obb'),
    ('jar', 'Mobile jar', 'file', None, PROJECT / 'Mobile' / 'Final_Fantasy_Legends.jar'),
    ('java', 'Java (JDK 11+)', 'file', 'FFD_JAVA', None),
)
PATH_INFO = {k: (label, kind, env, default) for k, label, kind, env, default in PATHS}

#: files read from the proper OBB folder: key -> (file name, environment variable)
DERIVED = {
    'boot': ('boot_data.dat', 'FFD_BOOT'),
    'bsc': ('bsc.dat', 'FFD_BSC'),
    'form': ('form.bin', 'FFD_FORM'),
    'msd': ('system_message.msd', 'FFD_MSD'),
    'efc': ('btlefc_sp.dat', None),
    'anm': ('btlanm_sp.dat', None),
}


class Settings:
    """The Tool Runner's saved paths and last-used form values."""

    CONFIG_KEY = 'tool_runner'

    def __init__(self, paths: Optional[Dict[str, str]] = None, last: Optional[dict] = None):
        self.paths: Dict[str, str] = dict(paths or {})
        self.last: dict = dict(last or {})
        self._listeners = []

    def add_listener(self, cb) -> None:
        self._listeners.append(cb)

    def set_paths(self, paths: Dict[str, str]) -> None:
        """Replace the saved paths, store them and tell every view."""
        self.paths = {k: v.strip() for k, v in paths.items() if v and v.strip()}
        self.save()
        for cb in list(self._listeners):
            try:
                cb()
            except Exception as exc:                   # one broken view must not stop the rest
                print(f'[tools] settings listener failed: {exc}', file=sys.stderr)

    # ---- persistence -------------------------------------------------------------------
    @classmethod
    def load(cls) -> 'Settings':
        try:
            from ..project.serialize import load_config
            cfg = load_config().get(cls.CONFIG_KEY) or {}
        except Exception:
            cfg = {}
        return cls(cfg.get('paths'), cfg.get('last'))

    def save(self) -> None:
        try:
            from ..project.serialize import load_config, save_config
            cfg = load_config()
            cfg[self.CONFIG_KEY] = {'paths': {k: v for k, v in self.paths.items() if v},
                                    'last': self.last}
            save_config(cfg)
        except Exception as exc:                       # a read-only folder must not break the view
            print(f'[tools] could not save settings: {exc}', file=sys.stderr)

    # ---- resolution --------------------------------------------------------------------
    def path(self, key: str) -> str:
        """The configured path, else its environment variable, else the project default when
        it exists; '' when none is known."""
        if key in DERIVED:
            return self.derived(key)
        explicit = (self.paths.get(key) or '').strip()
        if explicit:
            return explicit
        _label, kind, env, default = PATH_INFO[key]
        if env and os.environ.get(env):
            return os.environ[env]
        if key == 'java':
            try:
                from ..mobile.jvm import find_java
                return find_java() or ''
            except Exception:
                return ''
        if default is not None and (default.is_dir() if kind == 'dir' else default.is_file()):
            return str(default)
        return ''

    def derived(self, key: str) -> str:
        """A file of the proper OBB folder (``boot`` -> ``boot_data.dat``), '' if absent."""
        name, env = DERIVED[key]
        folder = self.path('proper_obb')
        if folder:
            cand = os.path.join(folder, name)
            if os.path.isfile(cand):
                return cand
        if env and os.environ.get(env) and os.path.isfile(os.environ[env]):
            return os.environ[env]
        return ''

    def env(self, base: Optional[dict] = None) -> Dict[str, str]:
        """The environment a tool runs in: unbuffered UTF-8 output, ``Python/`` importable,
        and the FFD_* variables the tools read for their defaults."""
        env = dict(os.environ if base is None else base)
        env['PYTHONUNBUFFERED'] = '1'
        env['PYTHONIOENCODING'] = 'utf-8'
        pp = env.get('PYTHONPATH', '')
        env['PYTHONPATH'] = str(PY_DIR) + (os.pathsep + pp if pp else '')
        for key, (_label, _kind, var, _default) in PATH_INFO.items():
            if var:
                v = self.path(key)
                if v:
                    env[var] = v
        for key, (_name, var) in DERIVED.items():
            if var:
                v = self.derived(key)
                if v:
                    env[var] = v
        return env

    # ---- remembered form values --------------------------------------------------------
    def remembered(self, tool_key: str) -> dict:
        v = self.last.get(tool_key)
        return v if isinstance(v, dict) else {}

    def remember(self, tool_key: str, values: dict) -> None:
        self.last[tool_key] = values


_SHARED: Optional[Settings] = None


def shared() -> Settings:
    """The workbench's one Settings (loaded on first use)."""
    global _SHARED
    if _SHARED is None:
        _SHARED = Settings.load()
    return _SHARED


def python_exe() -> str:
    """The interpreter tools run with: this one (``pythonw.exe`` swapped for ``python.exe``
    so a console tool keeps its output)."""
    exe = sys.executable or 'python'
    base = os.path.basename(exe).lower()
    if base.startswith('pythonw'):
        cand = os.path.join(os.path.dirname(exe), base.replace('pythonw', 'python'))
        if os.path.isfile(cand):
            return cand
    return exe

"""What a command-line tool needs before it can run, checked without importing the tool.

Two kinds of requirement:

* Python packages (Unicorn, pyelftools, numpy) — the view offers a one-click
  ``python -m pip install …`` for the interpreter the workbench runs on (the tools run on the
  same interpreter).
* The user's own files and programs (``libjniproxy.so``, the Mobile jar, the proper OBB
  folder, a JDK) — the view only says where they are looked for; nothing is
  downloaded.
"""
from __future__ import annotations

import importlib
import importlib.util
import os
from dataclasses import dataclass
from typing import Iterable, List, Optional, Sequence, Tuple

from .settings import Settings, python_exe


@dataclass(frozen=True)
class Dep:
    key: str
    title: str
    why: str
    pip: Optional[str] = None          # package to install when it is a Python package
    module: Optional[str] = None       # import name checked with importlib
    fix: str = ''                      # what to do when it is not a package


DEPS = {
    'unicorn': Dep('unicorn', 'Unicorn', 'CPU emulator that runs the original ARM64 code',
                   pip='unicorn', module='unicorn'),
    'pyelftools': Dep('pyelftools', 'pyelftools', 'reads the symbols and relocations of the .so',
                      pip='pyelftools', module='elftools'),
    'numpy': Dep('numpy', 'numpy', 'array maths used by the sprite classifier',
                 pip='numpy', module='numpy'),
    'so': Dep('so', 'libjniproxy.so', 'your own Android game library (APK lib/arm64-v8a)',
              fix='Point "libjniproxy.so" at your copy under Tool Runner > Your files (or set '
                  'FFD_LIBJNIPROXY).'),
    'proper_obb': Dep('proper_obb', 'Proper OBB folder', 'your main.obb extracted in proper mode',
                      fix='Extract main.obb in "proper" mode (Tools > OBB Pack / Extract) and '
                          'point "Proper OBB folder" at it under Tool Runner > Your files.'),
    'java': Dep('java', 'Java JDK 11+', 'runs the original Mobile classes (java + javac)',
                fix='Install a JDK 11 or newer, then set JAVA_HOME or point "Java" at its java '
                    'executable under Tool Runner > Your files.'),
    'jar': Dep('jar', 'Final_Fantasy_Legends.jar', 'your own Mobile game jar',
               fix='Point "Mobile jar" at your copy under Tool Runner > Your files.'),
}

#: the usual sets
ARM = ('unicorn', 'pyelftools', 'so')
JVM = ('java', 'jar')


def status(key: str, settings: Settings) -> Tuple[bool, str]:
    """(present, detail) for one requirement."""
    d = DEPS[key]
    if d.module:
        try:
            spec = importlib.util.find_spec(d.module)
        except (ImportError, ValueError):
            spec = None
        if spec is None:
            return False, f'not installed in {python_exe()}'
        return True, os.path.dirname(spec.origin or '') or 'installed'
    path = settings.path(key)
    if key == 'proper_obb':
        ok = bool(path) and os.path.isdir(path)
    else:
        ok = bool(path) and os.path.isfile(path)
    return ok, (path if ok else (f'not found: {path}' if path else 'not set'))


def check(keys: Iterable[str], settings: Settings) -> List[Tuple[Dep, bool, str]]:
    return [(DEPS[k], *status(k, settings)) for k in keys if k in DEPS]


def missing_packages(results: Sequence[Tuple[Dep, bool, str]]) -> List[str]:
    return [d.pip for d, ok, _ in results if not ok and d.pip]


def pip_command(packages: Sequence[str]) -> List[str]:
    return [python_exe(), '-m', 'pip', 'install', *packages]


def install_advice(pip_output: str) -> str:
    """What to tell the user when ``pip install`` failed."""
    if 'externally-managed-environment' in pip_output:
        return ('This Python is managed by the operating system, so pip will not install into it. '
                'Create a virtual environment (python -m venv .venv), install Pillow and the '
                'packages there, and start FFOracle from it.')
    if 'No module named pip' in pip_output:
        return 'This Python has no pip. Install it (python -m ensurepip) and try again.'
    return 'pip did not finish cleanly; see the log.'


def refresh() -> None:
    """Forget cached import lookups after an install (and pick up a user site-packages
    folder pip may just have created)."""
    import site
    import sys
    try:
        usp = site.getusersitepackages()
        if usp and os.path.isdir(usp) and usp not in sys.path:
            site.addsitedir(usp)
    except Exception:
        pass
    importlib.invalidate_caches()

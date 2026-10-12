"""Read a command-line tool's ``argparse`` options without running the tool.

Run as ``python -m ffd.tools_view.introspect <script.py | package.module>``: the tool is
executed as ``__main__`` with ``ArgumentParser.parse_args`` replaced by a trap that stops it
at its first parse and prints the parser as JSON (``parser_spec``).  Optional heavy
dependencies the tool imports at module level (unicorn, pyelftools) are replaced by inert
stand-ins first, so a tool can be described on a machine that cannot run it.  Done in a
child process so nothing the tool imports or inserts into ``sys.path`` touches the
workbench.
"""
from __future__ import annotations

import argparse
import importlib.machinery
import json
import os
import runpy
import sys
import types

#: modules replaced by stand-ins when they are missing (the oracles import them at the top)
STUBBED = ('unicorn', 'unicorn.arm64_const', 'unicorn.unicorn_const', 'elftools', 'elftools.elf',
           'elftools.elf.elffile', 'elftools.elf.relocation', 'elftools.elf.sections')


class _Captured(BaseException):
    """Raised by the trap; a BaseException so tools' ``except Exception`` cannot swallow it."""

    def __init__(self, parser):
        super().__init__('captured')
        self.parser = parser


class _Inert:
    """Anything a stubbed module hands out: callable, attribute-able, int-like."""

    def __init__(self, *a, **k):
        pass

    def __call__(self, *a, **k):
        return _Inert()

    def __getattr__(self, name):
        return _Inert()

    def __int__(self):
        return 0

    __index__ = __int__

    def __or__(self, other):
        return self

    __ror__ = __and__ = __rand__ = __add__ = __radd__ = __or__


def _install_stubs():
    for name in STUBBED:
        root = name.split('.')[0]
        if not getattr(sys.modules.get(root), '__ffo_stub__', False):
            try:
                __import__(root)
                continue                                   # the real package is there
            except ImportError:
                pass
        mod = types.ModuleType(name)
        mod.__getattr__ = lambda attr: _Inert                # type: ignore[attr-defined]
        mod.__path__ = []                                    # a package, so submodules import
        mod.__spec__ = importlib.machinery.ModuleSpec(name, None)
        mod.__ffo_stub__ = True
        sys.modules[name] = mod
        parent, _, child = name.rpartition('.')
        if parent and parent in sys.modules:
            setattr(sys.modules[parent], child, mod)


def _jsonable(v):
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    if v is argparse.SUPPRESS:
        return None
    return repr(v)


def parser_spec(p: argparse.ArgumentParser) -> dict:
    """An ``ArgumentParser`` as plain data: description and every action (sub-parsers
    recursively)."""
    out = {'description': p.description or '', 'prog': p.prog, 'actions': []}
    for a in p._actions:
        if isinstance(a, argparse._HelpAction):
            continue
        if isinstance(a, argparse._SubParsersAction):
            subs = {}
            helps = {ca.dest: ca.help for ca in a._choices_actions}
            for name, sp in a.choices.items():
                s = parser_spec(sp)
                s['help'] = helps.get(name) or ''
                subs[name] = s
            out['subcommands'] = {'dest': a.dest, 'required': bool(getattr(a, 'required', False)),
                                  'choices': subs}
            continue
        kind = type(a).__name__.lstrip('_').replace('Action', '') or 'Store'
        out['actions'].append({
            'kind': kind,                                    # Store, StoreTrue, StoreFalse, StoreConst, Append, Count, ...
            'options': list(a.option_strings),               # [] for a positional
            'dest': a.dest,
            'nargs': _jsonable(a.nargs),
            'const': _jsonable(a.const),
            'default': _jsonable(a.default),
            'type': getattr(a.type, '__name__', None) if a.type is not None else None,
            'choices': _jsonable(list(a.choices)) if a.choices is not None else None,
            'required': bool(a.required),
            'help': (a.help if a.help is not argparse.SUPPRESS else '') or '',
            'metavar': _jsonable(a.metavar),
        })
    return out


def describe(target: str, cwd: str = None) -> dict:
    """Run ``target`` (a script path or a ``package.module`` name) until it parses its
    arguments; return the parser spec, or ``{'error': ...}``."""
    _install_stubs()

    def trap(self, args=None, namespace=None):
        raise _Captured(self)

    argparse.ArgumentParser.parse_args = trap              # type: ignore[assignment]
    argparse.ArgumentParser.parse_known_args = trap        # type: ignore[assignment]
    old_argv, old_path, old_cwd = list(sys.argv), list(sys.path), os.getcwd()
    try:
        if cwd:
            os.chdir(cwd)
        if target.endswith('.py'):
            sys.argv = [target]
            sys.path.insert(0, os.path.dirname(os.path.abspath(target)))
            runpy.run_path(target, run_name='__main__')
        else:
            sys.argv = [target]
            runpy.run_module(target, run_name='__main__', alter_sys=True)
    except _Captured as c:
        return parser_spec(c.parser)
    except SystemExit as e:
        return {'error': f'the tool exited ({e.code}) before parsing any arguments: it does not use argparse'}
    except BaseException as e:                              # noqa: BLE001 - report anything
        return {'error': f'{type(e).__name__}: {e}'}
    finally:
        sys.argv, sys.path[:] = old_argv, old_path
        os.chdir(old_cwd)
    return {'error': 'the tool finished without parsing any arguments'}


def main(argv=None) -> int:
    """Describe ``argv[0]`` and print the spec as JSON on stdout (whatever the tool prints
    while it is imported goes to stderr)."""
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print('usage: python -m ffd.tools_view.introspect <script.py | package.module> [cwd]', file=sys.stderr)
        return 2
    real_stdout = sys.stdout
    sys.stdout = sys.stderr
    try:
        spec = describe(argv[0], argv[1] if len(argv) > 1 else None)
    finally:
        sys.stdout = real_stdout
    real_stdout.write(json.dumps(spec))
    real_stdout.flush()
    return 0 if 'error' not in spec else 1


if __name__ == '__main__':
    sys.exit(main())

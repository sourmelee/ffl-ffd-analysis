"""A tool's argparse spec as form fields, and form values back to an argv.

``fields(spec)`` turns the actions of one parser level into ``Field``s (what kind of input,
its default, whether it is a path).  ``build_argv`` turns the values the user typed into the
command line: positionals first, then options, then the subcommand with its own positionals
and options — the order every tool here accepts (the two ``ffd_toolkit.py`` modes need their
positionals first).  An empty text field means "leave the tool's own default".
"""
from __future__ import annotations

import os
import shlex
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

SKIP = {'Help', 'Version', 'SubParsers'}

#: option names that are paths, by what they hold
FILE_DESTS = {'so', 'boot', 'bsc', 'form', 'msd', 'efc', 'anm', 'jar', 'corpus', 'cases_file'}
DIR_DESTS = {'proper', 'raw_dir', 'sp_dir', 'ffsmith', 'ffseraph', 'ffseraph_base', 'out_dir'}
SAVE_DESTS = {'out', 'output', 'o', 'json', 'write_specs', 'export'}

#: dest -> settings key whose path pre-fills an empty field
HINTS = {'so': 'so', 'boot': 'boot', 'bsc': 'bsc', 'form': 'form', 'msd': 'msd', 'efc': 'efc',
         'anm': 'anm', 'jar': 'jar', 'proper': 'proper_obb'}
#: inputs that only add names / locate a program: pre-filling them never changes what a run does
#: (an oracle's optional --boot / --bsc / --efc / --anm switch it from synthetic to retail data)
SAFE_HINTS = {'msd', 'form', 'jar', 'so'}


@dataclass
class Field:
    dest: str
    option: Optional[str]          # the long option, None for a positional
    kind: str                      # flag | count | choice | int | float | text | list
    default: Any
    help: str
    required: bool
    choices: Optional[list]
    nargs: Any
    action: str
    path: Optional[str] = None     # file | dir | save

    @property
    def positional(self) -> bool:
        return self.option is None

    @property
    def label(self) -> str:
        return self.option if self.option else f'<{self.dest}>'

    def default_text(self) -> str:
        d = self.default
        if d is None or d is False or d == '' or d == []:
            return ''
        if isinstance(d, (list, tuple)):
            return ' '.join(str(x) for x in d)
        return str(d)


def _long(options: Sequence[str]) -> Optional[str]:
    if not options:
        return None
    longs = [o for o in options if o.startswith('--')]
    return (longs or list(options))[0]


def _path_kind(a: dict) -> Optional[str]:
    if a.get('path'):
        return a['path']
    if a.get('kind') in ('StoreTrue', 'StoreFalse', 'StoreConst', 'Count', 'AppendConst'):
        return None
    if a.get('type') in ('int', 'float') or a.get('choices'):
        return None
    dest = a['dest']
    hlp = (a.get('help') or '').lower()
    if dest in SAVE_DESTS:
        return 'save'
    if dest in DIR_DESTS or dest == 'obb' and ('folder' in hlp or 'dir' in hlp):
        return 'dir'
    if dest in FILE_DESTS or dest == 'obb':
        return 'file'
    if 'folder' in hlp or 'directory' in hlp:
        return 'dir'
    if any(w in hlp for w in ('path', '.dat', '.bin', '.msd', '.json', '.so', '.jar', '.obb', 'file')):
        return 'file'
    d = a.get('default')
    if isinstance(d, str) and os.path.isabs(d):
        return 'dir' if os.path.isdir(d) else 'file'
    return None


def to_field(a: dict) -> Optional[Field]:
    kind = a.get('kind') or 'Store'
    if kind in SKIP:
        return None
    nargs = a.get('nargs')
    if kind in ('StoreTrue', 'StoreFalse', 'StoreConst', 'BooleanOptional'):
        fk = 'flag'
    elif kind == 'Count':
        fk = 'count'
    elif kind in ('Append', 'Extend') or nargs in ('*', '+') or (isinstance(nargs, int) and nargs > 1):
        fk = 'list'
    elif a.get('choices'):
        fk = 'choice'
    elif a.get('type') == 'int':
        fk = 'int'
    elif a.get('type') == 'float':
        fk = 'float'
    else:
        fk = 'text'
    return Field(dest=a['dest'], option=_long(a.get('options') or []), kind=fk,
                 default=a.get('default'), help=a.get('help') or '',
                 required=bool(a.get('required')), choices=a.get('choices'), nargs=nargs,
                 action=kind, path=_path_kind(a))


def fields(spec: dict) -> List[Field]:
    out = []
    for a in spec.get('actions', []):
        f = to_field(a)
        if f is not None:
            out.append(f)
    return out


def subcommands(spec: dict) -> Dict[str, dict]:
    return (spec.get('subcommands') or {}).get('choices') or {}


def hint_value(f: Field, path_of, eager: bool = True) -> str:
    """The settings path that pre-fills ``f`` when its default names no usable file
    (``None`` / ``''`` / a bare file name), else ''.  With ``eager`` False (the oracles) an
    optional data input is only pre-filled when it is a pure lookup (``SAFE_HINTS``) or the
    tool's default is a bare file name it expects to find."""
    key = HINTS.get(f.dest)
    if key is None and f.dest == 'obb' and f.path == 'dir':
        key = 'proper_obb'
    if key is None:
        return ''
    d = f.default
    if isinstance(d, str) and d and (os.sep in d or '/' in d):
        return ''                                  # the tool already knows a full path
    bare = isinstance(d, str) and bool(d)
    if not (eager or f.required or bare or f.dest in SAFE_HINTS):
        return ''
    return path_of(key) or ''


def _tokens(text: str) -> List[str]:
    """Split a several-values field: spaces separate, quotes group; a backslash is kept as
    typed (Windows paths)."""
    try:
        return shlex.split(text.replace('\\', '\\\\'), posix=True)
    except ValueError:
        return text.split()


def _level_argv(flds: Sequence[Field], values: Dict[str, Any], errors: List[str], where: str) -> List[str]:
    pos: List[str] = []
    opt: List[str] = []
    for f in flds:
        v = values.get(f.dest)
        name = f'{where}{f.label}'
        if f.kind == 'flag':                           # the checkbox means "pass this option"
            if v and f.option:
                opt.append(f.option)
            continue
        if f.kind == 'count':
            try:
                n = int(v or 0)
            except (TypeError, ValueError):
                errors.append(f'{name}: a whole number')
                continue
            opt += [f.option] * max(0, n)
            continue
        text = '' if v is None else str(v).strip()
        if not text:
            if f.required:
                errors.append(f'{name} is required')
            continue
        if f.kind == 'int':
            try:
                int(text, 0)
            except ValueError:
                errors.append(f'{name}: {text!r} is not a whole number')
                continue
        elif f.kind == 'float':
            try:
                float(text)
            except ValueError:
                errors.append(f'{name}: {text!r} is not a number')
                continue
        elif f.kind == 'choice' and f.choices and text not in [str(c) for c in f.choices]:
            errors.append(f'{name}: choose one of {", ".join(map(str, f.choices))}')
            continue
        if f.kind == 'list':
            toks = _tokens(text)
            if f.positional:
                pos += toks
            elif f.action in ('Append', 'Extend') and f.nargs in (None, '?'):
                for t in toks:
                    opt += [f.option, t]
            else:
                opt += [f.option] + toks
            continue
        if f.positional:
            pos.append(text)
        else:
            opt += [f.option, text]
    return pos + opt


def build_argv(spec: dict, values: Dict[str, Any], sub: Optional[str] = None,
               sub_values: Optional[Dict[str, Any]] = None) -> Tuple[List[str], List[str]]:
    """(argv, errors) for a spec, the top-level values, and an optional subcommand."""
    errors: List[str] = []
    argv = _level_argv(fields(spec), values, errors, '')
    subs = subcommands(spec)
    if subs:
        req = (spec.get('subcommands') or {}).get('required')
        if sub:
            if sub not in subs:
                errors.append(f'unknown subcommand {sub!r}')
            else:
                argv.append(sub)
                argv += _level_argv(fields(subs[sub]), sub_values or {}, errors, f'{sub} ')
        elif req:
            errors.append('choose a subcommand')
    return argv, errors


def output_paths(spec: dict, values: Dict[str, Any], sub: Optional[str] = None,
                 sub_values: Optional[Dict[str, Any]] = None) -> List[str]:
    """Paths the run writes (save / output-folder fields that have a value)."""
    out = []
    levels = [(fields(spec), values)]
    if sub and sub in subcommands(spec):
        levels.append((fields(subcommands(spec)[sub]), sub_values or {}))
    for flds, vals in levels:
        for f in flds:
            v = vals.get(f.dest)
            if isinstance(v, str) and v.strip() and (f.path == 'save' or f.dest in ('out_dir', 'out')):
                out.append(v.strip())
    return out

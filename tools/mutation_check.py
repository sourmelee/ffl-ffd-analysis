#!/usr/bin/env python3
"""Mutation test of the battle reference models against ARM vectors.

The oracle proves "model == machine code" on the inputs it drew; this tool asks
the converse question — *would the vectors notice if the model were wrong?*  It
parses one model module, applies one small mutation at a time (comparison
operator swapped, integer constant +1, ``and``↔``or``, ``+``↔``-``, ``&``↔``|``,
``<<``↔``>>``, an ``if`` condition negated), executes the mutant in place of the module and
replays a vector corpus through ``ffd.battle.vectors.replay``.  A mutant that
every vector still accepts has *survived*: either the mutation is equivalent
(dead code, a clamp that never binds) or the generator misses a behaviour.

    # corpus: N vectors per case straight from the ARM (needs FFD_LIBJNIPROXY)
    python tools/mutation_check.py corpus --cases dead,revive,... --n 300 --out /tmp/vec.json
    # mutate: every function of a module, replaying the corpus
    python tools/mutation_check.py run --module ffd.battle.death --corpus /tmp/vec.json
    # whole-action corpus (tools/action_oracle.py scenario kinds) for the action layer
    python tools/mutation_check.py corpus --action-kinds cmd,magic,escape --n 60 --out /tmp/act.json
    python tools/mutation_check.py run --module ffd.battle.escape --corpus /tmp/act.json
    # any exported fixture whose package has a replay(vec) -> (ok, got), e.g. the map chips
    python tools/mutation_check.py run --module ffd.field.chips \
        --corpus tests/fixtures/field_chips_vectors.json --replay ffd.field.chip_vectors
    # field-effect lifecycle (tools/effect_oracle.py scenarios, incl. original-NULL cases)
    python tools/mutation_check.py corpus --effect-n 400 --out /tmp/fx.json
    python tools/mutation_check.py run --module ffd.effects.lifecycle --corpus /tmp/fx.json
    # effect layer evaluation + draw (tools/effect_oracle.py keyframe scenarios)
    python tools/mutation_check.py corpus --keyframe-n 200 --out /tmp/kf.json
    python tools/mutation_check.py run --module ffd.effects.keyframe --corpus /tmp/kf.json

Survivors are listed with their line so they can be judged by hand.  Nothing
from the binary is stored; the corpus is regenerated locally.
"""

from __future__ import annotations

import argparse
import ast
import copy
import importlib
import inspect
import json
import os
import signal
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

CMP_SWAP = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt,
            ast.Eq: ast.NotEq, ast.NotEq: ast.Eq}
BIN_SWAP = {ast.Add: ast.Sub, ast.Sub: ast.Add, ast.BitAnd: ast.BitOr, ast.BitOr: ast.BitAnd,
            ast.RShift: ast.LShift, ast.LShift: ast.RShift}


def mutation_sites(tree):
    """Yield (node_path, description) for every mutable node."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and type(node.ops[0]) in CMP_SWAP:
            yield node, 'cmp', f'{type(node.ops[0]).__name__}->{CMP_SWAP[type(node.ops[0])].__name__}'
        elif isinstance(node, ast.BinOp) and type(node.op) in BIN_SWAP:
            yield node, 'bin', f'{type(node.op).__name__}->{BIN_SWAP[type(node.op)].__name__}'
        elif isinstance(node, ast.BoolOp):
            yield node, 'bool', 'and<->or'
        elif isinstance(node, ast.Constant) and type(node.value) is int and not isinstance(node.value, bool):
            yield node, 'const', f'{node.value}->{node.value + 1}'
        elif isinstance(node, ast.If):
            yield node, 'if', 'negate condition'


def apply(tree, idx):
    t = copy.deepcopy(tree)
    for i, (node, kind, _d) in enumerate(mutation_sites(t)):
        if i != idx:
            continue
        if kind == 'cmp':
            node.ops[0] = CMP_SWAP[type(node.ops[0])]()
        elif kind == 'bin':
            node.op = BIN_SWAP[type(node.op)]()
        elif kind == 'bool':
            node.op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
        elif kind == 'const':
            node.value = node.value + 1
        elif kind == 'if':
            node.test = ast.UnaryOp(op=ast.Not(), operand=node.test)
        return t, node.lineno
    raise IndexError(idx)


def in_functions(tree, names):
    spans = []
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef) and (not names or n.name in names):
            spans.append((n.lineno, n.end_lineno))
    return spans


def cmd_corpus(args):
    import random
    import battle_oracle as B
    r = random.Random(args.seed)
    out = []
    if args.effect_n:
        import effect_oracle as EO
        oe = EO.EffectOracle(os.environ.get('FFD_LIBJNIPROXY', B.DEFAULT_SO))
        for _ in range(args.effect_n):
            ok, probs, vec = EO.run_case(oe, r)
            if not ok:
                raise SystemExit(f'model disagrees with ARM on an effect case: {probs[:3]}')
            out.append(vec)
    if args.keyframe_n:
        import effect_oracle as EO
        from ffd.effects import keyframe as K
        so = os.environ.get('FFD_LIBJNIPROXY', B.DEFAULT_SO)
        oe = EO.EffectOracle(so)
        with open(so, 'rb') as fh:
            sine = K.SineTable.from_so(fh.read())
        while sum(v['case'] == 'effect_keyframe' for v in out) < args.keyframe_n:
            ok, probs, vec = EO.run_kf_case(oe, r, sine)
            if ok is None:
                continue
            if not ok:
                raise SystemExit(f'model disagrees with ARM on a keyframe case: {probs[:3]}')
            out.append(vec)
    o = B.BattleOracle(os.environ.get('FFD_LIBJNIPROXY', B.DEFAULT_SO)) if (args.action_kinds or args.cases) else None
    if args.action_kinds:
        import action_oracle as AO
        for kind in args.action_kinds.split(','):
            for _ in range(args.n):
                ok, probs, vec = AO.run_case(o, r, kind)
                if not ok:
                    raise SystemExit(f'model disagrees with ARM on {kind}: {probs[:3]}')
                out.append(vec)
    for name in filter(None, args.cases.split(',')):
        for _ in range(args.n):
            ok, probs, vec = B.run_case(o, name, r)
            if not ok:
                raise SystemExit(f'model disagrees with ARM on {name}: {probs}')
            out.append(vec)
    with open(args.out, 'w') as fh:
        json.dump(out, fh, separators=(',', ':'))
    print(f'wrote {len(out)} vectors to {args.out}')


class _Timeout(Exception):
    pass


def _on_alarm(_sig, _frame):
    raise _Timeout()


_SINE = []


def _sine():
    if not _SINE:
        from ffd.effects import keyframe as K
        with open(os.environ.get('FFD_LIBJNIPROXY', os.path.join(os.path.dirname(os.path.dirname(HERE)), 'Android',
                                 'FF DIMENSIONS', 'lib', 'arm64-v8a', 'libjniproxy.so')), 'rb') as fh:
            _SINE.append(K.SineTable.from_so(fh.read()))
    return _SINE[0]


def cmd_run(args):
    from ffd.battle import vectors as V
    signal.signal(signal.SIGALRM, _on_alarm)
    with open(args.corpus) as fh:
        corpus = json.load(fh)
    if isinstance(corpus, dict):                # an exported fixture
        corpus = corpus.get('vectors') or corpus.get('cases')
    replay = importlib.import_module(args.replay).replay if args.replay else None
    takes_sine = replay is not None and 'sine' in inspect.signature(replay).parameters
    case_of = lambda v: v.get('case') or v.get('family')          # noqa: E731  (Mobile fixtures: family)
    if args.cases:
        keep = set(args.cases.split(','))
        corpus = [v for v in corpus if case_of(v) in keep]
    by_case = {}
    for v in corpus:                        # interleave cases: a mutant dies on its first bad vector
        by_case.setdefault(v.get('kind') or case_of(v), []).append(v)
    corpus = [v for group in zip(*by_case.values()) for v in group] + \
        [v for g in by_case.values() for v in g[min(map(len, by_case.values())):]]
    def check(vec):
        signal.alarm(args.timeout)                  # a mutant can loop forever
        try:
            if case_of(vec) == 'effect_lifecycle':
                import effect_oracle as EO
                ok, _p = EO.replay(vec)
            elif case_of(vec) == 'effect_keyframe':
                import effect_oracle as EO
                ok, _p = EO.replay_kf(vec, _sine())
            elif replay is not None:
                ok, _p = replay(vec, _sine()) if takes_sine else replay(vec)
            else:
                ok, _p = (V.replay_action if case_of(vec) == 'action' else V.replay)(vec)
        except Exception:
            ok = False
        finally:
            signal.alarm(0)
        return ok

    mod = importlib.import_module(args.module)
    bad = sum(1 for vec in corpus if not check(vec))  # the unmutated module must pass, or every
    if bad:                                          # mutant would look killed
        print(f'{args.module}: {bad} of {len(corpus)} vectors fail before mutating '
              f'(a missing FFD_LIBJNIPROXY for the sine table?); nothing run')
        return 2
    src_path = mod.__file__
    src = open(src_path).read()
    tree = ast.parse(src)
    spans = in_functions(tree, set(args.functions.split(',')) if args.functions else set())
    sites = list(mutation_sites(tree))
    killed = survived = 0
    survivors = []
    for idx, (node, kind, desc) in enumerate(sites):
        line = getattr(node, 'lineno', 0)
        if not any(a <= line <= b for a, b in spans):
            continue
        mt, line = apply(tree, idx)
        code = compile(ast.fix_missing_locations(mt), src_path, 'exec')
        saved = dict(mod.__dict__)
        try:
            exec(code, mod.__dict__)
            dead = not all(check(vec) for vec in corpus)
        finally:
            mod.__dict__.clear()
            mod.__dict__.update(saved)
        if dead:
            killed += 1
        else:
            survived += 1
            survivors.append((line, kind, desc, src.splitlines()[line - 1].strip()))
    total = killed + survived
    print(f'{args.module}: {total} mutants, {killed} killed, {survived} survived '
          f'({100.0 * killed / max(1, total):.1f} % score)')
    for line, kind, desc, text in survivors:
        print(f'  survived L{line} {kind} {desc}: {text[:90]}')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('corpus')
    p.add_argument('--cases', default='')
    p.add_argument('--action-kinds', default='', help='tools/action_oracle.py scenario kinds')
    p.add_argument('--effect-n', type=int, default=0, help='tools/effect_oracle.py lifecycle scenarios')
    p.add_argument('--keyframe-n', type=int, default=0, help='tools/effect_oracle.py keyframe/draw scenarios')
    p.add_argument('--n', type=int, default=300)
    p.add_argument('--seed', type=int, default=7)
    p.add_argument('--out', required=True)
    p = sub.add_parser('run')
    p.add_argument('--module', required=True)
    p.add_argument('--functions', default='')
    p.add_argument('--cases', default='', help='replay only these cases')
    p.add_argument('--corpus', required=True)
    p.add_argument('--replay', default='', help='module whose replay(vec) checks one vector')
    p.add_argument('--timeout', type=int, default=3, help='seconds one vector may take (a mutant can loop)')
    args = ap.parse_args(argv)
    return {'corpus': cmd_corpus, 'run': cmd_run}[args.cmd](args) or 0


if __name__ == '__main__':
    sys.exit(main())

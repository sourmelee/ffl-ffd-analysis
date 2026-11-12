#!/usr/bin/env python3
"""Inspect and edit FFSeraph native saves (*.ffsave). Not for the original save.bin
(use tools/save_edit.py). Writes are non-destructive: -o OUT, or --in-place
which keeps OUT.bak first. Every edit is validated (ffd/formats/ffseraph_save.py).

  ffsave_edit.py info  FILE
  ffsave_edit.py dump  FILE              canonical lines (= FFSeraph tools/ffsave_dump)
  ffsave_edit.py json  FILE [-o OUT.json]
  ffsave_edit.py apply FILE PATCH.json (-o OUT | --in-place)
  ffsave_edit.py set   FILE path=value ... (-o OUT | --in-place)
     paths: gil.wallets.0=500  members.0.fields.hp=80  bags.counts.0.1=12  bank.flags1.0.3=128
"""
import argparse
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from ffd.formats import ffseraph_save as F  # noqa: E402


def _set(d, path, value):
    keys = [int(k) if k.lstrip('-').isdigit() else k for k in path.split('.')]
    if keys[0] == 'members':        # members.<id>... addresses a member by id
        node = next(m for m in d['members'] if m['id'] == keys[1])
        rest = keys[2:]
    else:
        node, rest = d, keys
    for k in rest[:-1]:
        node = node[k]
    node[rest[-1]] = value


def _write(f, args):
    if args.in_place:
        shutil.copyfile(args.file, args.file + '.bak')
        f.save(args.file)
        print(f'wrote {args.file} (backup {args.file}.bak)')
    elif args.output:
        f.save(args.output)
        print(f'wrote {args.output}')
    else:
        sys.exit('choose -o OUT or --in-place')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('command', choices=('info', 'dump', 'json', 'apply', 'set'))
    ap.add_argument('file')
    ap.add_argument('rest', nargs='*')
    ap.add_argument('-o', '--output')
    ap.add_argument('--in-place', action='store_true')
    args = ap.parse_args(argv)
    try:
        f = F.NativeSaveFile.load(args.file)
        if args.command == 'info':
            print(f.summary(0))
        elif args.command == 'dump':
            print('\n'.join(F.dump_lines(F.decode(f.data))))
        elif args.command == 'json':
            text = json.dumps(f.decode(0), ensure_ascii=False, indent=1)
            if args.output:
                with open(args.output, 'w', encoding='utf-8') as fh:
                    fh.write(text)
            else:
                print(text)
        else:
            d = f.decode(0)
            if args.command == 'apply':
                with open(args.rest[0], encoding='utf-8') as fh:
                    d = json.load(fh)
            else:
                for item in args.rest:
                    path, _, value = item.partition('=')
                    try:
                        value = json.loads(value)
                    except json.JSONDecodeError:
                        pass
                    _set(d, path, value)
            f.encode(0, d)
            _write(f, args)
    except (OSError, F.FFSeraphSaveError, KeyError, StopIteration, IndexError) as e:
        sys.exit(f'error: {e}')


if __name__ == '__main__':
    main()

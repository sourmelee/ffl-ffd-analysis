#!/usr/bin/env python3
"""Inspect and edit FFSeraph native saves (*.ffsave). Not for the original save.bin
(use tools/save_edit.py). Writes are non-destructive: -o OUT, or --in-place
which keeps OUT.bak first. Every edit is validated (ffd/formats/ffseraph_save.py).

  ffsave_edit.py info  FILE
  ffsave_edit.py dump  FILE              canonical lines (= FFSeraph tools/ffsave_dump)
  ffsave_edit.py json  FILE [-o OUT.json]
  ffsave_edit.py check-data FILE EXTRACTED_GAME_DATA_DIR
  ffsave_edit.py restore-party FILE (-o OUT | --in-place)
  ffsave_edit.py apply FILE EDITED.json (-o OUT | --in-place)
  ffsave_edit.py set   FILE path=value ... (-o OUT | --in-place)
     paths: gil.wallets.0=500  members.0.fields.hp=80  bags.counts.0.1=12  bank.flags1.0.3=128
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from ffd.formats import ffseraph_save as F  # noqa: E402
from ffd.formats import save_edit as E  # noqa: E402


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


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('command', choices=('info', 'dump', 'json', 'apply', 'set', 'check-data', 'restore-party'))
    ap.add_argument('file')
    ap.add_argument('rest', nargs='*')
    target = ap.add_mutually_exclusive_group()
    target.add_argument('-o', '--output')
    target.add_argument('--in-place', action='store_true')
    args = ap.parse_intermixed_args(argv)
    command = args.command
    writes = command in ('apply', 'set', 'restore-party')
    if writes and not (args.output or args.in_place):
        ap.error('choose -o OUT or --in-place')
    if not writes and (args.in_place or (args.output and command != 'json')):
        ap.error('this command does not support the selected output option')
    if command in ('apply', 'check-data') and len(args.rest) != 1:
        ap.error(f'{command} requires one additional path')
    if command == 'set' and (not args.rest or any('=' not in item for item in args.rest)):
        ap.error('set requires one or more path=value arguments')
    if command not in ('apply', 'check-data', 'set') and args.rest:
        ap.error(f'{command} takes no additional arguments')
    try:
        if args.output and E.same_file(args.file, args.output):
            raise E.SaveEditError('Choose a different output path. Use --in-place to update a save with a backup.')
        f = F.NativeSaveFile.load(args.file)
        original = f.data
        if command == 'info':
            print(f.summary(0))
        elif command == 'dump':
            print('\n'.join(F.dump_lines(F.decode(f.data))))
        elif command == 'check-data':
            expected = F.decode(f.data)['meta']['game_data']
            actual = F.replay_data_fingerprint(args.rest[0])
            print(f'Expected {expected:016x}; found {actual:016x}')
            print('Game data matches.' if expected == actual else 'Game data differs.')
            return int(expected != actual)
        elif command == 'json':
            text = json.dumps(f.decode(0), ensure_ascii=False, indent=1)
            if args.output:
                E.write_edited_file(args.output, text.encode('utf-8'))
            else:
                print(text)
        else:
            if command == 'restore-party':
                f.restore_active_party()
            elif command == 'apply':
                with open(args.rest[0], encoding='utf-8') as fh:
                    f.encode(0, json.load(fh))
            else:
                d = f.decode(0)
                for item in args.rest:
                    path, _, value = item.partition('=')
                    try:
                        value = json.loads(value)
                    except json.JSONDecodeError:
                        pass
                    _set(d, path, value)
                f.encode(0, d)
            path = args.file if args.in_place else args.output
            backup = E.write_edited_file(path, f.data, original=original if args.in_place else None)
            if args.in_place and backup is None:
                print(f'unchanged {path}')
            else:
                print(f'wrote {path}' + (f' (backup {backup})' if backup else ''))
    except (OSError, ValueError, TypeError, KeyError, StopIteration, IndexError) as e:
        sys.exit(f'error: {e}')


if __name__ == '__main__':
    sys.exit(main())

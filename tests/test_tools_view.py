"""The workbench's command-line tool support (``ffd.tools_view``): the catalog covers every
CLI tool, every tool's options can be read without running it (and without Unicorn), form
values become the argv argparse expects, requirements and the environment are right, the
background runner streams and stops, and the OBB pack read-back catches a difference.

GUI-free: runs where tkinter is missing.  The retail tier needs the user's proper OBB folder
(``Android/proper_obb`` or ``$FFD_PROPER_OBB``) and skips without it."""
import argparse
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.path.dirname(HERE)
sys.path.insert(0, PY)

from ffd.tools_view import catalog as C  # noqa: E402
from ffd.tools_view import deps as D  # noqa: E402
from ffd.tools_view import forms as F  # noqa: E402
from ffd.tools_view import introspect as I  # noqa: E402
from ffd.tools_view import runner as R  # noqa: E402
from ffd.tools_view.checks import manifest_summary, tool_module, verify_pack  # noqa: E402
from ffd.tools_view.settings import PY_DIR, Settings, python_exe  # noqa: E402

OBB = os.environ.get("FFD_PROPER_OBB") or os.path.join(os.path.dirname(PY), "Android", "proper_obb")

ARM_ORACLES = ['ability', 'action', 'anm', 'battle', 'bsc', 'btlmenu', 'charadraw', 'chip',
               'command',
               'draworder', 'effect', 'event', 'field', 'fieldview', 'gl', 'handover', 'help', 'job',
               'mapdraw',
               'menu',
               'player_model',
               'presentation', 'save', 'shop', 'text', 'texture', 'use']
IN_SCOPE = ([f'tools/{n}_oracle.py' for n in ARM_ORACLES]
            + ['tools/mobile_oracle.py', 'tools/mobile_screen_oracle.py', 'tools/mutation_check.py',
               'tools/boot_data_analyze.py',
               'tools/bsc_disasm.py', 'tools/job_progression.py', 'tools/battle_census.py',
               'ffd.shops.parser', 'ffd.animation.sheet_anim', 'ffd_obb_extractor.py',
               'toolkit:bake-ffsmith', 'toolkit:pack-obb'])


class TestCatalog(unittest.TestCase):
    def setUp(self):
        self.tools = C.discover()
        self.keys = {t.key for t in self.tools}

    def test_every_in_scope_tool_is_listed(self):
        self.assertEqual(set(IN_SCOPE) - self.keys, set())

    def test_every_runnable_tools_script_is_listed_or_excluded(self):
        for fn in os.listdir(os.path.join(PY, 'tools')):
            stem, ext = os.path.splitext(fn)
            if ext != '.py' or stem in C.EXCLUDED:
                continue
            with open(os.path.join(PY, 'tools', fn), encoding='utf-8') as fh:
                runnable = '__main__' in fh.read()
            if runnable:
                self.assertIn(f'tools/{fn}', self.keys, fn)

    def test_groups_and_requirements(self):
        for t in self.tools:
            self.assertIn(t.group, C.GROUPS, t.key)
            for d in t.deps + tuple(x for v in t.sub_deps.values() for x in v):
                self.assertIn(d, D.DEPS, t.key)
            self.assertTrue(t.available(), t.key)
        arm = [t for t in self.tools if t.group == 'Oracles (ARM)']
        self.assertEqual(len(arm), len(ARM_ORACLES))
        self.assertTrue(all(t.deps == D.ARM for t in arm))
        mc = C.by_key(self.tools)['tools/mutation_check.py']
        self.assertEqual(mc.deps_for('run'), ())
        self.assertEqual(mc.deps_for('corpus'), D.ARM)

    def test_discovery_of_a_new_tool(self):
        with tempfile.TemporaryDirectory() as td:
            with open(os.path.join(td, 'new_oracle.py'), 'w', encoding='utf-8') as fh:
                fh.write('"""new_oracle.py — a fresh one."""\nimport arm_harness\n'
                         "if __name__ == '__main__':\n    pass\n")
            with open(os.path.join(td, 'helper.py'), 'w', encoding='utf-8') as fh:
                fh.write('X = 1\n')
            extra = [t for t in C.discover(td) if t.group == 'Other tools']
        self.assertEqual([t.key for t in extra], ['tools/new_oracle.py'])
        self.assertEqual(extra[0].deps, D.ARM)
        self.assertEqual(extra[0].summary, 'a fresh one.')

    def test_command(self):
        t = C.by_key(C.TOOLS)['toolkit:bake-ffsmith']
        cmd = t.command(['out', '--limit', '1'], python='py')
        self.assertEqual(cmd, ['py', '-u', str(PY_DIR / 'ffd_toolkit.py'), '--bake-ffsmith', 'out', '--limit', '1'])
        m = C.by_key(C.TOOLS)['ffd.shops.parser'].command(['--obb', 'x'], python='py')
        self.assertEqual(m, ['py', '-u', '-m', 'ffd.shops.parser', '--obb', 'x'])


class TestIntrospect(unittest.TestCase):
    def test_every_tool_describes_itself(self):
        """Read in a child process with Unicorn / pyelftools stubbed when missing."""
        env = Settings().env()
        for t in C.discover():
            if t.spec is not None:
                continue
            spec = R.describe(t.target, env=env)
            self.assertNotIn('error', spec, t.key)
            self.assertTrue(spec.get('actions') or spec.get('subcommands'), t.key)

    def test_parser_spec_round_trip(self):
        """Form values built from the spec parse back to the same namespace."""
        p = argparse.ArgumentParser(description='d')
        p.add_argument('src')
        p.add_argument('--n', type=int, default=3)
        p.add_argument('--flag', action='store_true')
        p.add_argument('--id', type=int, action='append')
        p.add_argument('--kind', choices=('a', 'b'), default='a')
        p.add_argument('-v', '--verbose', action='count', default=0)
        sub = p.add_subparsers(dest='cmd', required=True)
        s1 = sub.add_parser('diff', help='compare')
        s1.add_argument('--families', nargs='+')
        s1.add_argument('--out', required=True)
        spec = I.parser_spec(p)
        self.assertEqual(set(F.subcommands(spec)), {'diff'})
        self.assertEqual(F.subcommands(spec)['diff']['help'], 'compare')
        argv, errors = F.build_argv(spec, {'src': 'my file.dat', 'n': '7', 'flag': True, 'id': '1 2',
                                           'kind': 'b', 'verbose': '2'},
                                    'diff', {'families': 'x y', 'out': 'o.json'})
        self.assertEqual(errors, [])
        ns = p.parse_args(argv)
        self.assertEqual((ns.src, ns.n, ns.flag, ns.id, ns.kind, ns.verbose, ns.cmd, ns.families, ns.out),
                         ('my file.dat', 7, True, [1, 2], 'b', 2, 'diff', ['x', 'y'], 'o.json'))
        argv, errors = F.build_argv(spec, {'src': 's'}, 'diff', {})
        self.assertEqual(p.parse_args(argv + ['--out', 'z']).n, 3)       # empty field = tool default
        self.assertEqual(errors, ['diff --out is required'])

    def test_validation(self):
        spec = {'actions': [I_act('n', ['--n'], type='int'), I_act('k', ['--k'], choices=['a']),
                            I_act('p', [], required=True)]}
        _argv, errors = F.build_argv(spec, {'n': 'x', 'k': 'b', 'p': ''})
        self.assertEqual(len(errors), 3)
        argv, errors = F.build_argv({'actions': spec['actions'], 'subcommands':
                                     {'dest': 'c', 'required': True, 'choices': {'go': {'actions': []}}}},
                                    {'n': '0x10', 'p': 'P'})
        self.assertEqual(errors, ['choose a subcommand'])
        self.assertEqual(argv, ['P', '--n', '0x10'])

    def test_manual_specs_put_positionals_first(self):
        argv, errors = F.build_argv(C.BAKE_SPEC, {'out_dir': 'B', 'proper': 'P', 'limit': '2', 'only': ''})
        self.assertEqual((argv, errors), (['B', '--proper', 'P', '--limit', '2'], []))
        argv, errors = F.build_argv(C.PACK_SPEC, {'in_folder': 'in', 'out_obb': 'x.obb'})
        self.assertEqual(argv, ['in', 'x.obb'])
        self.assertEqual(F.output_paths(C.PACK_SPEC, {'in_folder': 'in', 'out_obb': 'x.obb'}), ['x.obb'])

    def test_path_hints(self):
        paths = {'boot': '/d/boot_data.dat', 'efc': '/d/btlefc_sp.dat', 'msd': '/d/sm.msd',
                 'proper_obb': '/d'}
        get = paths.get
        f = lambda **kw: F.to_field(I_act(**kw))  # noqa: E731
        boot_req = f(dest='boot', options=['--boot'], required=True)
        efc_opt = f(dest='efc', options=['--efc'])
        boot_bare = f(dest='boot', options=['--boot'], default='boot_data.dat')
        boot_full = f(dest='boot', options=['--boot'], default='/x/boot_data.dat')
        msd = f(dest='msd', options=['--msd'])
        obb_dir = f(dest='obb', options=['--obb'], help='extracted OBB directory')
        self.assertEqual(F.hint_value(boot_req, get, eager=False), '/d/boot_data.dat')
        self.assertEqual(F.hint_value(efc_opt, get, eager=False), '')    # would switch an oracle to retail
        self.assertEqual(F.hint_value(efc_opt, get, eager=True), '/d/btlefc_sp.dat')
        self.assertEqual(F.hint_value(boot_bare, get, eager=False), '/d/boot_data.dat')
        self.assertEqual(F.hint_value(boot_full, get), '')
        self.assertEqual(F.hint_value(msd, get, eager=False), '/d/sm.msd')
        self.assertEqual(obb_dir.path, 'dir')
        self.assertEqual(F.hint_value(obb_dir, get), '/d')


def I_act(dest, options=(), **kw):
    return C._act(dest, options, **kw)


class TestDepsAndSettings(unittest.TestCase):
    def test_package_checks_follow_importlib(self):
        import importlib.util
        for key in ('unicorn', 'pyelftools', 'numpy'):
            ok, _ = D.status(key, Settings())
            self.assertEqual(ok, importlib.util.find_spec(D.DEPS[key].module) is not None, key)
        self.assertEqual(D.pip_command(['unicorn', 'pyelftools'])[1:], ['-m', 'pip', 'install', 'unicorn', 'pyelftools'])
        res = [(D.DEPS['unicorn'], False, ''), (D.DEPS['so'], False, ''), (D.DEPS['numpy'], True, '')]
        self.assertEqual(D.missing_packages(res), ['unicorn'])

    def test_file_requirements_and_env(self):
        with tempfile.TemporaryDirectory() as td:
            so = os.path.join(td, 'libjniproxy.so')
            open(so, 'wb').close()
            for n in ('boot_data.dat', 'bsc.dat'):
                open(os.path.join(td, n), 'wb').close()
            s = Settings({'so': so, 'proper_obb': td, 'java': os.path.join(td, 'nojava')})
            self.assertEqual(D.status('so', s), (True, so))
            self.assertTrue(D.status('proper_obb', s)[0])
            self.assertFalse(D.status('java', s)[0])
            self.assertEqual(s.path('boot'), os.path.join(td, 'boot_data.dat'))
            self.assertEqual(s.path('form'), '')
            env = s.env({'PATH': '/bin'})
            self.assertEqual(env['FFD_LIBJNIPROXY'], so)
            self.assertEqual(env['FFD_PROPER_OBB'], td)
            self.assertEqual(env['FFD_BOOT'], os.path.join(td, 'boot_data.dat'))
            self.assertEqual(env['FFD_BSC'], os.path.join(td, 'bsc.dat'))
            self.assertNotIn('FFD_FORM', env)
            self.assertEqual(env['PYTHONPATH'].split(os.pathsep)[0], str(PY_DIR))
            self.assertEqual(env['PYTHONUNBUFFERED'], '1')

    def test_remembered_values(self):
        s = Settings()
        self.assertEqual(s.remembered('x'), {})
        s.remember('x', {'top': {'n': '3'}})
        self.assertEqual(s.remembered('x')['top'], {'n': '3'})


class TestRunner(unittest.TestCase):
    def test_streams_merged_output(self):
        p = R.ToolProcess([python_exe(), '-u', '-c',
                           "import sys; print('one'); print('two', file=sys.stderr); print('ü')"]).start()
        p.wait(30)
        lines = p.lines()
        self.assertEqual(sorted(lines), sorted(['one', 'two', 'ü']))
        self.assertEqual(p.returncode, 0)
        self.assertFalse(p.running)

    def test_stop(self):
        p = R.ToolProcess([python_exe(), '-u', '-c', "import time; print('up'); time.sleep(60)"]).start()
        t0 = time.monotonic()
        while 'up' not in p.lines() and time.monotonic() - t0 < 20:
            time.sleep(0.05)
        p.stop()
        p.wait(20)
        p.lines()
        self.assertTrue(p.stopped)
        self.assertIsNotNone(p.returncode)
        self.assertLess(time.monotonic() - t0, 30)


class TestPackAndBake(unittest.TestCase):
    def test_pack_read_back(self):
        from ffd.containers.obb import folder_to_obb
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, 'src')
            os.makedirs(os.path.join(src, 'sub'))
            for n, b in (('a.dat', b'abc'), ('sub/b.dat', b'\x00\x01' * 50), ('e.txt', b'')):
                with open(os.path.join(src, n), 'wb') as fh:
                    fh.write(b)
            out = os.path.join(td, 'x.obb')
            folder_to_obb(src, out)
            self.assertEqual(verify_pack(src, out), (3, []))
            with open(os.path.join(src, 'a.dat'), 'wb') as fh:
                fh.write(b'abd')
            n, problems = verify_pack(src, out)
            self.assertEqual(problems, ['different bytes: a.dat'])

    def test_extractor_cli(self):
        """``ffd_obb_extractor.py`` (and ``ffd.containers.obb.main``) run again."""
        from ffd.containers.obb import folder_to_obb
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, 'src')
            os.makedirs(src)
            with open(os.path.join(src, 'a.dat'), 'wb') as fh:
                fh.write(b'xyz')
            folder_to_obb(src, os.path.join(td, 'x.obb'))
            t = C.by_key(C.TOOLS)['ffd_obb_extractor.py']
            r = R.run_sync(t.command([os.path.join(td, 'x.obb'), '--mode', 'raw', '--out', os.path.join(td, 'e')]),
                           env=Settings().env(), timeout=120)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            with open(os.path.join(td, 'e', 'a.dat'), 'rb') as fh:
                self.assertEqual(fh.read(), b'xyz')

    def test_manifest_summary(self):
        rows = dict(manifest_summary({'version': 3, 'maps': [1, 2], 'battle_effects': {'effects': 7, 'items': 1},
                                      'text': {'font': True, 'msgs': 'x'}}))
        self.assertEqual(rows['version'], '3')
        self.assertEqual(rows['maps'], '2 entries')
        self.assertEqual(rows['battle_effects'], 'effects=7, items=1')
        self.assertIn('"font": true', rows['text'])


class TestViewsImport(unittest.TestCase):
    def test_views_are_wired(self):
        """The views import without a display (tkinter stubs) and are in the sidebar."""
        from ffd.gui_core.app import FFDApp
        from ffd.tools_view.tab import ToolRunnerTab
        from ffd.tools_view.pipeline_tabs import FFSmithBakeTab, ObbToolsTab
        from ffd.tools_view.analysis_tabs import BootDataTab, JobTablesTab, BscChecksTab, BattleCensusTab
        nav = dict(FFDApp.NAV)
        self.assertEqual(nav['Tools'], [ToolRunnerTab, FFSmithBakeTab, ObbToolsTab])
        for cls in (BootDataTab, JobTablesTab, BscChecksTab, BattleCensusTab):
            self.assertIn(cls, nav['Analysis'])
        for cls in nav['Tools'] + [BootDataTab, JobTablesTab, BscChecksTab, BattleCensusTab]:
            self.assertTrue(getattr(cls, 'WANTS_APP', False), cls)

    def test_census_sections_match_the_tool(self):
        from ffd.tools_view.analysis_tabs import BattleCensusTab
        self.assertEqual(list(tool_module('battle_census').SECTIONS), [k for k, _ in BattleCensusTab.SECTIONS])


@unittest.skipUnless(os.path.isfile(os.path.join(OBB, 'boot_data.dat')), 'needs the proper OBB folder')
class TestRetail(unittest.TestCase):
    def test_job_tables_and_bsc_checks(self):
        jp = tool_module('job_progression')
        with open(os.path.join(OBB, 'boot_data.dat'), 'rb') as fh:
            jobs, defs, cmds, magic = jp.load(fh.read())
        data = jp.json_data(jobs, jp.Names(None))
        self.assertEqual(len(data['jobs']), 33)
        self.assertTrue(all(len(j['learn']) == 20 for j in data['jobs']))
        self.assertTrue(all(ok for _, ok, _ in jp.validate(jobs, defs, cmds, magic)))
        from ffd.bsc import parse_bsc
        with open(os.path.join(OBB, 'bsc.dat'), 'rb') as fh:
            res = tool_module('bsc_disasm').validate(parse_bsc(fh.read()))
        self.assertTrue(all(ok for _, ok, _ in res), res)

    def test_boot_toc(self):
        from ffd.boot.sections import parse_boot_toc
        with open(os.path.join(OBB, 'boot_data.dat'), 'rb') as fh:
            sections, endian = parse_boot_toc(fh.read())
        self.assertEqual((len(sections), endian), (16, 'le'))


if __name__ == '__main__':
    unittest.main()

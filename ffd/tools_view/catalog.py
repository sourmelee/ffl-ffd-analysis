"""Every command-line tool the workbench can run, grouped, with what each one needs.

The curated entries below give a title, a one-line summary and the requirements; the options
themselves are read from the tool (``introspect``), so a new option shows up in the form
without touching this file.  Any other ``tools/*.py`` with a ``__main__`` block is picked up
by ``discover`` and listed under *Other tools*, its requirements guessed from its imports.

Left out on purpose: library modules (``arm_harness``, ``ai_gen``), the two maintenance
one-shots (``regenerate_cpk_to_mc``, ``seed_mc_overrides_from_engine``) and the tools that
already have a view of their own (``ports`` → Ports, ``save_edit`` → Save Editor).
"""
from __future__ import annotations

import ast
import os
import shlex
import subprocess
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from .deps import ARM, JVM
from .settings import PY_DIR, python_exe

GROUPS = ('Bake & packaging', 'Analyzers', 'Oracles (ARM)', 'Oracle (Mobile JVM)', 'Verification',
          'Other tools')

EXCLUDED = {'arm_harness', 'ai_gen', 'regenerate_cpk_to_mc', 'seed_mc_overrides_from_engine',
            'ports', 'save_edit'}


@dataclass
class Tool:
    key: str                                   # stable id (also the settings key)
    title: str
    group: str
    summary: str
    target: str                                # script path under Python/, or a module name
    module: bool = False                       # run as ``python -m target``
    deps: Tuple[str, ...] = ()
    sub_deps: Dict[str, Tuple[str, ...]] = field(default_factory=dict)
    spec: Optional[dict] = None                # hand-written spec (tools without argparse)
    prefix: Tuple[str, ...] = ()               # argv placed before the form's
    notes: str = ''

    def deps_for(self, sub: Optional[str]) -> Tuple[str, ...]:
        return self.sub_deps.get(sub, self.deps) if sub else self.deps

    def script_path(self) -> Optional[str]:
        return None if self.module else str(PY_DIR / self.target)

    def available(self) -> bool:
        if self.module:
            return (PY_DIR / (self.target.replace('.', os.sep) + '.py')).is_file()
        return (PY_DIR / self.target).is_file()

    def command(self, argv: Sequence[str], python: Optional[str] = None) -> List[str]:
        head = [python or python_exe(), '-u']
        head += ['-m', self.target] if self.module else [str(PY_DIR / self.target)]
        return head + list(self.prefix) + list(argv)


def command_text(cmd: Sequence[str]) -> str:
    """A command as the user would type it in this OS's shell."""
    if os.name == 'nt':
        return subprocess.list2cmdline(list(cmd))
    return ' '.join(shlex.quote(c) for c in cmd)


# ---- hand-written specs (same shape as ``introspect.parser_spec``) -------------------------
def _act(dest, options=(), *, kind='Store', default=None, type=None, choices=None, required=False,
         help='', metavar=None, nargs=None, path=None):
    a = {'kind': kind, 'options': list(options), 'dest': dest, 'nargs': nargs, 'const': None,
         'default': default, 'type': type, 'choices': choices, 'required': required, 'help': help,
         'metavar': metavar}
    if path:
        a['path'] = path                       # 'file' | 'dir' | 'save' (form hint)
    return a


BAKE_SPEC = {
    'description': 'Bake an FFSmith asset bundle (maps, tilesheets, sprites, text, UI, battle '
                   'data) from your Android data. Give either the proper OBB folder or main.obb.',
    'prog': 'ffd_toolkit.py --bake-ffsmith',
    'actions': [
        _act('out_dir', required=True, help='bundle folder to write (FFSmith reads it)', path='dir'),
        _act('proper', ['--proper'], help='proper OBB folder (faster than --obb)', path='dir'),
        _act('obb', ['--obb'], help='main.obb (decoded in memory)', path='file'),
        _act('limit', ['--limit'], type='int', help='bake only the first N maps (quick test)'),
        _act('only', ['--only'], help='bake only this map key'),
    ],
}

PACK_SPEC = {
    'description': 'Pack a folder of OBB entries into an FFD main.obb (the XOR-0x14 container '
                   'the game reads).',
    'prog': 'ffd_toolkit.py --pack-obb',
    'actions': [
        _act('in_folder', required=True, help='folder of entries (a raw extraction)', path='dir'),
        _act('out_obb', required=True, help='.obb file to write', path='save'),
    ],
}

SHEET_ANIM_SPEC = {
    'description': 'Classify every field-sprite sheet (fldchrN) into char / static / grid / '
                   'multifile and write the animation table. The shipped table is '
                   'data/sheet_anim.json; choose another file unless you mean to replace it.',
    'prog': 'python -m ffd.animation.sheet_anim',
    'actions': [
        _act('src', required=True, help='proper OBB folder', path='dir'),
        _act('out', required=True, help='table to write (.json)', path='save'),
    ],
}


def _arm(name, title, summary, **kw):
    return Tool(f'tools/{name}.py', title, 'Oracles (ARM)', summary, f'tools/{name}.py', deps=ARM, **kw)


def _an(name, title, summary, deps=(), **kw):
    return Tool(f'tools/{name}.py', title, 'Analyzers', summary, f'tools/{name}.py', deps=deps, **kw)


VECTORS_NOTE = ('export-vectors rewrites the committed fixture under tests/fixtures (synthetic '
                'inputs and observed outputs only).')

TOOLS: List[Tool] = [
    # ---- bake & packaging -----------------------------------------------------------------
    Tool('toolkit:bake-ffsmith', 'Bake FFSmith bundle', 'Bake & packaging',
         'FFSmith asset bundle from the proper OBB folder or main.obb.',
         'ffd_toolkit.py', prefix=('--bake-ffsmith',), spec=BAKE_SPEC,
         notes='Also in Tools > FFSmith Bake, which summarises the manifest afterwards.'),
    Tool('toolkit:pack-obb', 'Pack OBB', 'Bake & packaging',
         'Folder of entries -> main.obb.', 'ffd_toolkit.py', prefix=('--pack-obb',), spec=PACK_SPEC,
         notes='Also in Tools > OBB Pack / Extract, which reads the result back.'),
    Tool('ffd_obb_extractor.py', 'Extract OBB', 'Bake & packaging',
         'main.obb -> folder (raw payloads, or proper: decoded .png / .ogg / .msd).',
         'ffd_obb_extractor.py',
         notes='Also in Tools > OBB Pack / Extract.'),
    # ---- analyzers -----------------------------------------------------------------------
    _an('boot_data_analyze', 'Boot data TOC (CLI)', 'Section TOC of a boot_data.dat with hex previews.',
        notes='Analysis > Boot Data TOC shows the same TOC with the verified section labels.'),
    _an('bsc_disasm', 'Battle script disassembler', 'Disassemble / validate bsc.dat; opcode census.',
        notes='Analysis > BSC Checks runs validate and census; World > Script Tools '
              'browses and steps scripts.'),
    _an('job_progression', 'Job learn tables', 'Dump / validate the job learn tables and abilities.',
        notes='Analysis > Job Learn Tables shows the same data interactively.'),
    _an('battle_census', 'Battle census', 'What retail uses of the reaction / escape engine.',
        notes='Analysis > Battle Census runs it with a section picker.'),
    Tool('ffd.shops.parser', 'Shop tables', 'Analyzers', 'Every shop from the extracted OBB '
         '(with names and prices when boot_data.dat is given).', 'ffd.shops.parser', module=True,
         deps=('proper_obb',)),
    Tool('ffd.animation.sheet_anim', 'Field-sprite animation table', 'Analyzers',
         'Classify the fldchrN sheets and write the animation table.', 'ffd.animation.sheet_anim',
         module=True, deps=('numpy', 'proper_obb'), spec=SHEET_ANIM_SPEC),
    # ---- ARM oracles ---------------------------------------------------------------------
    _arm('action_oracle', 'Action oracle',
         'Whole battle actions of the original BattleScadule vs ffd.battle.action / escape.',
         notes=VECTORS_NOTE),
    _arm('battle_oracle', 'Battle oracle',
         'Battle-resolution routines (hit, damage, status, loaders) vs ffd.battle.', notes=VECTORS_NOTE),
    _arm('bsc_oracle', 'Battle-script VM oracle',
         'The original BattleScriptExec vs the reference VM ffd.bsc.vm.', notes=VECTORS_NOTE),
    _arm('command_oracle', 'Command-menu oracle',
         'Command menu, Memorandom and the Recollect pool vs ffd.battle.commands.', notes=VECTORS_NOTE),
    _arm('effect_oracle', 'Effect oracle',
         'Field image-effect lifecycle and keyframes vs ffd.effects.', notes=VECTORS_NOTE),
    _arm('event_oracle', 'Event oracle',
         'Whole-event runs of the field event scheduler vs ffd.field.', notes=VECTORS_NOTE),
    _arm('field_oracle', 'Field oracle',
         'Field routines (poison, floors, HP, variables / flags) vs ffd.field.', notes=VECTORS_NOTE),
    _arm('handover_oracle', 'Battle handover oracle',
         'The field side of a battle (references, encounters, formations) vs ffd.field.handover.',
         notes=VECTORS_NOTE),
    _arm('job_oracle', 'Job / AP oracle',
         'Job, AP and ability routines vs ffd.jobs.progression.', notes=VECTORS_NOTE),
    _arm('menu_oracle', 'Equipment oracle',
         'Equipment rules, Optimal, the equipment list and the Equip screen vs ffd.menus.equip.',
         sub_deps={'export-engine': ()},
         notes=VECTORS_NOTE + ' export-engine projects the fixture for an engine (no ARM needed).'),
    _arm('use_oracle', 'Field use oracle',
         'Field item and magic use, the Item and Magic screens and the Memory screen vs ffd.menus.use.',
         sub_deps={'export-engine': ()},
         notes=VECTORS_NOTE + ' export-engine projects the fixture for an engine (no ARM needed).'),
    _arm('ability_oracle', 'Ability and job oracle',
         'The ability cells, SetJobStatus / ChangeJob and the Ability, Job and Formation screens vs '
         'ffd.menus.ability.',
         sub_deps={'export-engine': ()},
         notes=VECTORS_NOTE + ' export-engine projects the fixture for an engine (no ARM needed).'),
    _arm('btlmenu_oracle', 'Battle menu oracle',
         'The battle command menu, the spell / item lists, the target cursor and the menu queue vs '
         'ffd.battle.menu.',
         sub_deps={'export-engine': ()},
         notes=VECTORS_NOTE + ' export-engine projects the fixture for an engine (no ARM needed).'),
    _arm('help_oracle', 'Help screen oracle',
         'The Help screen (help table, column list, pages, the privacy column, the return to '
         'Config), the menu touch layer (MoveWidget: taps, scrolling, the scroll bar) and its '
         'drawing vs ffd.menus.help.',
         sub_deps={'export-engine': ()},
         notes=VECTORS_NOTE + ' export-engine projects the fixture for an engine (no ARM needed).'),
    _arm('chip_oracle', 'Map chip oracle',
         'Map chips (sheet loading, chip records, flags, animation, lookups, minimap) vs '
         'ffd.field.chips.',
         notes=VECTORS_NOTE + ' retail --capk runs every chip record of a capk.dat through the '
         'original loader (diff only, nothing written).'),
    _arm('texture_oracle', 'Texture oracle',
         'ICP / INP loading, MtxTexture and image UVs vs ffd.images.texture.', notes=VECTORS_NOTE),
    _arm('gl_oracle', 'OpenGL stream oracle',
         'What MtxGraphics3D hands to OpenGL ES (matrices, state, images, shapes, animation '
         'draws) vs ffd.images.graphics3d.',
         notes=VECTORS_NOTE + ' retail --file runs every animation of a retail archive through '
         'the original down to the GL calls (diff only, nothing written).'),
    _arm('anm_oracle', 'Animation playback oracle',
         'MtxAnmData / MtxAnmCtrl playback vs ffd.effects.anime.',
         notes=VECTORS_NOTE + ' retail --file runs every animation of a retail archive (diff '
         'only, nothing written).'),
    _arm('player_model_oracle', 'Party model oracle',
         'Which sheet and record a member is drawn with vs ffd.battle.player_model.',
         notes=VECTORS_NOTE),
    _arm('draworder_oracle', 'Field draw order oracle',
         'The field draw order (SortIndexOfChara, IndexSort, DrawMapAll) vs ffd.field.draw_order.',
         notes=VECTORS_NOTE),
    _arm('charadraw_oracle', 'Field chara drawing oracle',
         'How the field draws a chara (DrawChara: screen point, wrap seam, cull, alpha, shadow, '
         'wading scissor) vs ffd.field.chara_draw.',
         notes=VECTORS_NOTE + ' retail --obb draws every field_anm animation and a chara on the '
         'hidden / wading cells of every retail map through the original (diff only, nothing '
         'written).'),
    _arm('mapdraw_oracle', 'Map layer drawing oracle',
         'How the field draws a map layer (DrawMapChips, MtxPrimitive / DrawPrimitive, '
         'UnProject / Project) vs ffd.field.map_draw.',
         notes=VECTORS_NOTE + ' retail --obb draws every tiled layer of every retail map through '
         'the original (diff only, nothing written).'),
    _arm('fieldview_oracle', 'Field view and screen oracle',
         'The field camera and fog, the far backdrop and BG layer animation, fades, wipes, the '
         'screen filter, the encounter transition, effect controllers and objects down to GL, '
         'DrawMapField and SceneDraw whole vs ffd.field.field_view / backdrop / screen_draw / '
         'field_frame.',
         notes=VECTORS_NOTE),
    _arm('text_oracle', 'Text layout oracle',
         'The font (glyph cache, atlas, DrawString, word wrap), the MtxGraphics3D and GameClass '
         'string routines and the field text (message, name, map name, money, timer, sentences) '
         'vs ffd.text.font / layout / field_text, on a synthetic Java font.',
         notes=VECTORS_NOTE),
    _arm('presentation_oracle', 'Battle presentation oracle',
         'What the original battle shows frame by frame (poses, moves, effects).', notes=VECTORS_NOTE),
    _arm('save_oracle', 'Save oracle',
         'The original save-record writer / reader vs ffd.formats.android_save.', notes=VECTORS_NOTE),
    _arm('shop_oracle', 'Shop oracle',
         'Money, the bag and the shop screens vs ffd.shops.model.', notes=VECTORS_NOTE),
    # ---- Mobile JVM ----------------------------------------------------------------------
    Tool('tools/mobile_oracle.py', 'Mobile oracle', 'Oracle (Mobile JVM)',
         "FFOracle's Mobile models vs the original jar classes (boot, tables, saves, battle, maps, field charas …).",
         'tools/mobile_oracle.py', deps=JVM,
         notes='The first run compiles the oracle with javac (needs a JDK, not just a JRE). Most '
               'subcommands read your chapter scratchpads from Mobile/Scratchpads (--sp takes a '
               'name or a full path).'),
    Tool('tools/mobile_screen_oracle.py', 'Mobile field screen oracle', 'Oracle (Mobile JVM)',
         "FFL Mobile's field screen vs the jar, as display lists: the draw queue, fades, flash, "
         'shake, tint, the encounter transition, the far backdrop, tile layers, charas, the 3D '
         'world map, palette effects, the frame, the capture, the view switch, mode transitions, '
         'the string routines and the field text.',
         'tools/mobile_screen_oracle.py', deps=JVM,
         notes='--part picks the checks (comma-separated); --export FILE writes the synthetic '
               'cases as conformance vectors (tests/fixtures/mobile_screen_vectors.json). Reads '
               'your Chapter3 scratchpad (--sp).'),
    # ---- verification --------------------------------------------------------------------
    Tool('tools/mutation_check.py', 'Mutation check', 'Verification',
         'Mutates the battle reference models and checks the ARM vectors catch every mutant.',
         'tools/mutation_check.py', deps=ARM, sub_deps={'run': ()},
         notes='corpus runs the oracles (needs the ARM set); run replays a corpus with the '
               'Python models only.'),
]


def _imports(path: str) -> set:
    try:
        with open(path, encoding='utf-8') as fh:
            tree = ast.parse(fh.read())
    except (OSError, SyntaxError, ValueError):
        return set()
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            out |= {a.name for a in n.names}
        elif isinstance(n, ast.ImportFrom) and n.module:
            out.add(n.module)
    return out


def _has_main(path: str) -> bool:
    try:
        with open(path, encoding='utf-8') as fh:
            src = fh.read()
    except OSError:
        return False
    return "__name__ == '__main__'" in src or '__name__ == "__main__"' in src


def guess_deps(path: str) -> Tuple[str, ...]:
    """Requirements of an uncatalogued tool, from what it imports."""
    imps = _imports(path)
    roots = {i.split('.')[0] for i in imps}
    deps: List[str] = []
    if roots & {'arm_harness', 'unicorn', 'elftools'} or any(r.endswith('_oracle') and r != 'mobile_oracle'
                                                            for r in roots):
        deps += list(ARM)
    if any(i.startswith('ffd.mobile') for i in imps) and 'jvm' in ' '.join(imps):
        deps += ['java', 'jar']
    if 'numpy' in roots:
        deps.append('numpy')
    return tuple(deps)


def _docline(path: str) -> str:
    try:
        with open(path, encoding='utf-8') as fh:
            doc = ast.get_docstring(ast.parse(fh.read())) or ''
    except (OSError, SyntaxError, ValueError):
        return ''
    line = doc.strip().split('\n\n')[0].split('\n')[0]
    if '—' in line:
        line = line.split('—', 1)[1]
    return line.strip()


def discover(tools_dir: Optional[str] = None) -> List[Tool]:
    """The catalog plus every other runnable ``tools/*.py``."""
    tools_dir = tools_dir or str(PY_DIR / 'tools')
    known = {t.target for t in TOOLS}
    out = [t for t in TOOLS if t.available()]
    try:
        names = sorted(os.listdir(tools_dir))
    except OSError:
        names = []
    for fn in names:
        stem, ext = os.path.splitext(fn)
        rel = f'tools/{fn}'
        if ext != '.py' or stem in EXCLUDED or rel in known or stem.startswith('_'):
            continue
        path = os.path.join(tools_dir, fn)
        if not _has_main(path):
            continue
        out.append(Tool(rel, stem.replace('_', ' '), 'Other tools', _docline(path) or fn, rel,
                        deps=guess_deps(path)))
    return out


def by_key(tools: Sequence[Tool]) -> Dict[str, Tool]:
    return {t.key: t for t in tools}

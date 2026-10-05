"""Mobile <-> Android page of the Battle Sandbox (``ffd.services.mobile.differential``).

Runs the jar-verified Mobile battle / field-VM models and the ARM-verified Android models on
the same random inputs and lists where they disagree — the platform deltas.  Android stays
the authority; this page only shows how the Mobile original differs."""
from __future__ import annotations

import os
import threading

from ..gui_stub import tk, ttk
from ..services import mobile as SM

MONO = ('Consolas', 9)

#: what each routine compares (shown under the result)
ROUTINES = {
    'phys': 'CalcPhysicAttackDmg — c.a(Lb;Lb;I)I vs physical.calc_physic_attack_dmg',
    'normal': 'SetNormalPhysicAttack — c.b(Lb;Z)V vs physical.set_normal_physic_attack',
    'spell': 'SetNormalMagicAttack — c.a(Lb;ZZI)V vs magic.set_normal_magic_attack',
    'mhit': 'IsMagicHit — c.a(Lb;Lb;Z)Z vs magic.is_magic_hit',
    'ability': 'CalcMagicDmg — c.a(Lb;Lb;)I vs magic.calc_magic_dmg',
    'mdamage': 'SetMagicDamage — c.a(Lb;Lb;)V vs magic.set_magic_damage',
    'sidemods': 'CalcBattleFieldParam — c.N()V vs status.calc_battle_field_param',
    'fieldvm': 'field VM data ops — i.b([B[I)V vs field.vm_vars / vm_ops (page 0)',
}


class MobilePanel(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        self._build()

    def _build(self):
        top = ttk.Frame(self)
        top.pack(fill='x', padx=4, pady=4)
        ttk.Label(top, text='scratchpad').pack(side='left')
        sps = SM.scratchpads()
        self.sp_paths = {os.path.basename(p): p for p in sps}
        self.sp = tk.StringVar(value=os.path.basename(SM.default_scratchpad() or '') if sps else '')
        ttk.Combobox(top, textvariable=self.sp, values=list(self.sp_paths), width=24,
                     state='readonly').pack(side='left', padx=2)
        ttk.Label(top, text='routine').pack(side='left', padx=(8, 0))
        self.kind = tk.StringVar(value='all')
        ttk.Combobox(top, textvariable=self.kind, values=['all'] + list(ROUTINES), width=10,
                     state='readonly').pack(side='left', padx=2)
        ttk.Label(top, text='cases').pack(side='left', padx=(8, 0))
        self.n = tk.IntVar(value=300)
        ttk.Spinbox(top, from_=10, to=20000, increment=100, textvariable=self.n, width=7).pack(side='left')
        ttk.Label(top, text='seed').pack(side='left', padx=(8, 0))
        self.seed = tk.IntVar(value=20261005)
        ttk.Entry(top, textvariable=self.seed, width=10).pack(side='left')
        ttk.Button(top, text='Run', command=self._run).pack(side='left', padx=6)
        self.note = ttk.Label(self, text='' if sps else 'no Mobile scratchpads found — set $FFL_MOBILE_SP '
                              'or put them in <project>/Mobile/Scratchpads', foreground='#666')
        self.note.pack(fill='x', padx=4)
        self.out = tk.Text(self, font=MONO, wrap='none')
        self.out.pack(fill='both', expand=True, padx=4, pady=4)

    def _run(self):
        kinds = list(ROUTINES) if self.kind.get() == 'all' else [self.kind.get()]
        path = self.sp_paths.get(self.sp.get())
        n, seed = self.n.get(), self.seed.get()
        self.out.delete('1.0', 'end')
        self.note.config(text='running…')
        box = {}

        def work():
            try:
                from ..mobile.tables import parse_all
                tables = parse_all(SM.MobileAssets(path).get('boot_data.dat'))
                box['res'] = [SM.differential(k, n, seed, tables=tables) for k in kinds]
            except Exception as e:                       # noqa: BLE001
                box['err'] = e
        th = threading.Thread(target=work, daemon=True)
        th.start()

        def poll():
            if th.is_alive():
                self.after(150, poll)
                return
            if 'err' in box:
                self.note.config(text=f'{type(box["err"]).__name__}: {box["err"]}')
                return
            lines = []
            for r in box['res']:
                lines.append(f"{r['kind']:<9} {r['cases']:>6} cases  {r['differ']:>5} differ   {ROUTINES[r['kind']]}")
                for f, c in list(r['fields'].items())[:8]:
                    lines.append(f'            {c:>5} x {f}')
                for t, d in r['examples']:
                    lines.append(f'            case #{t}: {d}')
            lines += ['', 'Known deltas (docs/formats/mobile_runtime.md): SetMagicDamage marks a miss on every',
                      'blocked timed status even after a hit; out-of-range field-VM indices throw on Mobile',
                      '(Android reads neighbouring memory).']
            self.out.insert('end', '\n'.join(lines))
            self.note.config(text='done')
        poll()

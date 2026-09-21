"""``bsc.dat`` — the Android FFD **battle script** VM (container, opcodes, disassembler).

Decoded 2026-09-21 from ``libjniproxy.so`` (``BattleClass::StartBattleScript``,
``BattleClass::BattleScriptExec`` and the ``BSC_*`` helpers).  See
``Python/docs/formats/battle_scripts.md`` for the full specification, evidence
and confidence labels.

Public surface::

    from ffd.bsc import parse_bsc, BscFile, disassemble_script, format_script
    bsc = parse_bsc(open("bsc.dat", "rb").read())
    rec = bsc.record(0, 48)          # bank 0 = AI / battle-event scripts
    print(format_script(bsc, 0, 48)) # human-readable listing

Bank semantics (HIGH, engine-cited):

* bank 0, id = **monster id** (0..644) -> that monster's AI script
  (``SetBtlEnemyParam`` stores the monster id at ``BTLACT+0x18``; every
  ``StartBattleScript(0, actor, mode, actor+0x18)`` call uses it).
* bank 0, id = **formation battle-script id** (1000..1004 in retail
  ``form.bin``) -> formation "battle event" script (mode 100, run every
  scheduler pass; hook 0 run once per actor at battle start).
* bank 1, id = **action choreography script** referenced by command
  abilities (``data+0x28`` minus 1) and magic (``data+0x36``) —
  ``ChrActionStart`` / ``ChrActionMagic``.
"""

from .container import BscFile, BscRecord, parse_bsc, ENTRY_NAMES
from .opcodes import OPCODES, IF_SUBOPS, ATTACK_SUBOPS, opcode_length
from .disasm import (
    Instruction, decode_instruction, disassemble_script, format_script,
    iter_reachable,
)

__all__ = [
    "BscFile", "BscRecord", "parse_bsc", "ENTRY_NAMES",
    "OPCODES", "IF_SUBOPS", "ATTACK_SUBOPS", "opcode_length",
    "Instruction", "decode_instruction", "disassemble_script",
    "format_script", "iter_reachable",
]

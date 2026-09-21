"""FFD battle action resolution — reference models of the original Android routines.

Modules:
    actor     byte-image structs (BTLACT, MEMBER_STATUS subset, item/magic/monster),
              the Battle context (BattleClass fields + tables) and the Rng.
    physical  hit / critical / damage / on-hit status / damage accumulation.
    magic     magic hit / damage / HP-MP application / status modes.
    status    timed statuses (SetMagicStatus), AddStatus, ClsStatus.
    derive    battle parameters from party members and monsters.
    commands  battle command menu, Memorandom, command sub-lists (MakeListToCommand),
              IsMagicLearn / Spellblade links, the Recollect "Memory" pool.

Spec: docs/formats/battle_resolution.md.  Verification: tools/battle_oracle.py,
tools/command_oracle.py.
"""

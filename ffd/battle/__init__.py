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
    script_attack  the battle-script ATTACK op.
    scheduler the scheduler pass, the ATB, the queues and the frame driver
              (BattleScadule, CheckActionWait, StartBattleScript, SetStartAction).
    death     commit / apply, KO, death scripts, revival, the battle result.
    auto      Confuse / Berserk / AI-guest automatic actions, SetCommand, target modes.
    vectors   oracle vector encoding and replay.

Spec: docs/formats/battle_resolution.md.  Verification: tools/battle_oracle.py,
tools/command_oracle.py.
"""

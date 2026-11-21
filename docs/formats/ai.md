# Format: Enemy AI

[Documentation home](../README.md) · [Section index](README.md)

*Audit 2026-06-10; **rewritten 2026-09-21** — enemy AI is decoded. Full spec: `battle_scripts.md`.*

## Status: DECODED (HIGH) — enemy AI is `bsc.dat` bytecode, one script per monster

The 2026-06-10 version of this page said "nothing decoded" and guessed that an
`ai_type` / action-list pointer hid in the unmapped monster body bytes. **That
hypothesis is disproven:**

- `BattleClass::SetBtlEnemyParam` (c:88427) writes the **monster id** itself to
  `BTLACT+0x18`, and every scheduler call is
  `StartBattleScript(bank 0, actor, mode, BTLACT+0x18)`. Script id = monster id;
  no body byte participates.
- Bank 0 of `bsc.dat` holds 645 monster scripts. Each record has four optional
  hooks — **init** (once per battle), **counter** (hit by the opposing side),
  **confused turn**, **death** — plus the **main** body, run at every full ATB
  (`BattleScaduleMain` ready queue).
- A typical turn is `TARGET <mode>` + `ACTION` / `ACTION_RANDOM` (weighted
  pick, with a ±1-slot bias — see `battle_scripts.md` §6.3). Bosses add HP-%
  phases (`IF param[hp_pct] < n`), turn counters, battle-wide variables shared
  by every script, transforms (`ENEMY_MODEL`), messages and `F0` scripted exits.
- Monster "spells" are magic ids (`ACTION type 1`); only one command ability is
  ever used directly by retail AI (`1` Attack).

Examples: Goblin = `TARGET random_party; ACTION_RANDOM {90 Attack, 10 Goblin
Punch}`; Magic Pot = item-request mini-game in the counter hook; prologue "???"
= HP-threshold scripted exit.

## What is still open

- Berserk / Confuse / KO status-bit names (MEDIUM; see `battle_scripts.md` §3).
- The meaning of a few housekeeping opcodes (0x66, 0x1d, 0xe6, 0xF3–F7).
- Engine side: neither FFSmith nor FFSeraph executes monster scripts yet.
  FFSmith's `Host::doEnemyAttack` (random attack, fixed SPD 7) is a placeholder
  that should be replaced by the reference VM in `ffd/bsc/vm.py`.

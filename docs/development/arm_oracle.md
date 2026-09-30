# The ARM oracle — running original FFD routines under Unicorn

*Added 2026-09-21 (toolkit 0.9.4). Code: `tools/arm_harness.py` (generic), `tools/bsc_oracle.py` (battle-script VM), `tools/job_oracle.py` (job/AP/ability progression), `tools/battle_oracle.py` (battle resolution, loaders, actor setup), `tools/command_oracle.py` (command menu, Memorandom, Memory pool; 2026-09-22), `tools/shop_oracle.py` (money, bag, shop screens; 2026-09-22), `tools/action_oracle.py` (**whole actions, reactions and escape, frame by frame**; 2026-09-28).*

The oracle executes **one routine of the user's own Android `libjniproxy.so`** (arm64-v8a) on a synthetic object image and compares the result with FFOracle's Python reference model. It is the project's standard verification step for any isolatable routine: it has caught four decompiler errors so far (`BattleScriptExec` CALC ops > 8, `CheckClitical`'s guard grouping, the `CalcMagicDmg` formula-3–7 path, and confirmed a suspected-but-real double store in `LoadItemData`). Nothing from the binary is stored or redistributed: the `.so` is mapped at run time and exported vectors hold synthetic inputs and outputs only.

## Requirements

`pip install unicorn pyelftools` (Unicorn ≥ 2). Point `FFD_LIBJNIPROXY` (or `--so`) at the `.so`; the default is `Android/FF DIMENSIONS/lib/arm64-v8a/libjniproxy.so` under the project root. Verified build: SHA-256 `4c6dec4c…93e` (every oracle records the hash it ran against in its vector file).

## How `ArmHarness` works

1. Maps every `PT_LOAD` segment at its ELF VA and applies the dynamic relocations (`R_AARCH64_RELATIVE`, `GLOB_DAT`, `JUMP_SLOT`, `ABS64`). Imported symbols resolve to stub slots at `STUB_BASE`.
2. A code hook intercepts (a) the entry of every *defined* function other than the one being run, unless its mangled name contains one of the `native=` substrings, and (b) every stub slot. An intercepted call is logged in `h.calls` as `(name, [x0..x4])`, returns `h.retval.get(name, 0)` — a value or a `callable(args)` (which may also write memory) — and resumes at `x30`.
3. `h.call(symbol, *args)` loads `x0..x7`, sets `sp`, `x30 = RET_SENTINEL`, `TPIDR_EL0` (stack canary), runs to the sentinel and returns `x0`.
4. Memory helpers: `w8/w16/w32/w64`, `r8/r16/r32/r64`, `read/write`, `alloc` (bump allocator in the 4 MB heap), `clear_heap`, `set_applet(gc)` (`g_myApplet` → cell → GameClass*), `rand_sequence([...])` (stubs `GetRand()`; `GameClass::Rand` runs natively on top of it, so draw counts are observable).

## Recipe for a new routine

1. Read the decompile; list what the routine reads (object fields, globals, callees).
2. Decide the callee split: **pure helpers native** (math, table getters, sub-formulas you also model), **everything with side effects outside the contract stubbed** (animation, command queue, sound, death handling). Record stub calls in the model too (`Battle.hook(name)`) so the *order* is verified.
3. Build the object image with the same byte layout your model uses (the battle models operate on byte images — `ffd.battle.actor.ByteStruct` — precisely so that install/readback is trivial).
4. Fuzz: random states that cover every flag bit and out-of-retail values (negative evasion, 255 stats, random tables). Compare return value, **every byte** of the touched objects (pointers masked), RNG draws consumed, stub-call sequence.
5. Mutation-test the model against the vectors: `tools/mutation_check.py` (0.10.0) builds a corpus straight from the ARM (`corpus --cases … --n 300`) and replays it against every single-point mutant of a model module (comparison swapped, constant +1, `&`↔`|`, `<<`↔`>>`, `+`↔`−`, `and`↔`or`, `if` condition negated). A surviving mutant is either equivalent (document why) or a hole in the generator — add boundary values (RNG draws at the threshold, equal keys for tie-breaks, hook value 0 …) until only equivalent mutants survive.
6. Measure model coverage under the fuzz (`python -m coverage run tools/battle_oracle.py diff …`); any unexecuted line is either unreachable (document it) or needs a case.
7. Export a vector file (`export-vectors`) with a fixed seed and the `.so` hash; add a replay test (vectors tier) and a short live-oracle test (skips without Unicorn / the `.so`).

## Gotchas

* `TPIDR_EL0` must point at readable memory or stack-protector prologues fault.
* Address 0 is mapped (it is the ELF image), so a NULL dereference reads header bytes instead of faulting — when a result looks implausible, check `h.calls` and the globals you forgot to set. **Since 0.11.0** `ArmHarness(null_guard=True)` / `enable_null_guard()` records every data access below `NULL_LIMIT` (0x10000) in `h.null_hits` as `(pc, addr, size, is_write)`; the whole-action oracle treats a write or an unlisted read as "the original crashed" and requires the model to raise `OriginalNullDeref` there (`action_oracle.BENIGN_NULL_READS` lists the known harness seams — the uninstalled message table at BattleClass+8). Turn it on for any new oracle (contradictions #50).
* **Stack arguments**: `h.call` fills x0–x7 only; a routine with more integer arguments (e.g. `MtxEfcData::Draw`'s `bool nested, int variant`) reads the 9th/10th from `[sp]`, `[sp+8]` — write them at `STACK + STACK_SZ − 0x1000` before the call. Float arguments / returns live in s0–s7: override `_hook` to capture them (`effect_oracle.EffectOracle`).
* The decompiler's register-reuse artefacts (a callee appearing to receive the wrong `this`) are harmless; trust the machine code.
* `is_native` matches by substring of the mangled name; use the full mangled symbol for single functions.
* Compiler strength reductions can look wrong in Ghidra (`x | 0x1f` instead of `x + 0x1f` before `>> 5` when the low bits are known zero) — the oracle settles it.
* Imported libc functions (`memset`, `memcpy`, …) are stubs that return 0 and do nothing unless you give them a `retval` implementation — a routine that clears its output buffer with `memset` will otherwise appear to leave stale data (`command_oracle.py` implements `memset`).
* Keep one fresh actor/object per case; several routines accumulate into fields (pending deltas) and stale bytes hide bugs.
* **Callee chains (0.10.0).** A case may run a whole chain natively (`call_with_native(o, names, sym, …)`); the model then routes the same calls through `ffd.battle.actor.call(bt, name, model_fn, …)`, which runs the model of a callee when the vector's `args.native` lists it and records a hook otherwise — so one model serves both the isolated and the chained cases, and the hook sequence still matches.
* **Actor pointers inside BTLACT** (+0x448.., +0x4a0.., +0x618; `ffd.battle.actor.PTR_SLOT`) are carried in the model image as *slot handles* (slot + 1, 0 = null); `install` turns them into emulator addresses and `readback` back into handles. Generators must only write valid handles there (`rand_ptrs`).
* **Synthetic bsc.dat.** Routines that consult the actor's battle script (`BufferControl::Get`: DeadBtlCharacter, CheckEnemyAutoAction, StartBattleScript) get an image built from `Battle.bsc_hooks` (bank-0 records with four hook words; record offsets `synthetic_bsc_offsets`).
* **Saved/restored globals.** Look for routines that save a field and restore it (ReflectionDamage restores the sequence counter BC+0x8130): the byte comparison catches it, the decompile is easy to misread.
* `memcpy` is given a real implementation by `BattleOracle` (CreateTargetIDList copies its result with it).

## Existing oracles

| tool | routines | vectors |
|---|---|---|
| `bsc_oracle.py` | `BattleClass::BattleScriptExec` (+ BSC helpers) | `tests/fixtures/bsc_vm_vectors.json` |
| `job_oracle.py` | AddAp, IsMemberAddApEnable, SetJobStatus core, ability slots/lists, passive/command/magic learn params | `tests/fixtures/job_oracle_vectors.json` |
| `battle_oracle.py` | loaders (item/magic/monster byte probes), SetBtlEnemyParam, SetMemberStatus, SetMemberEquipStatus, SetBtlEquipParam, SetTarget/SetRandomTarget, CalcElementPoint, CalcRacePoint, CalcRevisionDmg, IsAtkRangeBack, IsPhysicAttackHit, CheckClitical, CalcPhysicAttackDmg, CalcAttackAddStatus, AddDamageHP/MP, CalcTargetDivDamage, SetNormalPhysicAttack, GetCharacterParam, IsMagicHit, SetUseWeaponParam, CalcMagicDmg, CalcMagicHp/MpDamage, CalcAddStatus, CalcMagicStatus, SetMagicDamage, SetMagicStatus, SetMagicStatusTime, AddStatus, ClsStatus, CalcMyTimer, ReflectionDamageOne; CalcNormalMagicAttackDmg, SetNormalMagicAttack, BSC_Set/ClearAttackStatus, SetTargetNormalPhysicAttack, SetTargetNormalMagicAttack, SetActionMagicAttack, and **BattleScriptExec running the ATTACK op** (`bscatk`, 2026-09-22); CheckMagicStatusInterval, CheckChrStatusInterval, InitATBWait, ClsDeadChrStatus, AddCommandQueue/AddMenuQueue, InitBaseTimer, SetStartATB and **the whole BattleScaduleMain pass** (`sched`); **0.10.0:** DamageActionExec, ReflectionDamage, DeadBtlCharacter, ReturnBtlCharacter, ClearCommand, ResetAction, ClsChrGuard, AddEnemyDropData, AddDropItem, CheckBattleEnd, GetBtlEndType, CheckDeadScript, END_ACTION inside BattleScriptExec, CheckActionWait, **BattleScadule** (the frame driver), StartBattleScript, SetStartAction, CheckPlayerAutoCommand, CheckEnemyAutoAction, SetCommand, SetAtkTargetBuf, CreateTargetIDList (+ native SetRandomTarget, QuickSort) and the scheduler pass with all of those native (`schedauto`); **2026-09-29:** SetAutoModeCommand (`automode`), ShakeExec (`shake`), ScreenEffectExec (`scrfx`), BtlBgExec (`bgexec`), BattleResult (`result`), EndBattle (`endbattle`), BattleScene states 3 / 4 (`scene`); every case installs and compares the BattleClass screen words BC+0x50..+0x118 (`expect.bcw`) | `tests/fixtures/battle_oracle_vectors.json` |
| `shop_oracle.py` | Get/Set/AddMoney, AddItem, GetItemSealPrice, MakeList(4), FieldClass::ScriptShop, ShopItemNum, ShopFuncItemBuySelect / BuyItem / BuyMagic, ShopFuncItemSealSelect / SealItem / SealComplete (keys stubbed as bit masks) | `tests/fixtures/shop_oracle_vectors.json` |
| `effect_oracle.py` (**field frames**) | the original `MoveEvent` → (trigger-queue clear) → `MoveEffect` loop on a synthetic FieldClass / GameClass: MoveEventScript / MoveScript / MoveWait / UpdateWait / AddEffect / SetEffect / EffectPlay / SetEffectData / MtxEfcManager::Exec / SetViewParam / MtxObjManager::Exec / GetEffectState / SetTriggerEffectEnd / RemoveEffect / Alloc/FreeObjCtrl / BTLACT::Init / the MtxObjectAllocater pools native; `SetViewParam` and `MtxEfcData::Draw` directly with every `MtxGraphics3D` call recorded **with its float arguments** (s0–s7); the inlined trigger clear run as a code range | `effect_lifecycle_vectors.json` (`fforacle.field.effect_lifecycle/1`), `effect_keyframe_vectors.json` (`fforacle.effect.keyframe/1`) |
| `action_oracle.py` (**level 2: whole actions**) | the original `BattleScadule` run **frame after frame** with every gameplay routine native (ChrActionExec and all the action step machines, BattleScriptExec, BattleScaduleMain, CheckCounter, CheckBattleEnd, DamageActionExec, ReflectionDamage(One), targeting, CheckProtect, CheckRefrec, SetMagicTarget/Hit/TargetMagicDamage, CalcActivateParam, StartBattleScript, SetPlayAction/SetStartAction/ResetAction, the auto actions, SetEnemyTransformStatus/SetPlayerTransform) and only presentation stubbed; the `escape` / `phase5` scenarios additionally drive `CheckEscape` → `IsBtlWait` → `BattleScadule` per frame with a scripted Escape-button pattern, and `init` calls `InitBtlStatus`; **2026-09-29:** BattleScaduleWin / Lose / End / Telepo native too, kind `win` drives a fixed number of BattleScadule frames (driver `frames`) with the GameClass reward predicates answered in call order; kind `initbtl` calls **`InitBtl`** once (driver `initbtl`: BTLACT::Init, InitBtlPlayerParam, SetBtlPlayerParam, SetBtlEnemyParam, AppearBtlCharacter, CheckEnemyPosition, SetStartATB native; an object free list, the GameClass party table / roster, speed settings and `SetBtlEnemyModel` box sizes installed) | `tests/fixtures/action_oracle_vectors.json` (schema `fforacle.battle.action/1`) |
| `handover_oracle.py` (**field side**) | `FieldClass::GetReferenceBattle`; `FieldClass::ScriptEncount` with GetReferenceIndex / GetScriptWorkParams / GetBuffToWord / InitDropData / InitAppearEnemy / **LoadFormation** / the GameClass ROM reader / createArray2D native (BufferControl stubbed: `Get` = a synthetic `form.bin`); `FieldClass::ModeBattlePause` with GetVariable / SetWipe / ModeCheck / SetMapChange native; `retail` = LoadFormation on every (bank, id) of the user's `form.bin` (diff only) | `tests/fixtures/field_handover_vectors.json` (`fforacle.field.handover/1`) |
| `field_oracle.py` (**field gameplay + event VM data**) | `FieldClass::IsDamagedPoison` / `DamagedPoison` / `IsDamagedFloor` / `DamagedFloor` / `SetMemberHp` native (+ `MATH_MAX` / `MATH_MIN`); `GameClass::GetPartyMemberData` returns synthetic MEMBER_STATUS records; the chara / floor predicates and the sounds stubbed. **VM:** `GetVariable` / `SetVariable` / `IsFlagEnabled` / `SetFlag` / `SetReferenceFlag` / `GetReference` / `SetReferenceVariable` / `CalculateVariable` / `CheckCondition` / `ScriptIf` / `GetReferenceBattle` / `GameClass::Rand` native, the subsystem references stubbed; family `subref` runs `GetReferenceParty` / `Item` / `Etc` / `MapPosition` natively with their GameClass / FieldClass queries stubbed; family `op` runs `MoveScript` on party-state ops (0x07, 0x08, 0x10–0x13) with `GetMemberPosition` / `SetMemberMp` / `SetMemberCondition` native; family `party` runs ops 0x14 / 0x17 / 0x18 with every FieldClass / GameClass party routine native on a real party table; family `side` runs op 0x71 (`SetUsePartyNumber` / `SetUseItemBagNo` / `InitControlMember` native); family `vmop` runs the VM data ops 0x03 / 0x04 / 0x06 / 0x3f / 0x40 / 0x5e / 0x6b / 0x6e / 0x70 through `MoveScript` (`DegeonReset` native) | `field_hazard_vectors.json` (`fforacle.field.hazards/1`), `field_vm_vectors.json` (`fforacle.field.vm/1`) |
| `save_oracle.py` (**save record**) | `GameClass::SetGameData` / `SetMemberData` / `FieldClass::SaveData` and `GetGameData` / `ReadMemberData` / `FieldClass::LoadData` with the flag / variable accessors, `SetLongToBuff` / `GetBuffToLong`, `MATH_MIN` / `MATH_MAX` native; libc `strlen` / `memcpy` / `__strcpy_chk`, `_MALLOC` implemented, `gmtime` synthetic; `SetJobStatus` / `InitMemberAbilitySlot` / `LoadStoryGameData` / the volumes / `SetFixScreen` / prints recorded. Families `resume` / `suspend` add `FieldClass::SaveResumeData` / `LoadResumeData` and `GameClass::SaveSuspendData` / `LoadSuspendData` end to end (`bytearray::new_byte`, `saveData`, `loadSaveFile` implemented over a synthetic file); family `slotinfo` runs `LoadSaveSlotInfo(slot, record)` on a 0x75000-byte image with a synthetic story-bank flag table. Whole record and whole GameClass image compared | `save_record_vectors.json` (`fforacle.save.record/1`), `save_suspend_vectors.json` (`fforacle.save.suspend/1`) |
| `command_oracle.py` | SetBtlPlayerAbility (+ native CreateMemberSelectAbilityList), IsAbilityUse, CheckBattleMenuCommand, StartSelectCommand, MakeListToCommand, IsMagicLearn, IsAbilityLearn, SetMemory/GetMemory/CheckMemory, MenuClass::UpdateMemoryParam, FieldClass::SetPartyMemoryParam | `tests/fixtures/command_oracle_vectors.json` |

```
python tools/battle_oracle.py probe-loaders            # body byte -> struct offset maps
python tools/battle_oracle.py diff --n 3000            # all routine families
python tools/battle_oracle.py diff --cases swing,mdmg  # a subset
python tools/battle_oracle.py export-vectors           # regenerate the fixture (fixed seed)
python tools/battle_oracle.py corpus-attack --bsc bsc.dat --boot boot_data.dat   # every retail ATTACK instruction
python tools/battle_oracle.py corpus-status --boot boot_data.dat                  # ticks + scheduler, every retail monster
python tools/command_oracle.py diff --n 1500           # command menu / Memorandom / Memory
python tools/command_oracle.py export-vectors
python tools/shop_oracle.py diff --n 1500              # money / bag / shops
python tools/shop_oracle.py export-vectors
python tools/action_oracle.py diff --n 300              # whole actions + escape, all scenario kinds
python tools/action_oracle.py diff --n 60 --kind escape # one kind
python tools/action_oracle.py export-vectors --n 150    # regenerate the whole-action fixture
python tools/action_oracle.py diff --n 300 --kind ai    # battle scripts, whole op set (not in the default mix)
python tools/action_oracle.py diff --n 300 --kind fusion  # Fusion (export: action_oracle_fusion_vectors.json)
python tools/action_oracle.py diff --n 300 --kind retail  # the user's tables + bsc.dat; diff only, never exported
python tools/action_oracle.py diff --n 300 --kind win     # end phases 3/4/6/7, driver `frames` (export: action_oracle_win_vectors.json)
python tools/action_oracle.py diff --n 250 --kind initbtl # InitBtl (export: action_oracle_initbtl_vectors.json, seed 20261005)
python tools/handover_oracle.py diff --n 450             # GetReferenceBattle / ScriptEncount+LoadFormation / ModeBattlePause
python tools/handover_oracle.py export-vectors --n 180 --seed 20261006
python tools/handover_oracle.py retail                   # LoadFormation on your form.bin (diff only)
python tools/field_oracle.py diff --n 600                 # field poison / damage floors / SetMemberHp + the event VM's data routines
python tools/save_oracle.py diff --n 400 --seed 11         # save.bin record writer / reader + suspend record (export: save_record_vectors.json seed 20261010, --kind suspend seed 20261011 --n 4, --kind slotinfo seed 20261012 --n 10)
python tools/action_oracle.py export-vectors --kind ai --n 120 --seed 20260929 \
       --out tests/fixtures/action_oracle_ai_vectors.json
python tools/battle_census.py --section counter,flags   # what retail actually uses (needs boot/bsc)
python tools/mutation_check.py corpus --cases dead,revive,tgtbuf --n 300 --out /tmp/c.json   # ARM corpus
python tools/mutation_check.py corpus --action-kinds escape,phase5,init --n 80 --out /tmp/a.json  # whole-action corpus
python tools/mutation_check.py run --module ffd.battle.death --corpus /tmp/c.json           # mutant survivors
```

`command_oracle.py` subclasses `BattleOracle` and adds two harness conventions worth reusing: libc `memset` is given a real implementation through `retval` (imported libc calls are otherwise no-op stubs, which silently leaves stale memory that a routine expects cleared), and each case records only the GameClass tables its routine can read (`READS`), which keeps exported vectors small.

**Running a VM op inside the battle layout (2026-09-22).** `battle_oracle.run_bse` runs the original `BattleScriptExec` on one instruction inside the `BattleOracle` memory layout, so the op's effect on real actors is compared byte-for-byte: script at `BUF`, `BattleClass+0x81b8` → script, `+0x81c0 = 0` (frame top), frame 0 at `+0x81cc` (mode 4, selected/owner slot, pc 16), `+0x6e40` → a self-pointing page, `g_ActivePartyCount` set, vars at `+0x87cc`; the instruction is followed by `MOVE_WAIT` (0x52), which yields with the wait bit 0x004 — pc − 17 is the length the machine code consumed. The BSC helpers (`GetBuffToWord`, `BSC_GetValue`, `BSC_GetParamValue`, …) run natively. Readback additionally covers the resolved target list (`+0x7e9c/+0x7ea0`; slots past the count must be null), every actor's `+0x4f0` pointer (as a slot) and `+0x7e10/+0x7e14`. The same driver replays **retail** instructions (`corpus-attack`) without storing them: only pass/fail counts are printed.

**Level 2: running whole actions (2026-09-28).** `tools/action_oracle.py` reuses `battle_oracle`'s harness, state installer and readers and adds what a *multi-frame* run needs:

* **the frame loop** — `BattleScadule` is called until the battle is quiet (nothing pending, no frames, no commit/apply request) plus K extra frames, capped at 600; the frame count goes into the vector so the model replays exactly as many passes;
* **a synthetic `bsc.dat` image** (`bsc_image`) with bank-0 monster records (hooks) and bank-1 action scripts, so `StartBattleScript` / `BattleScriptExec` can run for real;
* **libc `memmove` implemented** through `retval` (the target-list copy is a real memmove; a no-op stub silently leaves the resolved list stale);
* **`MovePos` as an input queue** (`Battle.move_results`) — the only presentation stub whose *return value* changes control flow;
* **per-actor `MtxObjCtrl` stand-ins** (position, size, box, visibility) because targeting reads sprite geometry (`CheckEnemyPosition`, the run-off in phase 5);
* **a UI object** for the escape driver: `BC+0x6e40 → +0xb0 → [3] → +0x12` is the Escape button byte, written before each frame from the vector's `inputs` list, and `GetTouchInfo` is pointed at a zeroed page (the ELF header would otherwise be read as "touched");
* **the comparison** covers every BTLACT byte, MEMBER_STATUS, the target / resolved / alternate lists, BSC frames and their sequence numbers, the pending table, `BattleClass` scalars (`BCX` + the action-layer `BCX2`), RNG draws consumed, sprite positions, `AddItem` calls and **the ordered list of every stubbed call across all frames** — so an ordering error fails even when the arithmetic is right.

Mutation results for the level-2 models (2026-09-28): `escape.py` 87.4 % of 364 mutants killed;
`action.py` 79.8 % of 2 781 over the whole module, 83.0 % over the reaction functions. Widening
the generators (status-removal spells + Reflect targets, KO / Stone actors, non-zero pass
indices, RNG boundary values) is what killed the last interesting ones — and found a real bug:
the Cover count is cleared by a **u64** store at BC+0x7f74 inside `SetAtkTargetBuf`, which a
grep for the field's own offset (0x7f78) never shows. When a field "should" be cleared and is
not, look at the wider stores around it.

**Per-case natives (2026-09-22).** `battle_oracle.call_with_native(o, extra, sym, …)` widens the native list for one call only. Needed when a callee must run natively in one case but stays a recorded stub in others — e.g. `InitATBWait` is a hook inside SetMagicStatus/ReflectionDamageOne but must execute inside SetStartATB; `CheckChrStatusInterval` and the queue functions execute inside BattleScaduleMain. BattleClass/GameClass scalars that a routine may change are listed once in `ffd.battle.actor.BCX`/`GCX`; `install` writes them, `read_bcx` reads them back and vectors store only the changed ones.

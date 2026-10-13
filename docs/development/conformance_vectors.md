# Conformance vectors — the cross-engine contract

*Added 2026-09-28 (FFOracle). Scope: `Python/tests/fixtures/*.json`. Producers: `tools/*_oracle.py`;
readable reference consumer: `ffd.battle.vectors` / `ffd.shops.vectors` / `ffd.bsc` replay functions.*

FFOracle proves its Python models against the original Android routines with the ARM oracle
(`arm_oracle.md`). The **vector files are that proof made portable**: each one holds synthetic
inputs and the outputs the *original machine code* produced for them, so any engine — FFSmith,
FFSeraph, a future tool — can assert "my implementation agrees with the original" **without a
copy of `libjniproxy.so`, without game data and without Python**.

The Python model stays the readable reference; the vectors are the acceptance contract.

## Redistribution safety

Every vector is generated from **synthetic** state: random flag words, random stat values (often
outside retail ranges), synthetic item / magic / monster records and synthetic battle scripts.
No bytes of the game, the OBB or the executable are stored — only the SHA-256 of the `.so` the
run was verified against, so a future regeneration can prove it used the same build. Retail data
is used only for *corroboration* inside FFOracle (`corpus-attack`, `corpus-status`,
`battle_census.py`), never for these files.

## The files

| file | schema id | what one record is | replay |
|---|---|---|---|
| `bsc_vm_vectors.json` | `fforacle.bsc.vm/1` | one battle-script instruction executed by the original VM: program bytes, actor/battle state, the state afterwards | `ffd.bsc.vm` (see `tests/test_bsc.py`) |
| `job_oracle_vectors.json` | `fforacle.jobs.progression/1` | one AP / job-level / ability-list call | `tests/test_job_progression.py` |
| `battle_oracle_vectors.json` | `fforacle.battle.routines/1` | one resolution routine (65 families): `state` (battle + actors + tables), `args`, `expect` (return value, RNG draws used, changed BattleClass scalars, changed actor bytes, hook order) — plus `equip` (SetMemberEquipStatus) and `loaders` (body → struct byte maps) | `ffd.battle.vectors.replay` / `replay_equip` |
| `command_oracle_vectors.json` | `fforacle.battle.command_menu/1` | one command-menu / Memorandom / Memory-pool call | `ffd.battle.vectors.replay_game` |
| `shop_oracle_vectors.json` | `fforacle.shops/1` | one money / bag / shop-screen call | `ffd.shops.vectors.replay` |
| `menu_equip_vectors.json` | `fforacle.menus.equip/1` | **one equipment routine** (`case`, 18 kinds incl. one Equip-screen frame): a GameClass image as byte runs (`state.gc`: members, items, the bag, party tables, MenuClass fields), the job / ability tables (runs), `passive` (member → SetMemberPassiveAbility's result); `args`; expect `ret`, the changed GameClass runs, the hooks (SE, dialogs, prints, widget calls). `tools/menu_oracle.py export-engine` projects it onto engine-level fields (`contract_equipment.md` §4) | `ffd.menus.vectors.replay` (`tests/test_menus_equip.py`) |
| `menu_use_vectors.json` | `fforacle.menus.use/1` | **one field-use routine** (`case`, 17 kinds incl. one Item-screen or Magic-screen frame): the GameClass image as byte runs (members, items, the bag, party tables, the list area, MenuClass), the magic and command tables (runs), the field command list, the spell links, the `GetRand` values, the answers of IsSaveEnabled / IsTeleportEnabled / GetDialogResult, the target widget; `args`; expect `ret`, the changed GameClass runs, the hooks (SE, dialogs, item events, job-status calls, widget calls, prints), `rand_used`. `tools/use_oracle.py export-engine` projects it onto engine-level fields with every SetMemberEquipStatus result (`contract_field_use.md` §4) | `ffd.menus.use_vectors.replay` (`tests/test_menus_use.py`) |
| `menu_ability_vectors.json` | `fforacle.menus.ability/1` | **one Ability / Job / Formation routine** (`case`, 23 kinds incl. one Ability-, Job- or Formation-screen frame and the openers): the field-use world (GameClass runs, the job / ability / magic / command tables, the links, the answers) plus `levels` (hex of the boot §8 level table) and, for the Formation screen, `form` (the touch list); `args`; expect `ret`, the changed GameClass runs, the hooks (SE, dialogs, model reloads, widget and field calls, prints), `rand_used`, `form` (the row highlights). `tools/ability_oracle.py export-engine` projects it onto engine-level fields with every SetMemberEquipStatus result (`contract_ability_job.md` §4) | `ffd.menus.ability_vectors.replay` (`tests/test_menus_ability.py`) |
| `action_oracle_vectors.json` | `fforacle.battle.action/1` | **a whole action or escape sequence**: a synthetic battle state, the number of frames the original ran, and everything it changed | `ffd.battle.vectors.replay_action` |
| `action_oracle_fusion_vectors.json` | `fforacle.battle.action/1` (kind `fusion`) | a party command / spell with a fusion table: `aux.fusion` = records (result, chance, A type/id, B type/id), `bag_side`, `bag_magic` / `bag_abilities` (hex), boot §10 `links`; half the vectors fire a Fusion (message 0x153, steps 500–502, the free cast) | `ffd.battle.vectors.replay_action` (`TestFusion`) |
| `action_oracle_ai_vectors.json` | `fforacle.battle.action/1` (kind `ai`) | **a random battle script over the whole op set** run as a monster's frame, plus `aux.bsc` before / after: battle vars (128 s32), flags (128 u8), TARGET_SAVE memory (words of BC+0x89cc, non-zero only), `tpad` (the 6 bytes after `hook0_done`), the saved list, `ui_auto`, and the `BSC_BCX` scalars (flash / shake / event-param / pools). `needs_so_tables`: flash colours come from `GameClass::_color_tbl` (ELF 0x319a50) of your own `.so` | `ffd.battle.vectors.replay_action` (`TestAIVectors`) |
| `action_oracle_initbtl_vectors.json` | `fforacle.battle.action/1` (kind `initbtl`) | **one `InitBtl` call** (BattleScene state 0) on a pre-battle state: `aux.start` = formation entries (id, x, y, flags), formation script, formation party table, GameClass party ids, battle / message speed, BGM, game mode, object-pool size, model boxes, start flags, monster bodies, roster; the expect adds `aux.start` (enemy count, party joins, units, flags, phase, main state, ambush debt, escape hold, pool left), `aux.obj_box` and `hook_args` (`ReserveBGM`, `FieldClass::SetPartyMember`) | `ffd.battle.vectors.replay_action` (`TestInitBtl`) |
| `field_handover_vectors.json` | `fforacle.field.handover/1` | **one field-side routine** (`family`): `getref` = GetReferenceBattle (sparse FieldClass words from +0xe7ac, system-descriptor bytes, result word, type / index → value, debug print); `encount` = event op 0x50 bytes + a synthetic `form.bin` image + bank + party count + the BattleClass words before → the words after (formation list, encounter / start flags, BGM, drop data, script, Auto byte), the party table rows, the script work area, the BufferControl calls; `pause` = one ModeBattlePause frame (field / GameClass words, the encounter-effect list links by name) → the words after and the effect / sound / ModeChange calls | `tools/handover_oracle.py` `replay` (`tests/test_handover.py`) |
| `field_hazard_vectors.json` | `fforacle.field.hazards/1` | **one field hazard call** (`family`): `poison` = IsDamagedPoison (+ DamagedPoison when it fires) with a synthetic `field_constant.dat` (`fc`, hex), the step-counter word and 8 party slots [HP, max HP, status] or null; `floor` = IsDamagedFloor (+ DamagedFloor) with the chara-flag / floor-effect inputs; `sethp` = SetMemberHp(member, value, absolute); expect `is`, the sound calls, the party (or member) after | `tools/field_oracle.py` `replay` (`TestFieldHazards`) |
| `field_vm_vectors.json` | `fforacle.field.vm/1` | **one event-VM data call** (`family` `var` / `flag` / `ref` / `calc` / `if`): the FieldClass words FC+0xe460..+0xf4a0 before (`fc`, hex offset → u32), byte FC+0xdc36, GameClass words (language, story bank, bank-5 flags, battle result), the `GetReferenceBattle` descriptor, encounter-area words, GetRand draws; the call (`call`) or the op 0x3d bytes (`op`); expect the return value (the jump block for `if`, null = no jump), the changed FieldClass words, the GameClass words, debug-print count, subsystem reference calls, draws used | `tools/field_oracle.py` `replay` (`TestFieldVM`) |
| `field_subref_vectors.json` | `fforacle.field.vm/1` (family `subref`) | **one subsystem reference** (`call` = [target 5 / 7 / 0xb / 0xe, p2, type, index]) against a synthetic world: the player chara's words, map, party ids, control position, member count, money, learned jobs / magic, Memory, GameClass+0x25348 words, the queried item record (hex), bag slot / count arrays, field frames, play time, story bank, save code, scene effect, menu widget words, chips (position → id, event, floor, attribute words); expect the value, the debug-print count and the GameClass / FieldClass queries with their arguments | `tools/field_oracle.py` `replay` (`TestFieldSubrefs`) |
| `field_op_vectors.json` | `fforacle.field.vm/1` (family `op`) | **one party-state event op** run by `MoveScript` (`op` = 0x07 / 0x08 / 0x10–0x13 bytes): 8 party slots [HP, max HP, MP, max MP, status] or null, the party's character ids, bank-2 variables; expect the party after, the work area FC+0xf46c.. (10 words), the op frame, the `AddMoney` / `AddItem` calls with their arguments | `tools/field_oracle.py` `replay` (`TestFieldPartyOps`) |
| `save_record_vectors.json` | `fforacle.save.record/1` | **one save-record call** (`family`): `set` = SetGameData on a GameClass image given as byte runs [offset, hex] (`gameclass`) and the gmtime fields (`now`); expect the record's nonzero runs, its SHA-256 and the GameClass bytes changed (the page register). `get` = GetGameData of the record of vector `record_from` (with `record_xor` applied) into the image `gameclass`, with `ability_size` (id → cells); expect `ret`, the hooks with arguments and every changed GameClass byte (the two bag pointers relative to the GameClass) | `tools/save_oracle.py` (`tests/test_saves.py`) |
| `save_slotinfo_vectors.json` | `fforacle.save.slotinfo/1` | **one `GameClass::LoadSaveSlotInfo(slot, record)`**: a 0x75000-byte GameClass image as byte runs, the story-bank flag words, the record (runs), every ability one cell; expect `ret`, the hooks and every changed GameClass byte | `tools/save_oracle.py` (`tests/test_saves.py`) |
| `save_suspend_vectors.json` | `fforacle.save.suspend/1` | **one suspend call** (`family`): `save_suspend` = GameClass::SaveSuspendData on a GameClass image (byte runs, with field charas and command lists) and `now`; expect the 0x5a9d-byte record handed to saveData (runs + SHA-256), its `file_offset`, the changed GameClass bytes. `load_suspend` = LoadSuspendData of vector `record_from`'s record (`record_xor` applied) into `gameclass`; every ability one cell; expect the hooks and every changed GameClass byte | `tools/save_oracle.py` (`tests/test_saves.py`) |
| `field_pdata_vectors.json` | `fforacle.field.vm/1` (family `pdata`) | **one party-data op** (`op`) run by `MoveScript`: a 0x50000-byte GameClass image as byte runs (bags, item records, gil, learned tables, memories, members), the sort-order table (`order`, 18 ints) and the encounter-effect tables (`enc`, 3 × 4 ints) the oracle writes into the `.so`, FieldClass words (`fc`), bank-2 variables; expect the changed GameClass runs (bag pointers GameClass-relative, 0x199c0..0x19ec3 zeroed), `fc`, the work area, the hooks | `tools/field_oracle.py` `replay` (`TestFieldPartyDataOps`) |
| `field_dialog_vectors.json` | `fforacle.field.vm/1` (family `dialog`) | **one dialog / menu op** (`op`) run by `MoveScript`: FC words +0x5b0 / +0x5b4 / +0xfca8 (`fc`), frame word 3 (`frame3`), `ScriptSentence`'s result (`sentence`: null or its byte +0x44), `IsMessageActive` (`active`); expect the frame's 17 words, `fc`, the work area, the hooks (`AddScriptButton`'s text as ["msg", bank, id]) | `tools/field_oracle.py` `replay` (`TestFieldDialogOps`) |
| `field_flow_vectors.json` | `fforacle.field.vm/1` (family `flow`) | **one flow / wait / audio op** (`op`) run by `MoveScript`: FC words (`fcw`: +0x38, +0x3c, +0xad0, +0xae8, +0xdaa0, +0xdc58), bank-2 variables, the event-id → index map (`events`); expect the frame's 17 words (initially 0x5a5a5a5a), `fcw`, the work area, the hooks | `tools/field_oracle.py` `replay` (`TestFieldFlowOps`) |
| `field_prog_vectors.json` | `fforacle.field.vm/1` (family `prog`) | **one progression op** (`op`) run by `MoveScript`: a 0x50000-byte GameClass image as byte runs (`gc`), the EXP table (`exp`, hex), bank-2 variables, the `Equip` / `UnEquip` results in call order (`equip_rv`); expect the changed GameClass runs (the EXP-table pointer zeroed), the work area, the hooks with member indices, prints | `tools/field_oracle.py` `replay` (`TestFieldProgOps`) |
| `field_vmop_vectors.json` | `fforacle.field.vm/1` (family `vmop`) | **one VM data op** (`op`) run by `MoveScript` on the VM state of `field_vm_vectors.json` plus FieldClass bytes 0..11 (`fc0`), +0xf9d0 and GameClass +0x25348..+0x25354 / +0x3447c (`gcx`); expect as the VM families, with `ret` = the script frame's 16 words, `fc0`, `f9d0`, `gcx` after | `tools/field_oracle.py` `replay` (`TestFieldVMOps`) |
| `field_side_vectors.json` | `fforacle.field.vm/1` (family `side`) | **one op 0x71** (`op` = 4 bytes) run by `MoveScript`: the side, the three 8-slot party tables, the bag in use; expect the side, the bag, the two bag-table pointers (GameClass-relative), the tables, the `SetControlMember` calls | `tools/field_oracle.py` `replay` (`TestFieldSideSwitch`) |
| `field_party_vectors.json` | `fforacle.field.vm/1` (family `party`) | **one party-table op** (0x14 / 0x17 / 0x18 bytes) run by `MoveScript` with every party routine native: the current side, both sides' 8-slot tables, 24 members [HP, status, party value], the entry bits, bank-2 variables; expect the tables, members and entry bits after, the work area, `SetControlMember` calls, debug prints | `tools/field_oracle.py` `replay` (`TestFieldPartyTable`) |
| `field_sched_vectors.json` | `fforacle.field.sched/1` (family `sched`) | **a whole-event run**: a synthetic map (`events`: header hex + command hex list, `n_map` map events then commons), charas [id, flags, action id, action state], pre-running records, FieldClass words (`fc`, `fc0`), byte +0xdc35, GameClass words, party / item lookups, timer maximum, GetRand draws; `frames` = per frame the injected triggers, player cell, move-end / select-key / palette / BGM / message-select inputs; expect per frame `counts`, `slots` (each stack cut after its last non-zero slot), `waits`, `trig` (the queue after MoveEvent), `fc` (non-zero words of 0..0xc, 0xc18..0xc38, 0xc50..0xc68, 0xdc10, 0xe460..0xf4a0, 0xfc20), `gc`, or `{"stop": next mode}` when the field leaves main modes; plus ordered hooks, prints, draws | `tools/event_oracle.py` `model` (`tests/test_event_vm.py`) |
| `field_evref_vectors.json` | `fforacle.field.sched/1` (family `evref`) | **one GetReference** (`call` = [4 / 6 / 0x11, p2, type, index]) on a `sched` world plus chara dicts (id, flags, position, facing, image, step counters, move id, +0xac, +0x1c), the running command (`cur` = frame words 0 / 1), the trigger queue, map size and layer wrap flags, the synthetic direction table (`dirs`, 16 ints), the `GetPassFlags` result (`pass`), 24 member records as word dicts, party side / tables, bag in use, ability bytes, map header words and bytes, area words, image-info words; expect `value`, `prints`, the `GetPassFlags` calls | `tools/event_oracle.py` `model_ref` |
| `field_reload_vectors.json` | `fforacle.field.sched/1` (family `reload`) | **one UpdateMode + ModeInit**: a `sched` world plus previous / next mode, the map-change words (`mc`), a synthetic map file (`file`, hex, or null), header / flag bytes, `field_constant.dat` (`const`, hex), GameClass story words, control position, triggers; expect every non-zero FieldClass word except pointers and the chara animation controllers (`fc`), the rebuilt tables (headers, script counts, stacks, waits) or null, the trigger queue, story words, ordered resource hooks, prints | `tools/event_oracle.py` `model_reload` |
| `field_mapinfo_vectors.json` | `fforacle.field.sched/1` (family `mapinfo`) | **one `LoadMapInfo(buffer, 0)`**: `buf` = a synthetic map header (hex, without the 4-byte event-offset prefix); expect every FieldClass byte that differs from the fill 0x5b (pointers at +0xdc40 / +0xac8 excluded), the layer records (bytes 0..4, words +8 / +0xc, the tile / second / attribute planes as hex or null), the encounter areas (6 words each), the `LoadChipImage` / `LoadFar` / `LoadBGLayerAnime` calls, the rom cursor after `CloseRomRead` | `tools/event_oracle.py` `model_mapinfo` |
| `field_select_vectors.json` | `fforacle.field.sched/1` (family `select`) | **one `SelectedEvent(player)`** on a `sched` world plus a map grid (`grid`: size, layers with tile words / attribute bytes / wrap flags), chip flags (`chips`, "set,chip" → u32), the synthetic `s_AttributeEffectToFlags` (`effects`, 19 ints) and `s_MoveDirToMoves` (`dirs`), charas (id, flags, x, y, facing, old facing), `GetAfterPosition` results (`after`, event id → packed position), the player (layer, x, y, facing index); expect the trigger queue, each chara's facing words, the `GetAfterPosition` / `GetItemData` calls, prints | `tools/event_oracle.py` `model_select` |
| `field_scene_vectors.json` | `fforacle.field.sched/1` (family `scene`) | `SceneMain` frames starting in main with a pending pause mode (or inside one: `mode`, `prev`, `next`), FieldClass words (`fc`: +0xc38 / +0xc3c sub-state and frame count, +0xc44, +0xaf0 / +0xaf4, +0xfbb0, +0xfca8, counters, +0xfba8), byte +0xc40, the trigger queue, the constant table (`const`), the `.so` menu table (`menu_table`, synthetic), the control position; per frame the stub answers (`menu_done`, `message_active`, `bgm_playing`, `connect_busy`); expect per frame the mode / counter words, byte +0xc40, flags words and variables of bank 0, the trigger queue; ordered hooks (`MenuInit`, `StartSaveScene`, `MenuFunc`, `SetControlMember`, `MoveConnect`, `MoveMessage`, `IsPlayBGM`, `UpdateSoftkey`, mini-map), prints | `tools/event_oracle.py` `model_scene` |
| `field_frame_vectors.json` | `fforacle.field.sched/1` (family `frame`) | **whole field frames**: a `sched` world (≥ 1 common: the save check) run through `SceneMain` natively (`ModeMain` → `MoveMainProcess` → `MovePlayer`, and the pause modes): `fw` FieldClass words (bank-5 specials 5 / 7, the frame counter +0xfbd0, the menu wait +0xfc10, the projection words and screen size `fsize`, +0x9d78 and the layer words), `fb` bytes (map name +0x5b1, suspend-saved +0xfc23, +0xfc21, +0xfbf8, +0xdc36, +0xdc31), GameClass menu-enable +0x3447c and story bank, `e3`, `k` (field_constant bytes 0x1d save common, 0x2f step variable, 0x87 steps), `buttons` (menu / save: shown u16, alpha, colour), `active` (the widget's active item); per frame also `step` (MoveChara queues 0x13), `map_key`, player action / state-event, menu / message / BGM / connect answers; expect the `sched` snapshot (queue at frame end) plus `fw` / `fb` / `buttons`, ordered hooks (producers, `MovePlayer`, `SaveSuspendData`, `ResetSelectState` …) | `tools/event_oracle.py` `model_frame` |
| `field_sentence_vectors.json` | `fforacle.field.sched/1` (family `sentence`) | **sentence slots**: `active` (byte FC+0x5b8), `slots` (slot `k`, index, state, next, count, string count `n`, fade-in `fin`, `shown`, fade-out `fout`, `flags`, which of 4 strings exist, whether the slot's string table exists), `trig`, `frames` (per frame [confirm key, press]); expect per frame `active`, the slot words FC+0x5bc..0xa3f (`w`), which of the 16 string tables remain (`table`), the triggers queued (`new`); `hooks` = the `_FREE` calls as [index, string] / [index] | `tools/event_oracle.py` `model_sentence` |
| `field_message_vectors.json` | `fforacle.field.sched/1` (family `message`) | **the message box**: `const` (field_constant bytes 108 / 109 / 110 / 112 = 0x6c / 0x6d / 0x6e / 0x70), `words` (mode, next, style, flags, page, lines, characters, frames, auto-close, line count), `text` (the line strings, hex, NUL-terminated by the runner), `trig` (queue before), `frames` (per frame [confirm key, touch +4, touch +0x10, touch +0x14]); expect per frame the ten words (`w`), the triggers queued (`new`), the tap byte (`touch14`) and the applet key word (`keys`), prints | `tools/event_oracle.py` `model_message` |
| `field_producers_vectors.json` | `fforacle.field.sched/1` (family `producers`) | **tweens and the message choice**: `oblique` / `zoom` (value, from, to, count, frames at FC+0xfa00 / +0xfa14), `count` (choice count FC+0x39c), `trig` (queue before), `frames` (per frame the choice widget's [state +0x40, confirmed +0x44, index +0x48]); expect per frame both tweens' words, FC+0x398, the triggers queued (`new`), `MoveMessageSelect`'s return (`ret`: 1 still selecting), hooks (`MenuWidget::Update`, `SetMessageNextMode`, `ResetSystemMenuState`), prints | `tools/event_oracle.py` `model_producers` |
| `field_screen_vectors.json` | `fforacle.field.sched/1` (family `screen`) | **fade / flash / shake timing**: `fade` (`SetFade` arguments: direction, mode, colour, frames) or `fade_words` (state, next state, direction, mode, colour, counter, frames written directly), `flash` (FC+0x3c), `shake` (state, wave, phase, elapsed, duration, offsets, amplitudes, periods at FC+0xda70), `frames`, `rand` (the `GetRand` values), `trig` (queue before); expect per frame the fade words FC+0x1c..+0x3c, the 16 shake words, the triggers queued that frame (`new`), plus the `GetSin` / `GetParabolaY` calls (`hooks`; synthetic answers: sin(v) = (v·37 mod 513, taken non-negative) − 256, parabola(a, x, h) = 3a + 5x − 7h) and `rand_used` | `tools/event_oracle.py` `model_screen` |
| `field_hits_vectors.json` | `fforacle.field.sched/1` (family `hits`) | **hit-trigger producers**: `charas` (index `k`, id, layer, x, y, direction +0x18, flag byte +0x49, +0x44 / +0x68 action index / count, state +0x78), `player` (the chara index FC+0x9a68 points at, −1 = outside the table), `dirs` (synthetic `s_MoveDirToMoves`, 16 words), the queue before (`trig`), `calls` ([`active` / `passive`, chara index, direction (passive), the `CheckMovePass` answer]); expect the queue (`trig`, `count`), the `CheckMovePass` calls (layer, x, y, dx, dy) as `hooks`, prints | `tools/event_oracle.py` `model_hits` |
| `field_calls_vectors.json` | `fforacle.field.sched/1` (family `calls`) | a `sched` world (≥ 1 common) whose frames may each start with **one engine call** (`call`: kind, argument; `pass` adds the held keys, the `GetPassFlags` result and the chara's layer / x / y) — `GetResultCommonEvent` / `CheckResultCommonEvent` / `ExecuteCommonEvent` / `CallCommonEvent` (id), `IsSaveEnabled`, `IsDiseaseDamageEnabled`, `CallItemEvent` (n), `GetPassFlagsOfControl` (dir); `k`: the `field_constant.dat` bytes 0x17 / 0x18 / 0x1c / 0x1d / 0x21 / 0x23 / 0x25 as read through GameClass+0x44c90 (word 0x0c = 0x100 and the timer maximum sit in a separate buffer behind FC+0xfbc0 — in the game both pointers hold the same file); expect the `sched` frame snapshots plus `rets` (the call's result: s32, 0 / 1 for the bool calls, u32 pass flags, null for void) — a frame whose call leaves the field ends with `stop` + `after_call` | `tools/event_oracle.py` `model_calls` |
| `effect_lifecycle_vectors.json` | `fforacle.field.effect_lifecycle/1` | **a field event script using image effects** (0x25 / 0x26 / 0x32 / 0x57) with a synthetic effect / animation archive, pool sizes, busy actors and view state; per frame: event PC / wait, live records, the manager's controllers (clock, flags, objects), triggers, borrowed actors, pool free lists, object positions, texture references | `tools/effect_oracle.py` `replay` (`tests/test_effects.py`) |
| `effect_keyframe_vectors.json` | `fforacle.effect.keyframe/1` | **one effect record evaluated over a list of frames**: view, base / target objects, captured positions, nested flag, draw bindings; per frame every layer's 0xb4-byte KeyFrameParam and the ordered `MtxEfcData::Draw` graphics calls. `needs_sine_table` vectors use polar offsets and need the SinToDeg table of your own `.so` (ELF 0x317480) | `tools/effect_oracle.py` `replay_kf` |
| `battle_presentation_vectors.json` | `fforacle.battle.presentation/1` | **what an actor shows** (`docs/formats/battle_presentation.md`), three cases: `presentation_wait` — an actor (sparse `[[offset, hex], …]` patches of the BTLACT bytes SetChrWaitAnim reads), its object (`MtxObjCtrl` patches), BattleClass+0x7dec and an effect list (active / free order, per controller +0x18 / +0x1c / +0x2c, what `EffectPlay` returns); expect the listed actor bytes, the whole object (0x1b8 bytes), the hooks in order (`SetStatusPal`, `EffectPlay` with bank / entry / variant / draw / weapon, `Finalize` / `Initialize` with the controller) and the lists after · `presentation_move` — `MovePos(x, y, frames, end)` on an actor / object, then `frames` × `MtxObjCtrl::Exec`; expect the return and the object after the call and after every exec (the first image in hex, then per frame the changed runs) · `presentation_objlayer` — a synthetic effect record (as `effect_keyframe`) with real objects bound to some layers (`binds`: base / target / shared / fresh) evaluated over a list of frames; expect every bound object's bytes per frame (packed like `move`). `needs_sine_table` as in `effect_keyframe` | `ffd.battle.presentation.replay` (`tests/test_battle_presentation.py`) |

Common envelope: `{schema, about, so_sha256, seed, <records>}`.

## The whole-action schema (`fforacle.battle.action/1`)

```jsonc
{
  "case": "action",
  "kind": "cmd|magic|auto|script|react|solo|backup|stance|escape|phase5|init",
  "driver": "scadule|escape|init",      // absent = "scadule"
  "inputs": [1,1,0,…],                  // escape driver: the Escape button byte per frame
  "state": {                            // the battle before the run
    "rand": [...],                      // the GetRand() queue (Rand(n) = (v & 0x7fffffff) % n)
    "actors": {"0": {"b": <BTLACT byte image, run-length encoded>,
                     "member": <MEMBER_STATUS image>, "hit_by": <slot|null>}, …},
    "items": {...}, "magic": {...}, "monsters": {...}, "commands": {...},
    "bcx": {...},                       // BattleClass scalars (name -> value), non-zero only
    "queues": {...}, "targets": [...], "cur_targets": [...], "alt_targets": [...],
    "extra": {...},                     // pending table, BSC record hooks/offsets, drops, obj flags
    "aux": {                            // what the action layer adds
      "frames": [...],                  // BSC frames (bank, mode, owner, sel, pc, op, …)
      "bsc_image": "<hex>",             // the synthetic bsc.dat the frames index
      "bsc_offsets1": {...}, "move_results": [...], "bag": {...},
      "obj_pos": {...}, "obj_box": {...}, "bcx2": {...}, "escape_held": 0, …
    }
  },
  "expect": {
    "n_frames": 37,                     // frames the ORIGINAL ran before the battle went quiet
    "rand_used": 12,                    // RNG draws consumed
    "hooks": ["SetChrWaitAnim", "MovePos", …],   // every stubbed call, in order, across all frames
    "actors": {"0": {"b": [[off,"hex"],…], "member": [...]}},   // CHANGES against state
    "bcx": {...}, "queues": …, "extra": {...},
    "cur_targets": [...], "targets": [...], "hit_by": {...}, "loot": [gil, item],
    "aux": {"frames": [...], "obj_pos": {...}, "alt": [...], "bcx2": {...},
            "moves_used": 3, "item_calls": [[id, -1]], "escape_held": 0}
  }
}
```

**How another engine consumes it** (no Python required):

1. build a battle from `state` — the actor images are raw BTLACT bytes (field map:
   `battle_resolution.md` §2 / `BTLACT_MAP.md`), so a port that keeps the original layout can
   `memcpy` them; a port with its own structures needs a loader for the fields it models;
2. take RNG values from `state.rand` in order (the engine's own RNG is *not* used for the test);
3. run its scheduler for `expect.n_frames` frames — or, with `driver: "escape"`, its
   `CheckEscape → IsBtlWait → BattleScadule` gate once per entry of `inputs`, writing that
   entry as the Escape button state first; `driver: "init"` runs the encounter-start roll once;
4. compare: every changed actor byte, the BattleClass scalars in `bcx`/`aux.bcx2`, the target /
   resolved / alternate lists, the pending table and BSC frames, the number of RNG draws, and —
   if the engine records them — the ordered hook list.

An engine that does not model presentation can ignore `hooks`, `obj_pos` and `moves_used`, but
then it must also accept that `n_frames` will differ; everything else is gameplay state and must
match exactly.

## Versioning policy

* A schema id is `fforacle.<area>/<major>`. **Adding** a key to `state`, `expect` or `aux` does
  not bump the major (a consumer must ignore keys it does not know); **removing or re-meaning**
  one does.
* The major bump is announced in `CHANGELOG.md` under the release that ships it, and the previous
  id keeps working until the next release at the latest — engines pin the id they support.
* `so_sha256` identifies the binary the vectors were verified against. If a different build ever
  appears, regenerate rather than reinterpret.
* Regeneration is deterministic: same seed + same `.so` ⇒ same file. Always regenerate through
  the tool (`python tools/<x>_oracle.py export-vectors`), never by hand-editing a fixture; the
  exporter refuses to write if the model and the original disagree on any case, and it
  never exports a case in which the original went through a NULL pointer (the action oracle's
  null guard, contradictions #50) — a crash is not a portable expectation.

## Coverage today (2026-09-29)

| contract | vectors | status |
|---|---|---|
| BSC conformance | 2 137 | every opcode and sub-op the VM implements |
| Battle formula conformance | 894 + 24 + 18 | 72 routine families, loaders, equip derivation |
| Command generation | 154 | menu build, Memorandom, Memory pool |
| Job / AP progression | 540 | AddAp, job levels, ability lists, AddExp / LevelUp (EXP clamp, level scan, slot 8, the signed level byte) |
| Shops / money / bag | 120 | buy, sell, quantities, caps |
| Scheduler / status | in the battle file (`sched`, `csint`, `msint`, `atbwait`, `startatb`, `basetimer`, `queue`) | one full pass per vector |
| **Action / reaction / escape** | 150 | whole actions frame by frame, 11 scenario kinds, all three drivers |
| **Auto-battle** | 16 (routine file, case `automode`) | SetAutoModeCommand: the recorded command replayed, spell / item checks, Attack / Defend fallback, pseudo targets (actor-pointer handle = slot + 1, so ≤ 0 for the list pseudo entries −2 all party, −4 all monsters, −6 everyone, −1 none) |
| **Item window / EndBattle** (see also `contract_ffseraph_battle_core.md` §E) | 44 (routine file, cases `result`, `endbattle`, `scene`) | BattleResult steps (drops → AddItem with arguments, the window, the close counter), EndBattle (writeback, victory-only recovery, Venom → Poison, persistent mask, return mode, `ModeChange` argument), BattleScene states 3 / 4 (state switch, IsBtlWait with / without a tap); new optional keys `expect.scene`, `expect.hook_args` |
| **End phases** | 80 (`action_oracle_win_vectors.json`, kind `win`) | BattleScaduleWin from every sub-state (rewards with bonus sums and 32-bit wrap, the EXP split, the AP pool, level-up / job-level / learned-entry messages, fades, BattleMain state 3 / 4), BattleScaduleLose (Game Over rule), BattleScaduleEnd, BattleScaduelTelepo; `aux.win.gc_calls` = AddMoney / AddExp / LevelUp / AddAp / IsMemberAddApEnable / GetJobData / GetPassiveAbilityData with arguments |
| **Screen layers / shakes** | 40 (routine file, cases `shake`, `scrfx`, `bgexec`) + `expect.bcw` in every whole-action vector | ShakeExec RNG draws and sign toggling, ScreenEffectExec flash repeats (incl. negative counts) and fade loops on layers A / C / B, BtlBgExec; whole actions compare BC+0x50..+0x118 (critical area flash, spell flashes, both shakes) |
| **Songs** | (in every whole-action vector) | `aux.side`: both battlefield side tables after the run (CalcBattleFieldParam native) |
| **Fusion** | 60 | CheckInvokeFusion (learned / unlearned, chances, castable / enabled partners, Silence / Toad), the flash and the fused cast |
| **Battle scripts in the action layer** | 120 | every BSC op incl. `JOIN_PARTY` against the BattleClass state (kind `ai`); `resolved` lists may end in `'stale'` (TARGET_LOAD does not clear) |
| **Battle start** | 70 (`action_oracle_initbtl_vectors.json`, kind `initbtl`) | InitBtl as a whole: BTLACT::Init's partial reset, InitBtlPlayerParam (with / without a formation party table), SetBtlEnemyParam (reserve, model 0x42, model-box centre), InitBtlStatus, the formation script's first frame, AppearBtlCharacter (back-attack row flip, walk-in, start statuses), CheckEnemyPosition, SetStartATB, speed tables |
| **Field ↔ battle hand-over** | 180 (`field_handover_vectors.json`) | GetReferenceBattle every type / index; ScriptEncount (signed operands, bank-2 indirection, every flag) + LoadFormation (keep-old-script case, > 8 monsters, party tables); ModeBattlePause every mode (encounter effect, SetWipe, return mode, wait, reload + trigger 8, trigger overflow) |
| **Field hazards** | 180 (`field_hazard_vectors.json`) | poison interval / damage (max HP), damage floors (current HP), KO / Stone / bit13 exclusions, divisor 0, the HP rule incl. revival |
| **Event VM data** | 250 (`field_vm_vectors.json`) | every variable / flag bank incl. the page register and bank-5 specials, SetReferenceFlag clear / set / toggle / invalid, GetReference targets 1–3, 8–10, 0xf, 0x10, 0x12 and invalid, every calc op incl. / and % by 0, ScriptIf with indirection masks and all operators |
| **Subsystem references** | 200 (`field_subref_vectors.json`) | party (player position, party ids, money, learning, Memory), item (record fields, bag count), etc (frame / play-time clock, story bank, save / scene / menu state), map position (chip / event / floor / attributes) |
| **Party-state ops** | 200 (`field_op_vectors.json`) | AddMoney / AddItem operand decoding, member HP / MP / condition by character id or every slot, absolute / relative, indirect operands, repair, full heal (single / all) |
| **Save record** | 12 (`save_record_vectors.json`) | SetGameData on sparse synthetic GameClass images (the record as byte runs + SHA-256, the page register after), GetGameData of each record into a fresh image (every GameClass byte written, the hooks with arguments, one in four rejected by its checksum) |
| **Slot summaries** | 10 (`save_slotinfo_vectors.json`) | LoadSaveSlotInfo: summary words (the saved bag's gil, the chapter scan over the story-bank flags), the saved side's ids and member copies (live fields + ReadMemberData), empty slots, refused version bytes |
| **Suspend record** | 8 (`save_suspend_vectors.json`) | SaveSuspendData end to end (record + resume block + suspend checksum, file offset 0x37ae4), LoadSuspendData into a fresh image (one in three rejected by the record checksum: no resume data loaded) |
| **Party-data ops** | 120 (`field_pdata_vectors.json`) | MoveScript ops 0x6f MergePartyData (gil cap, item merge, SortItem keys over every item class / type / row, learned-table merge), 0x7b memory counters (all / one, absolute / relative, clamps), 0xab, 0x74 encounter effect; every changed GameClass byte (QuickSort's scratch stack excluded), FieldClass +0xfb8c..+0xfba3, the work area, SetMemberEquipStatus calls |
| **Dialog and menu ops** | 250 (`field_dialog_vectors.json`) | MoveScript ops 0x00 (every argument transform), 0x01, 0x02 / 0x30 / 0x31 FieldClass bytes, 0x3b / 0x3c choice setup, the menus 0x16 / 0x51 / 0xaa / 0x6c / 0x76, 0x54, 0x77 / 0x78 waits, 0xa0 / 0xa1 buttons; the frame, FC words, the recorded calls with register and stack arguments |
| **Flow / wait / audio ops** | 250 (`field_flow_vectors.json`) | MoveScript ops 0x2a / 0x2b / 0x2c screen waits, 0x32 / 0x67 waits, 0x34–0x3a audio and map-header bytes (BGM id cap), 0x57 end, 0x66 CallEvent (indirect operands, unknown events), 0x75; the script frame's 17 words, FC words, the work area, the recorded SetFade / ScriptShake / EventIDToIndex / sound calls |
| **Progression ops** | 200 (`field_prog_vectors.json`) | MoveScript ops 0x09 (every equip / unequip path and the hands rule), 0x0b, 0x0d / 0x0e (member and bag tables, bounds), 0x6d, 0x73 (enable bit, clamps, all members), 0x7c (party / single, absolute / relative, SetLV EXP table and caps); every changed GameClass byte, the work area, the recorded SetJobStatus / InitMemberAbilitySlot / ChangeJob / Equip / UnEquip / AddItem calls |
| **VM data ops** | 200 (`field_vmop_vectors.json`) | MoveScript ops 0x03 (six indirect operands, every reference target), 0x04, 0x06 timer (all modes), 0x3f / 0x40 jumps (Rand), 0x5e DungeonReset argument order, 0x6b BulkSetVars (every bank incl. specials and invalid), 0x6e fog colour, 0x70 app-flag masks; the work area, the script frame, FieldClass bytes 0..11 and +0xf9d0, GameClass +0x25348..54 / +0x3447c |
| **Side / bag switch** | 150 (`field_side_vectors.json`) | op 0x71 every flag combination, sides 0..2 (empty parties), bags 0..5 with the table pointers, the SetControlMember call |
| **Party table** | 200 (`field_party_vectors.json`) | entry lists, whole lineups (duplicates, −1), joins / leaves with every slot rule and indirect operand, PartyMemberAway revivals, control-slot updates |
| **Field effect lifecycle** | 200 | wait-15 release, hangs, auto-release, 0x26, 0x32, actor / pool exhaustion, screen / tile / wrapped coordinates, animation and image layers (effects the original crashes on are excluded) |
| **Effect layer evaluation + draw** | 150 | all 8 channels, layer kinds 1/3/4/5/7, loops, key search, interpolation, anchors, polar offsets (85 need the sine table), child layers, flips, colours |
| **Battle presentation** (2026-10-12) | 600 (`battle_presentation_vectors.json`) | resting poses 0 / 1 / 3 / 9 / 10 / 13 and the lock, facing and the mirrored side, the run-away pose, the status overlay priority, the status effect's start and release (list surgery); MovePos (signed dx, \|dx\|/12, jumps, end poses, the turn rule) + MtxObjCtrl::Exec (fused steps, the one-frame drawn lag); SetViewParam's writes into bound objects (position with anchors and parent chains, colour, rotation, scale, animation id / time / facing / draw, the immediate UpdateParam) — 99 objlayer vectors need the sine table |

Gaps an engine should know about: chain explosion is not
modelled (the model raises, so no vector covers them); states in which the original dereferences NULL (§8.9.6 "stale bit2")
are excluded; `BattleScaduleWin/Lose/End` internals are out of scope, and the frame
*rate* is not part of the contract — only frame counts.

## Pinned checkpoint for FFSeraph (FFOracle 0.13.0, 2026-10-01)

The field / event vectors FFSeraph should consume, with their SHA-256 (the fixture file bytes),
all shipped in **FFOracle 0.13.0** (tag `v0.13.0`); `contract_ffseraph_event_vm.md` §D says which
first appeared in 0.11.1 / 0.12.0 / 0.13.0.

| file | schema / family | records | SHA-256 |
|---|---|---|---|
| `field_dialog_vectors.json` | `fforacle.field.vm/1` dialog | 250 | `c09a85bd183b3788e21feb45189d3e38499d595c16cd9b5b6e69bddcfe54cad5` |
| `field_evref_vectors.json` | `fforacle.field.sched/1` evref | 300 | `bb8dec3d15933f345779518281ca5ef1a663b48384a2b8730e6f7a1d22cff495` |
| `field_flow_vectors.json` | `fforacle.field.vm/1` flow | 250 | `d034731d73ee7563c7ec72c8c95378a412af8d8ecbdc3181a6eb73bc8aabe287` |
| `field_frame_vectors.json` | `fforacle.field.sched/1` frame | 231 | `69d56ff0b2900832de596c6e9bd3c402b0469cf6631ce6fcb676bcf87255e0ae` |
| `field_handover_vectors.json` | `fforacle.field.handover/1` encount/getref/pause | 180 | `4dd0385510249275cc59ebd026cc0843241304ee8ef6818c57f4c233ab2f0586` |
| `field_hazard_vectors.json` | `fforacle.field.hazards/1` floor/poison/sethp | 180 | `b9671600916409051aa35c8045d73995a7ec9656da8bbba5fc8a971fcf19f641` |
| `field_hits_vectors.json` | `fforacle.field.sched/1` hits | 300 | `9726e69d11c17cfcf90910814a229f86cf1b597ed8cafbb569aa1f29db60c0ca` |
| `field_mapinfo_vectors.json` | `fforacle.field.sched/1` mapinfo | 200 | `b56349475970aaa6dde6d76db76c3b7cd45ed5b7ce32afb82c9bbb77647d5886` |
| `field_message_vectors.json` | `fforacle.field.sched/1` message | 300 | `3250458e292cb385c9f4e8bdaea7878fdd1272fa8b729d789476d3e55ed7b462` |
| `field_op_vectors.json` | `fforacle.field.vm/1` op | 200 | `e400d35a5e2a6d925bc324f8f730a5d64ebdd57a13ad9faf0d4ca8f090be8206` |
| `field_party_vectors.json` | `fforacle.field.vm/1` party | 200 | `654099e329a986cc07e43075f668a57c1833d3decc36934df5928e258c48c812` |
| `field_pdata_vectors.json` | `fforacle.field.vm/1` pdata | 120 | `d390eb54cb4432957fcf50cb4665aa6f0c03f87dfe1d9134850260aa4c6116b5` |
| `field_prog_vectors.json` | `fforacle.field.vm/1` prog | 200 | `a9b722c540d5a7ea0268bb36ccea074708b72dbe9c2c946bb68efd87fb1b5880` |
| `field_calls_vectors.json` | `fforacle.field.sched/1` calls | 237 | `e287d2300afe1a9b4a0dee9612abb12949b23d68578bbce8b12e9fd26baf8012` |
| `field_producers_vectors.json` | `fforacle.field.sched/1` producers | 300 | `4e92f9ff57f088aef831dc74f7cba4a363af669037fd96bf1fc4e144ddbe8671` |
| `field_reload_vectors.json` | `fforacle.field.sched/1` reload | 140 | `f3787ce9e362cf165eeadf361791a424b27c634b9d80be5ca7b9c841717c31df` |
| `field_sched_vectors.json` | `fforacle.field.sched/1` sched | 217 | `b836515913ecfd679cd26680d202aae64bb5ae656957714a039be82134b08c7d` |
| `field_screen_vectors.json` | `fforacle.field.sched/1` screen | 300 | `6d146b25b19f0c67a900ecb2ec3436b4f25692c03d7f85d0bc94fbf32e125db4` |
| `field_sentence_vectors.json` | `fforacle.field.sched/1` sentence | 300 | `e452fd5c4b62deaec48945b9c146349143a456e011c158b4c79c1afb24f0c0a1` |
| `field_select_vectors.json` | `fforacle.field.sched/1` select | 300 | `d4fdaf87d3a116437fe33f33cb50c9ff9472d9f159090782aa7e82ceaf910167` |
| `field_scene_vectors.json` | `fforacle.field.sched/1` scene | 200 | `c7cae8309fb0684163556d26afafb35f6e62c6f8f6c1639e99bac33b25abc2a2` |
| `field_side_vectors.json` | `fforacle.field.vm/1` side | 150 | `e7cc3d28b62f582ae55f8e0aaf7d1caa505d2e000b67f12095825bf02a5c91a6` |
| `field_subref_vectors.json` | `fforacle.field.vm/1` subref | 200 | `d3312c4b04d702d1c4bccb114ad3b1d95853b6a0d184b5612752ca90b587feb0` |
| `field_vm_vectors.json` | `fforacle.field.vm/1` calc/flag/if/ref/var | 250 | `533acfe0b61b3c2370088f05704e6921256966932da34e319d29f413c4d7d227` |
| `field_vmop_vectors.json` | `fforacle.field.vm/1` vmop | 200 | `aa99b35a7db6dbf58bd8cf0077a6282c2fb7a79b60df53a5b133ce3a2a0e5227` |
| `effect_lifecycle_vectors.json` | `fforacle.field.effect_lifecycle/1`  | 200 | `ada7d9a44f788020d1a4d8c2030f598a1d5087176950dc2274bb6dc305aa3284` |

All verified against `libjniproxy.so` SHA-256 `4c6dec4cec9cb58dddcb85a7dd70e289356d55564902949da2a21844b38ef93e`.

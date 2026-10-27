"""FFL Mobile (DoCoMo i-appli, 2010–2011) — executable specification.

The Mobile game is the original *Final Fantasy Legends: Warriors of Light and
Darkness*; the Android *Final Fantasy Dimensions* engine is a C++ port of its
Java code (the battle actor struct keeps the Java object's field order). The
Android port stays the authority for FFSeraph / FFSmith; this package
preserves the Mobile behaviour and records where it differs.

Modules
-------
:mod:`ffd.mobile.jvm`      JVM-oracle client (runs the user's own jar under stub DoJa classes)
:mod:`ffd.mobile.symbols`  obfuscated identities <-> decompile names <-> meaning
:mod:`ffd.mobile.rng`      ``java.util.Random`` + ``GameClass.Rand``
:mod:`ffd.mobile.tables`   boot_data record tables exactly as the jar reads them
:mod:`ffd.mobile.saves`    scratchpad header, save slots, resume record
:mod:`ffd.mobile.progression` SetJobStatus, equipment totals, innate slots, AddAp
:mod:`ffd.mobile.battle`   battle resolution routines (class_16 / ``c``)
:mod:`ffd.mobile.maps`     map records, the loader's fields, capk.dat
:mod:`ffd.mobile.events`   the event VM opcode table (class_10.method_482)
:mod:`ffd.mobile.field_vm` the event VM data layer and data / flow ops
:mod:`ffd.mobile.shops`    op 0x4f and the shop rules
:mod:`ffd.mobile.text`     sysmes.dat and its tags
:mod:`ffd.mobile.bsc`      Mobile bsc.dat (container + opcode deltas)
:mod:`ffd.mobile.xplat`    Mobile <-> Android struct mapping and model differential
:mod:`ffd.mobile.fuzz`     input generators (oracle, differential, Workbench)
:mod:`ffd.mobile.vectors`  replay of the jar-recorded fixtures

The field screen (docs/formats/mobile_graphics.md §9; ``tools/mobile_screen_oracle.py``):

:mod:`ffd.mobile.draw_queue`   the draw queue (class_0) and the display list it becomes
:mod:`ffd.mobile.field_screen` fades, flash, shake, damage tint, the encounter transition
:mod:`ffd.mobile.display`      class_18 pictures as DoJa calls; the far backdrop
:mod:`ffd.mobile.field_layers` the tile layers: scroll, dirty cells, ring buffers
:mod:`ffd.mobile.field_charas` field charas on the 2D field: position, order, wading
:mod:`ffd.mobile.world_map`    the 3D world map: camera, fog, ground, billboards
:mod:`ffd.mobile.palette_fx`   palette fades (ops 0x27..0x29), blends and cycling
:mod:`ffd.mobile.field_frame`  the frame, the encounter capture, the view switch, transitions
:mod:`ffd.mobile.screen_vectors` replay of tests/fixtures/mobile_screen_vectors.json

Verification: ``tools/mobile_oracle.py`` and ``tools/mobile_screen_oracle.py``
(docs/development/jvm_oracle.md).
Spec and deltas: docs/formats/mobile_runtime.md, docs/formats/mobile_graphics.md.
"""

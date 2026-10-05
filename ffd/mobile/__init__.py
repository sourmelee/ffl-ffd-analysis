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

Verification: ``tools/mobile_oracle.py`` (docs/development/jvm_oracle.md).
Spec and deltas: docs/formats/mobile_runtime.md.
"""

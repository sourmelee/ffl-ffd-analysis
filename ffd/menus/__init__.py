"""Menu gameplay rules of the original Android game: what the field menus *do* to the game
state (as opposed to :mod:`ffd.ui`, which holds what they look like).

* :mod:`ffd.menus.equip` — the equipment rules: what may be equipped where, equipping and
  unequipping through the bag, *Remove all*, *Optimal*, the equipment list and its sort
  orders, the stat preview, the Equip screen, and the battle *Equip* command's list.

* :mod:`ffd.menus.use` — field item and magic use, the Item, Magic and Memory screens.
* :mod:`ffd.menus.ability` — the ability cells, the Ability, Job and Formation screens.
* :mod:`ffd.menus.help` — the Help screen (the help table, the column list, a column's text,
  leaving) and the touch layer every menu screen runs on (``MoveWidget``, ``ResetWidget``).

Every routine is checked byte-for-byte against the original ARM code (``tools/menu_oracle.py``,
``use_oracle.py``, ``ability_oracle.py``, ``help_oracle.py``; vectors
``tests/fixtures/menu_*_vectors.json``, schemas ``fforacle.menus.*/1``).  Specs:
``docs/formats/equipment.md``, ``field_use.md``, ``ability_job.md``, ``help.md``.
"""

"""Ports: Mobile assets into the Android data set (and from there into FFSeraph and FFSmith).

One pipeline, three outputs (decided 2026-10-05):

* a **port set** (:mod:`.model`, JSON) lists Mobile assets to bring over, each with the
  conversion choices ("how") and its Android target (replace an id, or add a new one);
* :mod:`.convert` turns each item into Android-format files (the raw container the OBB
  holds: ICP / INP / PNG, plus the PNG an extracted ``proper_obb`` folder holds);
* :mod:`.build` writes them out: a repacked ``main.obb`` for the Android game, a merged
  ``proper_obb``-style folder for FFSeraph, or an FFSmith bundle baked from the merged set.

Mobile sources are the chapter scratchpads plus the Mobile-format packs the Android OBB
still carries (``bg.dat``, ``bganm.dat``, ``bip.dat``, ``feimg.dat`` — the complete
Mobile set of battle backgrounds, 20 ids; see :mod:`.sources`).

Pixel art is only ever scaled by whole numbers with nearest neighbour; anything that does
not fit is placed, cropped or padded, never resampled.
"""

from .model import PortItem, PortSet, KINDS, load_portset, save_portset  # noqa: F401,E501

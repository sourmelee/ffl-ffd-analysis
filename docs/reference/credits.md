# Credits and research sources

[Documentation home](../README.md) · [Toolkit README](../../README.md)

## Tools used in the project

- **[Colmines92's `FFDimensionsTool`](https://github.com/Colmines92)** — Windows GUI extractor for the Android `.obb`. Output of `FFDimensionsTool` in "proper" mode is the byte-for-byte reference target for `ffd.containers.obb`. The `proper_obb/` folder in the project tree was produced by this tool.
- **YYCHR** — a free tile/graphics editor (originally built for NES ROM hacking). YYCHR was the stepping stone used to manually figure out the mobile sprite layout before it could be parsed programmatically: drop in a raw `.dat` blob, scrub through bit-depths and tile widths, and the structure becomes visible by eye. PowerPanda's sprite research (see Source material below) was carried out by hand in YYCHR before being formalised into the parsers in `ffd/sprites/` and `ffd/images/ic.py`.

## Source material

- **Mobile `.sp` scratchpad extraction & Java research** — **GuyPerfect** was the first to successfully extract the original `.dat` files from the Mobile version's `.sp` scratchpads, cracking the DoCoMo FOMA container format that had previously kept those assets sealed. From there, GuyPerfect did the extensive research on the decompiled Java classes (`class_16.java::method_785`, `class_20.java::method_940`, etc., all in `Mobile/Decompiled_Java_Classes/`) that identified what each `.dat` actually contained — boot data sections, item/job/monster records, message tables, map chunks, the whole layout. Every mobile-side parser in this toolkit builds on that foundation.
- **Mobile spritesheet structure & rendering** — **PowerPanda** did the original graphical research on how mobile spritesheets are laid out in `chpk.dat` / `cpk*.dat` / `mpk*.dat` and how the engine renders them. This was painstaking manual work done in **YYCHR** — scrubbing through bit-depths, tile sizes, and palette offsets in the raw `.dat` blobs by eye until the structure resolved. The sprite-container parser (`ffd/sprites/container.py`) and the `ic` image format decoder + renderer (`ffd/images/ic.py`) trace directly to that work.
- Together, GuyPerfect's `.sp` extraction breakthrough plus the Java analysis, combined with PowerPanda's sprite-layout research, are what **made asset extraction from the Mobile version a reality**. Before this work, the mobile build was effectively a black box; afterwards, every `.dat` file inside it can be parsed, sliced, and rendered.
- **`libjniproxy.so` decompilation** — the Android engine port. Most map / animation / event findings cite line numbers in `Decomp/Functions/libjniproxy_c.c`.

## Acknowledgements

The toolkit itself was developed largely through AI-assisted means. Claude, Codex, GitHub Copilot and Gemini were used at varying degrees throughout its development, coupled with manual work, cleanup, assessment, testing and research. Engine references in docstrings cite the decompiled sources directly so future debuggers can chase any claim back to its primary source.

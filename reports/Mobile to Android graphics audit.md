# Mobile-to-Android graphics audit

[Report index](README.md) · [Documentation home](../docs/README.md)

Compared `Android/proper_obb_mobile` with `Android/proper_obb` on 2026-11-12. The audit compared decoded dimensions, alpha, and visible RGB. For textures that FFSeraph loads from `.dat` before `.png`, the active `.dat` was compared. The original Android raw texture resolved two comparisons with truncated loose PNGs.

**838 shared graphics have different artwork. 1,299 retain the same artwork or placeholder.** All 2,137 Android graphics have a corresponding file in the Mobile-output folder. Three extra effect textures appear only in the Mobile-output folder.

| Graphic family | Different | Same | Mobile-output only |
| --- | ---: | ---: | ---: |
| Character sheets | 433 | 208 | 0 |
| Monster sprites | 114 | 493 | 0 |
| Map tilesets | 51 | 120 | 0 |
| Battle backgrounds | 45 | 2 | 0 |
| Weapons | 193 | 0 | 0 |
| Other effect textures | 0 | 450 | 3 |
| Field textures | 0 | 11 | 0 |
| System UI | 2 | 2 | 0 |
| Standalone images | 0 | 13 | 0 |

## Confirmed gaps

- **Monster sprites.** 138 unchanged variants have a direct donor in the six available Mobile scratchpads. The same named monster ID requests the same model and palette in both games, and the Mobile image exists at that palette index. Comparing the visible artwork after 2× scaling and trimming transparent borders confirmed a visual difference for every target in this set.
- **Map tilesets.** 13 unchanged sheets have an approved automatic FFOracle recipe that replays successfully. Three more have approved opt-in or map-scoped recipes. Two converted sheets, `mc17_0` and `mc27_0`, differ from their current approved recipes both with and without Android backfill.
- **Battle effects.** `btlefc_sp.dat` and `btlanm_sp.dat` are byte-identical across the folders. Of 643 nonempty Android battle-effect records, 192 have a Mobile source linked by the spell tables. Another 236 share a record ID with an available Mobile record and need identity review. For example, Android effect `1:102` is linked by spell 124 to Mobile `1:17`, palette 2 in Chapter 3.
- **Field textures and title.** All six `feimg3_0`–`3_2` and `feimg4_0`–`4_2` sky and cloud textures still use Android art. All six corresponding Mobile palettes exist in Chapter 3. Mobile sky is 240×160 versus Android 320×120, and Mobile clouds are 144×72 versus Android 142×96. `TitleLogo.png` also remains Android. Mobile `img_etc.dat` entry 1 contains the title artwork in separate pieces, so it needs the correct layout and animation binding. See [Mobile graphics formats](../docs/formats/mobile_graphics.md).
- **Battle backgrounds.** `btlbg10_1` and `btlbg11_2` are the only two original backgrounds. The Mobile sources for models 10 and 11 have one and two palettes respectively. Comparing the corresponding Android images found a simple color mapping for most of `btlbg10_1`. `btlbg11_2` has more extensive color changes and needs a visual fit.
- **Character sheets.** 208 match the Android artwork. The separate 53-sheet overlay (`Character fixes.json`, a generated artifact not distributed here) addresses 53 of them, leaving 155 outside the overlay. 63 have a Mobile image at the same model and palette. 37 of those also match a Mobile map event by map ID, event ID, tile coordinates, model, and palette.

## Graphics already present in the Mobile output

- All 193 weapon `.dat` textures reproduce FFOracle’s Mobile weapon output exactly. The same-named loose PNGs are original Android files. FFSeraph selects the `.dat` first. The nine weapon-animation records are part of the unchanged `btlanm_sp.dat` archive. See [weapon port format](../docs/development/ports.md).
- The three additional `efcimg2_1000_0`, `efcimg2_1001_0`, and `efcimg2_1002_0` textures are present in the Mobile output. No binding to those texture IDs was found in the shipped effect and animation archives.
- `sysimg0_0`, `sysimg1_0`, and `sysanm.dat` have changes from the existing battle UI work. Menu-item icons and other UI regions remain outside that conversion. `sysimg2_0` and `sysimg3_0` are unchanged. See [battle UI port scope](../docs/development/ports.md).

## Tilesets with reviewed recipes

Each of these still matches the Android pixels. I replayed the recipe against its recorded Mobile sources and Android reference and verified the resulting texture.

| Target | Recipe | Scope | Source |
| --- | --- | --- | --- |
| `mc0_2.png` | MC0_2 original Mobile world-map water | Opt-in | Chapter3, `CPK[0]` palette 2 |
| `mc1_2.png` | MC1_2 approved Mobile world-map water | Opt-in | Chapter5, `CPK[1]` palette 5 |
| `mc13_3.png` | MC13_3 fitted Mobile sunset terrain | Automatic | Chapter4, `CPK[13]` palette 0 |
| `mc19_0.png` | MC19_0 native Mobile interior palette 0 | Automatic | Chapter3, `CPK[19]` palette 0 |
| `mc25_1.png` | MC25_1 Mobile shoreline cycles | Automatic | Chapter5, `CPK[25]` palette 1 |
| `mc32_1.png` | MC32_1 native Mobile cave palette 1 | Automatic | Chapter4, `CPK[32]` palette 1 |
| `mc32_2.png` | MC32_2 native Mobile cave palette 2 | Automatic | Chapter5, `CPK[32]` palette 2 |
| `mc44_1.png` | MC44_1 fitted Mobile teal sky | Automatic | Chapter1, `CPK[44]` palette 0 |
| `mc49_2.png` | MC49_2 native Mobile cave companion | Automatic | Chapter5, `CPK[49]` palette 2 |
| `mc54_0.png` | MC54 ship fittings and cannon | Automatic | Chapter3, `CPK[35]` palette 0 / Chapter1, `CPK[21]` palette 0 / Chapter1, `CPK[10]` palette 0 |
| `mc58_0.png` | MC58 original Mobile forest | Automatic | Chapter3, `CPK[24]` palette 0 |
| `mc58_1.png` | MC58_1 sepia shade ramps | Automatic | Chapter3, `CPK[24]` palette 1 / Chapter3, `CPK[24]` palette 0 / Chapter3, `CPK[24]` palette 2 |
| `mc59_0.png` | MC59 ship, Mobile ladder and matched gold rail | Automatic | Chapter3, `CPK[35]` palette 0 / Chapter1, `CPK[21]` palette 0 / Chapter1, `CPK[10]` palette 0 |
| `mc74_0.png` | MC74_0 sepia shade ramps | Automatic | Chapter3, `CPK[24]` palette 1 / Chapter3, `CPK[24]` palette 0 / Chapter3, `CPK[24]` palette 2 |
| `mc75_0.png` | MC75 Rift terrain, maps 2500 | Reviewed map records 12:4:2500 and 15:0:2500 | Chapter4, `CPK[13]` palette 0 / ChapterGladiatorHall, `CPK[63]` palette 0 |
| `mc75_1.png` | MC75_1 sepia shade ramps | Automatic | Chapter3, `CPK[24]` palette 1 / Chapter3, `CPK[24]` palette 0 / Chapter3, `CPK[24]` palette 2 |

Three additional sheets already match their current recipes with Android backfill enabled (`mc5_0`, `mc35_0`, `mc55_0`). `mc36_0` and `mc44_2` match the recipe without backfill. `mc9_0` differs from the alternative approved for map `0:0:200`. See [tileset recipes and scope](../docs/development/tileset_recipes.md).

Ten other unchanged tilesets have an explicit mapping to an available native Mobile palette. These mappings identify source candidates. They still need cell and animation comparison before replacing a shared texture.

| Target | Explicit Mobile mapping |
| --- | --- |
| `mc1_1.png` | Chapter 5, `CPK[1]` palette 1 |
| `mc1_3.png` | Chapter 5, `CPK[1]` palette 3 |
| `mc7_1.png` | Chapter 3, `CPK[7]` palette 1 |
| `mc8_2.png` | Chapter 5, `CPK[49]` palette 2 |
| `mc9_1.png` | Chapter 4, `CPK[9]` palette 1 |
| `mc13_1.png` | Chapter 4, `CPK[13]` palette 1 / Chapter 5, `CPK[13]` palette 1 |
| `mc14_1.png` | Chapter 5, `CPK[14]` palette 1 |
| `mc24_1.png` | Chapter 3, `CPK[24]` palette 1 |
| `mc24_2.png` | Chapter 3, `CPK[24]` palette 2 |
| `mc25_2.png` | Chapter 5, `CPK[25]` palette 2 |

## Direct monster donors

Each row lists one verified chapter witness. The named monster ID selects the same model and palette in the Android and Mobile boot tables.

| Android target | Mobile donor | Monster ID |
| --- | --- | ---: |
| `mon0_1.png` | Prologue, `ene[0]` palette 1 | 30 |
| `mon0_2.png` | Chapter 3, `ene[0]` palette 2 | 79 |
| `mon0_4.png` | Chapter 5, `ene[0]` palette 4 | 219 |
| `mon1_1.png` | Prologue, `ene[1]` palette 1 | 34 |
| `mon1_3.png` | Chapter 3, `ene[1]` palette 3 | 123 |
| `mon1_5.png` | Chapter 4, `ene[1]` palette 5 | 177 |
| `mon2_1.png` | Prologue, `ene[2]` palette 1 | 31 |
| `mon2_4.png` | Chapter 4, `ene[2]` palette 4 | 205 |
| `mon2_5.png` | Chapter 3, `ene[2]` palette 5 | 145 |
| `mon2_6.png` | Chapter 4, `ene[2]` palette 6 | 211 |
| `mon2_7.png` | Chapter 5, `ene[2]` palette 7 | 232 |
| `mon3_1.png` | Chapter 3, `ene[3]` palette 1 | 73 |
| `mon3_3.png` | Chapter 3, `ene[3]` palette 3 | 142 |
| `mon4_1.png` | Prologue, `ene[4]` palette 1 | 19 |
| `mon4_2.png` | Chapter 3, `ene[4]` palette 2 | 100 |
| `mon4_3.png` | Chapter 3, `ene[4]` palette 3 | 139 |
| `mon4_4.png` | Chapter 5, `ene[4]` palette 4 | 250 |
| `mon4_5.png` | Chapter 5, `ene[4]` palette 5 | 244 |
| `mon5_1.png` | Prologue, `ene[5]` palette 1 | 20 |
| `mon5_2.png` | Prologue, `ene[5]` palette 2 | 56 |
| `mon5_3.png` | Chapter 5, `ene[5]` palette 3 | 225 |
| `mon5_4.png` | Chapter 4, `ene[5]` palette 4 | 198 |
| `mon5_5.png` | Chapter 5, `ene[5]` palette 5 | 255 |
| `mon6_1.png` | Prologue, `ene[6]` palette 1 | 21 |
| `mon6_2.png` | Chapter 4, `ene[6]` palette 2 | 178 |
| `mon8_1.png` | Prologue, `ene[8]` palette 1 | 59 |
| `mon9_1.png` | Chapter 4, `ene[9]` palette 1 | 160 |
| `mon9_2.png` | Chapter 4, `ene[9]` palette 2 | 201 |
| `mon10_1.png` | Chapter 4, `ene[10]` palette 1 | 174 |
| `mon10_2.png` | Chapter 3, `ene[10]` palette 2 | 78 |
| `mon10_4.png` | Chapter 3, `ene[10]` palette 4 | 148 |
| `mon11_2.png` | Chapter 5, `ene[11]` palette 2 | 221 |
| `mon12_1.png` | Chapter 4, `ene[12]` palette 1 | 175 |
| `mon12_2.png` | Chapter 4, `ene[12]` palette 2 | 155 |
| `mon13_1.png` | Chapter 4, `ene[13]` palette 1 | 176 |
| `mon14_1.png` | Prologue, `ene[14]` palette 1 | 37 |
| `mon14_2.png` | Chapter 3, `ene[14]` palette 2 | 121 |
| `mon14_3.png` | Chapter 5, `ene[14]` palette 3 | 258 |
| `mon15_1.png` | Chapter 5, `ene[15]` palette 1 | 233 |
| `mon15_5.png` | Chapter 4, `ene[15]` palette 5 | 173 |
| `mon16_1.png` | Chapter 3, `ene[16]` palette 1 | 84 |
| `mon16_2.png` | Chapter 5, `ene[16]` palette 2 | 222 |
| `mon17_2.png` | Chapter 3, `ene[17]` palette 2 | 131 |
| `mon18_1.png` | Prologue, `ene[18]` palette 1 | 49 |
| `mon18_2.png` | Chapter 3, `ene[18]` palette 2 | 74 |
| `mon18_4.png` | Chapter 5, `ene[18]` palette 4 | 241 |
| `mon19_1.png` | Prologue, `ene[19]` palette 1 | 60 |
| `mon19_3.png` | Chapter 4, `ene[19]` palette 3 | 168 |
| `mon20_1.png` | Chapter 5, `ene[20]` palette 1 | 106 |
| `mon20_2.png` | Chapter 4, `ene[20]` palette 2 | 204 |
| `mon21_1.png` | Prologue, `ene[21]` palette 1 | 62 |
| `mon21_3.png` | Chapter 5, `ene[21]` palette 3 | 231 |
| `mon23_1.png` | Chapter 4, `ene[23]` palette 1 | 203 |
| `mon24_3.png` | Chapter 5, `ene[24]` palette 3 | 234 |
| `mon25_1.png` | Chapter 4, `ene[25]` palette 1 | 190 |
| `mon25_2.png` | Chapter 4, `ene[25]` palette 2 | 170 |
| `mon25_4.png` | Chapter 3, `ene[25]` palette 4 | 136 |
| `mon25_5.png` | Chapter 5, `ene[25]` palette 5 | 236 |
| `mon26_1.png` | Chapter 3, `ene[26]` palette 1 | 110 |
| `mon26_3.png` | Chapter 3, `ene[26]` palette 3 | 128 |
| `mon26_4.png` | Chapter 3, `ene[26]` palette 4 | 149 |
| `mon27_1.png` | Chapter 3, `ene[27]` palette 1 | 130 |
| `mon27_2.png` | Chapter 5, `ene[27]` palette 2 | 252 |
| `mon28_3.png` | Prologue, `ene[28]` palette 3 | 23 |
| `mon28_4.png` | Chapter 3, `ene[28]` palette 4 | 107 |
| `mon29_1.png` | Chapter 5, `ene[29]` palette 1 | 226 |
| `mon29_3.png` | Prologue, `ene[29]` palette 3 | 38 |
| `mon29_5.png` | Chapter 4, `ene[29]` palette 5 | 191 |
| `mon30_1.png` | Chapter 4, `ene[30]` palette 1 | 202 |
| `mon32_1.png` | Chapter 4, `ene[32]` palette 1 | 188 |
| `mon33_1.png` | Chapter 3, `ene[33]` palette 1 | 72 |
| `mon34_1.png` | Chapter 4, `ene[34]` palette 1 | 163 |
| `mon35_1.png` | Chapter 3, `ene[35]` palette 1 | 125 |
| `mon35_2.png` | Chapter 5, `ene[35]` palette 2 | 214 |
| `mon35_4.png` | Chapter 5, `ene[35]` palette 4 | 227 |
| `mon36_1.png` | Chapter 3, `ene[36]` palette 1 | 115 |
| `mon36_4.png` | Chapter 3, `ene[36]` palette 4 | 127 |
| `mon36_5.png` | Chapter 5, `ene[36]` palette 5 | 239 |
| `mon37_1.png` | Chapter 3, `ene[37]` palette 1 | 140 |
| `mon38_1.png` | Chapter 4, `ene[38]` palette 1 | 200 |
| `mon41_1.png` | Prologue, `ene[41]` palette 1 | 66 |
| `mon41_2.png` | Chapter 3, `ene[41]` palette 2 | 119 |
| `mon41_3.png` | Chapter 3, `ene[41]` palette 3 | 143 |
| `mon41_5.png` | Chapter 4, `ene[41]` palette 5 | 180 |
| `mon48_1.png` | Prologue, `ene[48]` palette 1 | 54 |
| `mon48_4.png` | Chapter 5, `ene[48]` palette 4 | 251 |
| `mon49_2.png` | Chapter 3, `ene[49]` palette 2 | 129 |
| `mon49_3.png` | Chapter 3, `ene[49]` palette 3 | 152 |
| `mon50_1.png` | Prologue, `ene[50]` palette 1 | 15 |
| `mon50_2.png` | Chapter 3, `ene[50]` palette 2 | 81 |
| `mon50_4.png` | Chapter 4, `ene[50]` palette 4 | 199 |
| `mon52_2.png` | Chapter 5, `ene[52]` palette 2 | 224 |
| `mon52_3.png` | Chapter 4, `ene[52]` palette 3 | 156 |
| `mon52_4.png` | Chapter 5, `ene[52]` palette 4 | 223 |
| `mon52_5.png` | Chapter 4, `ene[52]` palette 5 | 208 |
| `mon54_1.png` | Chapter 5, `ene[54]` palette 1 | 247 |
| `mon55_2.png` | Chapter 4, `ene[55]` palette 2 | 183 |
| `mon56_3.png` | Chapter 3, `ene[56]` palette 3 | 124 |
| `mon56_4.png` | Prologue, `ene[56]` palette 4 | 53 |
| `mon56_5.png` | Chapter 4, `ene[56]` palette 5 | 182 |
| `mon57_1.png` | Prologue, `ene[57]` palette 1 | 67 |
| `mon57_2.png` | Chapter 3, `ene[57]` palette 2 | 85 |
| `mon57_3.png` | Chapter 4, `ene[57]` palette 3 | 185 |
| `mon57_4.png` | Chapter 3, `ene[57]` palette 4 | 141 |
| `mon57_5.png` | Chapter 4, `ene[57]` palette 5 | 197 |
| `mon59_1.png` | Chapter 3, `ene[59]` palette 1 | 75 |
| `mon59_2.png` | Chapter 5, `ene[59]` palette 2 | 246 |
| `mon59_3.png` | Chapter 4, `ene[59]` palette 3 | 192 |
| `mon60_1.png` | Chapter 4, `ene[60]` palette 1 | 207 |
| `mon63_2.png` | Chapter 3, `ene[63]` palette 2 | 135 |
| `mon63_3.png` | Chapter 5, `ene[63]` palette 3 | 212 |
| `mon68_1.png` | Chapter 3, `ene[68]` palette 1 | 88 |
| `mon68_2.png` | Chapter 5, `ene[68]` palette 2 | 243 |
| `mon68_3.png` | Chapter 5, `ene[68]` palette 3 | 253 |
| `mon69_1.png` | Chapter 4, `ene[69]` palette 1 | 171 |
| `mon69_2.png` | Chapter 5, `ene[69]` palette 2 | 86 |
| `mon71_1.png` | Prologue, `ene[71]` palette 1 | 40 |
| `mon71_2.png` | Prologue, `ene[71]` palette 2 | 44 |
| `mon71_4.png` | Chapter 3, `ene[71]` palette 4 | 138 |
| `mon73_1.png` | Chapter 5, `ene[73]` palette 1 | 254 |
| `mon74_1.png` | Prologue, `ene[74]` palette 1 | 92 |
| `mon74_2.png` | Chapter 5, `ene[74]` palette 2 | 249 |
| `mon75_1.png` | Chapter 4, `ene[75]` palette 1 | 189 |
| `mon77_4.png` | Chapter 5, `ene[77]` palette 4 | 242 |
| `mon79_2.png` | Prologue, `ene[79]` palette 2 | 55 |
| `mon90_1.png` | Prologue, `ene[90]` palette 1 | 50 |
| `mon100_1.png` | Chapter 3, `ene[100]` palette 1 | 122 |
| `mon100_2.png` | Chapter 4, `ene[100]` palette 2 | 164 |
| `mon101_1.png` | Chapter 4, `ene[101]` palette 1 | 154 |
| `mon102_1.png` | Chapter 4, `ene[102]` palette 1 | 181 |
| `mon107_1.png` | Chapter 4, `ene[107]` palette 1 | 210 |
| `mon108_1.png` | Chapter 5, `ene[108]` palette 1 | 256 |
| `mon110_1.png` | Chapter 4, `ene[110]` palette 1 | 162 |
| `mon114_1.png` | Chapter 5, `ene[114]` palette 1 | 213 |
| `mon115_1.png` | Chapter 5, `ene[115]` palette 1 | 235 |
| `mon117_1.png` | Chapter 5, `ene[117]` palette 1 | 230 |
| `mon118_1.png` | Chapter 5, `ene[118]` palette 1 | 229 |
| `mon120_1.png` | Chapter 5, `ene[120]` palette 1 | 228 |

## Remaining character donors

These are outside the 53-sheet overlay. A map/event witness is shown where the direct same-model/palette source also appears in a matched map event. Sizes are native Mobile atlas dimensions. The tent and cottage remain open design decisions. `fldchr179_0_1` remains deferred.

| Android target | One available Mobile source | Map/event witness |
| --- | --- | --- |
| `fldchr63_0.png` | Chapter 5, 32×24 | — |
| `fldchr64_0.png` | Chapter 1, 32×16 | — |
| `fldchr65_0.png` | Chapter 1, 32×16 | — |
| `fldchr67_0.png` | Chapter 4, 64×72 | — |
| `fldchr67_1.png` | Chapter 4, 64×72 | — |
| `fldchr67_2.png` | Chapter 4, 64×72 | — |
| `fldchr67_3.png` | Chapter 5, 64×72 | 621/3 |
| `fldchr71_0.png` | Chapter 1, 48×72 | 603/6 |
| `fldchr71_1.png` | Chapter 1, 48×72 | — |
| `fldchr71_2.png` | Chapter 1, 48×72 | — |
| `fldchr71_3.png` | Chapter 1, 48×72 | — |
| `fldchr74_0.png` | Chapter 1, 48×72 | 2501/2 |
| `fldchr77_1.png` | Postgame, 112×80 | — |
| `fldchr78_0.png` | Chapter 3, 64×72 | 1327/2 |
| `fldchr82_0.png` | Chapter 3, 48×72 | 1100/7 |
| `fldchr82_1.png` | Chapter 3, 48×72 | — |
| `fldchr82_2.png` | Chapter 3, 48×72 | — |
| `fldchr82_3.png` | Chapter 3, 48×72 | — |
| `fldchr84_0.png` | Chapter 3, 48×72 | 1105/4 |
| `fldchr84_1.png` | Chapter 3, 48×72 | — |
| `fldchr84_2.png` | Chapter 3, 48×72 | — |
| `fldchr84_3.png` | Chapter 3, 48×72 | — |
| `fldchr85_0.png` | Chapter 1, 64×24 | 904/4 |
| `fldchr86_0.png` | Chapter 1, 48×24 | — |
| `fldchr89_1.png` | Chapter 3, 32×32 | — |
| `fldchr90_1.png` | Chapter 4, 16×32 | 522/3 |
| `fldchr92_0.png` | Chapter 1, 48×16 | 504/8 |
| `fldchr93_0.png` | Chapter 5, 40×40 | 813/10 |
| `fldchr94_0.png` | Chapter 1, 32×32 | 1009/18 |
| `fldchr99_0.png` | Chapter 3, 16×24 | 1327/11 |
| `fldchr106_0.png` | Chapter 3, 16×16 | — |
| `fldchr109_0.png` | Chapter 1, 96×48 | 600/1 |
| `fldchr111_0.png` | Chapter 1, 96×48 | — |
| `fldchr115_0.png` | Chapter 1, 80×72 | 2603/12 |
| `fldchr118_0.png` | Chapter 3, 80×72 | 1327/12 |
| `fldchr119_0.png` | Chapter 4, 32×72 | 1/3 |
| `fldchr120_0.png` | Chapter 4, 80×72 | 209/12 |
| `fldchr134_1.png` | Chapter 4, 16×32 | — |
| `fldchr137_0.png` | Chapter 3, 64×24 | 1327/26 |
| `fldchr138_0.png` | Chapter 3, 56×24 | 105/11 |
| `fldchr140_0.png` | Chapter 3, 16×16 | 1327/23 |
| `fldchr141_0.png` | Chapter 3, 72×72 | 1600/3 |
| `fldchr141_1.png` | Chapter 3, 72×72 | — |
| `fldchr147_0.png` | Chapter 4, 80×16 | 201/4 |
| `fldchr148_0.png` | Chapter 3, 32×24 | — |
| `fldchr149_0.png` | Chapter 4, 64×72 | 1003/3 |
| `fldchr149_1.png` | Chapter 4, 64×72 | 1008/4 |
| `fldchr149_2.png` | Chapter 4, 64×72 | 1015/2 |
| `fldchr149_3.png` | Chapter 4, 64×72 | 1005/3 |
| `fldchr150_0.png` | Chapter 3, 48×32 | 1311/4 |
| `fldchr151_0.png` | Chapter 4, 48×16 | 201/18 |
| `fldchr152_0.png` | Chapter 4, 80×16 | 801/13 |
| `fldchr154_0.png` | Chapter 4, 72×24 | 801/18 |
| `fldchr155_0.png` | Chapter 3, 16×16 | 1327/10 |
| `fldchr158_0.png` | Chapter 4, 64×72 | 201/5 |
| `fldchr159_0.png` | Chapter 5, 24×24 | 813/12 |
| `fldchr161_0.png` | Chapter 5, 144×112 | 11/1 |
| `fldchr163_0.png` | Chapter 5, 48×16 | 401/27 |
| `fldchr199_0.png` | Postgame, 120×40 | — |
| `fldchr200_0.png` | Postgame, 96×32 | — |
| `fldchr206_0.png` | Postgame, 88×32 | — |
| `fldchr211_0.png` | Postgame, 16×24 | 500/10 |
| `fldchr212_0.png` | Postgame, 16×16 | 500/11 |

`fldchr77_1` has conflicting palette evidence. Postgame contains palette 1, while the matching events in earlier Mobile chapters use palette 0. The numbered source alone does not settle that choice.

18 more unchanged character targets have a Mobile model at the same ID, with no matching palette number in the available sources. These are recolor candidates once model identity is checked:

`fldchr9_3.png`, `fldchr9_4.png`, `fldchr10_2.png`, `fldchr11_3.png`, `fldchr11_4.png`, `fldchr11_5.png`, `fldchr11_6.png`, `fldchr86_1.png`, `fldchr86_2.png`, `fldchr86_3.png`, `fldchr99_1.png`, `fldchr107_1.png`, `fldchr109_1.png`, `fldchr109_2.png`, `fldchr125_1.png`, `fldchr133_1.png`, `fldchr148_1.png`, `fldchr154_1.png`.

## Extracted placeholders

- Both folders contain loose PNGs flagged as truncated for `mc34_0`, `mc60_0`, `mon129_1`, and `efcimg0_0_0`. The original raw textures decode to magenta tileset placeholders or transparent sprites. The Mobile weapon replacement `efcimg0_0_0.dat` is valid.
- The Android loose `mon129_0.png` also fails decoding. Its original raw texture and the valid Mobile-folder PNG both decode to transparent 16×16 artwork.

The comparison was read-only for both asset folders. The findings describe file contents and donor evidence.

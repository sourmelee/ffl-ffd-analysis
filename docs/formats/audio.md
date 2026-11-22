# Format: Audio

[Documentation home](../README.md) · [Section index](README.md)

*Audit 2026-06-10. Parsers: `ffd/music/parser.py`; bake: `_bake_audio` (0.7.23); engine: `Engine/src/audio/`.*

## Mobile + Android `snd.dat` (MFi container) — HIGH (fixed 0.4.0)

Uncompressed, all integers **BE**: 3 bank offsets (u32×3 at +0); per bank u16 count + (N+1) u32 relative offsets; blobs are self-contained **MFi** melodies (`melo` magic, `.mld`, MFi v5 per `vers 0500`/`supt MFi5PlugIn_DoCoMo`). Zero-length slots preserved (engine addresses by index). Bank roles from `class_1`: banks 0/1 → BGM channel, bank 2 → SFX channels. *History: the legacy parser scanned for gzip magic and found nothing — the container was never compressed (Incorrect, fixed).* Raw `.mld` export is byte-exact.

## Export MLD and MIDI

In **Text & audio → Music**, select **Extract all .mld + MIDI**. The batch
includes every loaded Mobile `.sp` chapter and the Android `.obb` or extracted
OBB folder, regardless of which source is displayed. FFOracle writes each
original `.mld` beside its `.mid` in a fresh `mld-midi` folder in your chosen
destination. Filenames from `snd.dat` retain their source, bank, and slot.

MIDI conversion uses a local copy of **MLD Player** (`mld-player.jar`, the
build with `bridge.midi.MidiBridgeExporter`) and **JDK 11 or newer**. Choose the
JAR when prompted on the first run or set `FFD_MLD_PLAYER` to its path. FFOracle
uses the Java executable configured in **Tools → Tool Runner → Your files**
or the standard Java lookup (`FFD_JAVA`, `JAVA_HOME`, `PATH`).

Looped tracks export the full sequence, including the intro and loop material.
MIDI playback depends on the synthesizer and its instrument sounds. Keep the
raw MLD for original MFi data. If a track cannot be converted, FFOracle keeps
its raw export and records the error in `conversion-errors.txt`.

## Android OGG banks — HIGH

OBB `mtxs`-wrapped OGGs (16-byte header strip) named `snd{bank}_{idx}`: bank 0 = BGM, bank 2 = SFX. `bgm_loop.dat` = per-BGM loop flags. `res.bin` carries the audio-name table (`parse_audio_names_resbin`). Map header supplies `field_bgm`/`battle_bgm` (the 7 u8s in LoadMapInfo). `ReserveSE` ids: 1 decide, 2 ok, 3 error.

## Baked form (FFSmith M8) — HIGH

ffmpeg transcodes OGG → **IMA-ADPCM WAV** (~2× OGG size vs ~9× PCM) as `audio/snd0_{id}.wav` / `snd2_{id}.wav`; `data/audio.bin` (`FAUD`) = loop-flag table. SDL2 decodes ADPCM WAV natively → no engine decoder dependency. **ffmpeg on PATH is a bake-time requirement** (audio skipped with warning otherwise).

## Open / hypotheses

- A native FFOracle MFi `trac` decoder and original handset synthesis remain open.
- Title-screen BGM id: engine placeholder 18, unconfirmed by ear (LOW).
- Battle SFX mapping (per weapon/spell, data-driven) — undecoded; victory jingle (`ReserveJINGLE`) unimplemented.
- bank 1 on Android (Mobile uses banks 0/1 for BGM; Android `snd1_*` contents unexamined in docs — verify before assuming empty).

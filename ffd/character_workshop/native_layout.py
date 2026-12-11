"""Join native sprite rectangles to source-local sheet owners."""
from collections import Counter, defaultdict
from functools import lru_cache
import re
import struct

from ..characters.parser import parse_chara_set_android, parse_chara_set_mobile
from ..effects.archive import AnmRecord
from ..events.android import parse_android_event_pack
from ..jobs.parser import parse_jobs_android, parse_jobs_mobile
from ..maps.mobile import parse_mpkh_index
from ..mobile import field_chara, maps as mobile_maps
from ..mobile.tables import parse_pack_directory
from ..sprites.battle_spec import android_record, mobile_record
from .core import digest

CHARACTER = re.compile(r"fldchr(\d+)_(\d+)(?:_(\d+))?\.(?:png|dat)")
ANDROID_MAP = re.compile(r"mpk(?:h\d+|\d+_\d+)\.dat")
LAYOUT_MEMBERS = {"boot_data.dat", "chara_set.dat", "btlanm.dat", "btlanm_sp.dat", "field_anm.dat"}


class NativeLayouts:
    def __init__(self, platform, files, warn):
        self.platform, self.files, self.warn = platform, files, warn
        self.owners = defaultdict(lambda: defaultdict(set))
        if platform == "mobile":
            self._mobile_owners()
        elif platform == "android":
            self._android_owners()
        self.member_hashes = {n: digest(files[n]) for n in LAYOUT_MEMBERS if n in files}
        self.record = lru_cache(maxsize=None)(self._record)

    def _bind(self, key, member, number, owner):
        if key[0] >= 0 and key[1] >= 0 and 0 <= number < 255:
            self.owners[key][member, number].add(owner)

    def _mobile_owners(self):
        files = self.files
        boot = files.get("boot_data.dat", b"")
        chars = files.get("chara_set.dat", b"")
        for user in field_chara.chara_set_users(chars):
            self._bind((user["sheet"], user["palette"]), "boot_data.dat", user["record"],
                       f"chara_set member {user['id']}")
        if boot and any(re.fullmatch(r"mpk\d+\.dat", n) for n in files):
            try:
                directory = parse_pack_directory(boot)
                for mid, (pack, _, _) in sorted(directory.items()):
                    source = f"mpk{pack}.dat"
                    blob = mobile_maps.map_bytes(files, mid, directory)
                    if not blob:
                        continue
                    try:
                        for npc in field_chara.npc_users({mid: mobile_maps.parse_map(blob)}):
                            self._bind((npc["sheet"], npc["palette"]), "boot_data.dat", npc["record"],
                                       f"{source} map {mid} NPC {npc['id']}")
                    except (ValueError, IndexError, struct.error) as exc:
                        self.warn(source, f"Map {mid}: {exc}")
            except (ValueError, IndexError, struct.error) as exc:
                self.warn("boot_data.dat", f"Map directory: {exc}")
        self._battle_owners(parse_chara_set_mobile(chars), parse_jobs_mobile(boot) if boot else [],
                            "btlanm.dat", set())

    def _android_owners(self):
        files = self.files
        chars = parse_chara_set_android(files.get("chara_set.dat", b""))
        boot = files.get("boot_data.dat", b"")
        stems = {n.rsplit(".", 1)[0] for n in files if CHARACTER.fullmatch(n)}
        self._battle_owners(chars, parse_jobs_android(boot) if boot else [], "btlanm_sp.dat", stems)
        field = files.get("field_anm.dat", b"")
        if len(field) >= 4:
            self._android_field_owners(stems, struct.unpack_from("<I", field)[0])

    def _android_field_owners(self, stems, record_count):
        for name, blob in sorted(self.files.items()):
            index = re.fullmatch(r"mpkh(\d+)\.dat", name)
            if not index:
                continue
            try:
                packs = parse_mpkh_index(blob)
            except (ValueError, IndexError, struct.error) as exc:
                self.warn(name, f"Map index: {exc}")
                continue
            for pack, maps in enumerate(packs):
                source = f"mpk{index[1]}_{pack}.dat"
                if source not in self.files:
                    self.warn(source, "Indexed Android map pack unavailable")
                    continue
                data = self.files[source]
                for map_id, offset, size in maps:
                    if not size:
                        continue
                    if offset < 0 or size < 0 or offset + size > len(data):
                        self.warn(source, f"Map {map_id}: record outside pack")
                        continue
                    events = parse_android_event_pack(data[offset:offset+size])
                    if events["parse_error"]:
                        self.warn(source, f"Map {map_id}: {events['parse_error']}")
                        continue
                    for event in events["events"]:
                        if event["type"] != 0:
                            continue
                        model, palette = event["chara_img"], event["chara_var"]
                        if f"fldchr{model}_{palette}" not in stems:
                            palette = 0
                        # InitEventDataOfChara sets word 0x2b from header byte 0x28.
                        # SetCharaAnimeControl resolves out-of-range indices to entry 1.
                        record = event["header"][0x28]
                        self._bind((model, palette), "field_anm.dat",
                                   record if record < record_count else 1,
                                   f"{source} map {map_id} event {event['event_id']}")

    def _battle_owners(self, chars, jobs, member, stems):
        def bind(model, palette, record, owner):
            if self.platform == "android":
                # Main sheets use the native fallback; the menu companion has no fallback.
                if f"fldchr{model}_{palette}" not in stems:
                    main_palette = 0
                else:
                    main_palette = palette
                self._bind((model, main_palette), member, record, owner)
                if f"fldchr{model}_{palette}_1" in stems:
                    self._bind((model, palette, 1), member, 9, owner)
            else:
                self._bind((model, palette), member, record, owner)

        for char in chars:
            owner = f"chara_set member {char['id']}"
            bind(char["f186"], char["f187"], char["f189"], owner)
            variant = char["f173"]
            if char["job"] == 1 and variant in (0, 1):
                for job in jobs:
                    body = job["body"]
                    pos = 1 + variant * 2
                    if len(body) > pos + 1 and body[pos]:
                        bind(body[pos], char["f190"], body[pos+1],
                             f"boot job {job['id']}, {owner}")
            for model, record in ((2, 3), (4, 0)):
                palette = char["f190"]
                if self.platform == "android" and f"fldchr{model}_{palette}" not in stems:
                    palette = 0
                self._bind((model, palette), member, record, f"status model, {owner}")

    def _record(self, member, number):
        blob = self.files.get(member)
        if not blob:
            return None
        try:
            if member == "boot_data.dat":
                section = field_chara.anim_section(blob)
                # The handset follows the TOC even for alias offsets. Never cross chapters.
                if 0 <= number < field_chara.record_count(section):
                    return field_chara.parse_record(section, number)
            elif member == "btlanm.dat":
                return mobile_record(blob, number)
            elif member == "btlanm_sp.dat":
                return android_record(blob, number)
            elif number < struct.unpack_from("<I", blob)[0]:
                offset = struct.unpack_from("<I", blob, 4 + 4 * number)[0]
                return AnmRecord.parse(blob, offset)
        except (ValueError, IndexError, struct.error) as exc:
            self.warn(member, f"Record {number}: {exc}")
        return None

    def resolve(self, provenance, size):
        if self.platform == "mobile":
            key = provenance["entry"], provenance["palette"]
        elif self.platform == "android":
            match = CHARACTER.fullmatch(provenance["member"])
            key = tuple(int(value) for value in match.groups() if value is not None)
        else:
            return None
        owners = dict(self.owners.get(key, {}))
        # Existing Android sheet classifier uses the native walk template for these
        # atlases. Dimensions are a template match, not a loaded actor binding.
        template = (self.platform == "android" and len(key) == 2 and size == (256, 512)
                    and not any(member == "field_anm.dat" for member, _ in owners))
        if template:
            owners["field_anm.dat", 1] = {"documented 256x512 walk template"}
        frames, selected, excluded, missing = defaultdict(list), [], Counter(), []
        direct = False
        for (member, number), labels in sorted(owners.items()):
            record = self.record(member, number)
            if record is None:
                missing.append({"member": member, "record": number})
                continue
            sprites = (record.sprites if self.platform == "mobile" else
                       [(u, v, w, h, slot) for slot, u, v, w, h in record.sprites])
            is_template = template and member == "field_anm.dat"
            accepted = 0
            for index, (x, y, w, h, slot) in enumerate(sprites):
                if slot != 0:
                    excluded["secondary_texture_slot"] += 1
                    continue
                if w <= 0 or h <= 0:
                    excluded["empty_or_invalid_dimensions"] += 1
                    continue
                if not (0 <= x < x+w <= size[0] and 0 <= y < y+h <= size[1]):
                    excluded["outside_sheet"] += 1
                    continue
                frames[x, y, x+w, y+h].append({"member": member, "record": number, "sprite": index})
                accepted += 1
            selected.append({"member": member, "member_sha256": self.member_hashes[member],
                             "record": number, "bank": 0 if member.startswith("btl") else None,
                             "owners": sorted(labels), "rectangles": accepted,
                             "binding": "template" if is_template else "source_record"})
            direct |= bool(accepted) and not is_template
        if not owners:
            return None
        return {"records": selected, "missing_records": missing, "excluded_rectangles": sum(excluded.values()),
                "excluded_reasons": dict(excluded),
                "status": ("native" if direct else "native_template") if frames else "unknown",
                "frames": frames}

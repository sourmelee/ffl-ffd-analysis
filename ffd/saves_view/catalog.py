"""Retail Android catalogs used to label and validate save data."""
from dataclasses import dataclass
from functools import cached_property, lru_cache
from struct import unpack_from

from ..maps.android import parse_android_map_engine
from ..maps.mobile import parse_mpkh_index
from ..services.tables import DataContext


@dataclass(frozen=True)
class MapRecord:
    id: int
    name_id: int
    width: int
    height: int
    layers: int
    spawn: tuple
    retail_range: bool


class SaveCatalog:
    def __init__(self, assets):
        self.assets = assets
        self._records = {}
        self._map_record = lru_cache(maxsize=512)(self._read_map)
        self._pack = lru_cache(maxsize=2)(self.assets.get)

    @cached_property
    def data(self):
        return DataContext(self.assets)

    def records(self, kind):
        if kind not in self._records:
            records = self.data.rows(kind) if self.data.available() else ()
            self._records[kind] = {r.id: r for r in records}
        return self._records[kind]

    @cached_property
    def job_progression(self):
        from ..jobs.progression import parse_job_records
        return {job.id: job for job in parse_job_records(self.data.boot)} if self.data.available() else {}

    def label(self, kind, item_id):
        record = self.records(kind).get(item_id)
        return f'{record.name}  [#{item_id}]' if record and record.name else f'#{item_id}'

    def map_name(self, name_id):
        names = self.data.sysmsg().get('MapName', ())
        if name_id is None or not 0 < name_id < len(names):
            return ''
        return names[name_id].get('en', '').split('\n', 1)[0]

    @cached_property
    def map_indices(self):
        indices = {}
        index = self.assets.get('mpkh0.dat')
        if index:
            for pack, entries in enumerate(parse_mpkh_index(index)):
                for map_id, offset, size in entries:
                    indices.setdefault(map_id, (f'mpk0_{pack}.dat', offset, size))
        return indices

    @cached_property
    def map_range(self):
        constants = self.assets.get('field_constant.dat')
        return unpack_from('>hh', constants, 0x89) if constants and len(constants) >= 0x8d else (0, 9999)

    def map_record(self, map_id):
        return self._map_record(map_id)

    def _read_map(self, map_id):
        if map_id not in self.map_indices:
            return None
        name, offset, size = self.map_indices[map_id]
        pack = self._pack(name)
        if pack is None or offset < 0 or offset + size > len(pack):
            return None
        raw = pack[offset:offset + size]
        parsed = parse_android_map_engine(raw)
        if not parsed or min(parsed['w'], parsed['h'], parsed['n_layers']) <= 0:
            return None
        name_id = unpack_from('>h', raw, 6)[0]
        spawn = tuple(parsed['spawn_' + k] for k in ('layer', 'x', 'y', 'dir'))
        low, high = self.map_range
        return MapRecord(map_id, name_id, parsed['w'], parsed['h'], parsed['n_layers'], spawn, low <= map_id <= high)

    def map_label(self, map_id, name_id=None):
        name = self.map_name(name_id)
        if not name:
            record = self.map_record(map_id)
            name = self.map_name(record.name_id if record else None)
        if not name and map_id == 1:
            name = 'World Map'
        return f'{name}  [#{map_id}]' if name else f'Map #{map_id}'

    @cached_property
    def map_choices(self):
        result = []
        low, high = self.map_range
        for map_id in sorted(self.map_indices, key=lambda k: (self.map_indices[k][0], k)):
            if low <= map_id <= high and (record := self.map_record(map_id)):
                result.append((map_id, self.map_label(map_id, record.name_id)))
        return tuple(sorted(result, key=lambda pair: pair[0]))

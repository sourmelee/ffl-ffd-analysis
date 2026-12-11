"""Census-bound review queues for the reconstruction inputs."""
from collections import defaultdict
from dataclasses import dataclass
import json
from pathlib import Path

from .core import identity, mask_decision
from .mask_review import write_review
from .reconstruction import catalog_coverage, exact_sheet_index, mask_review_index, original_sheets

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REVIEWS = ROOT / "local" / "mask_reviews"
DEFAULT_CATALOG = ROOT / "data" / "approved_ports.json"


def read_decisions(directory):
    """Return parsed decisions and file errors. A new review folder may be empty."""
    events, errors = [], []
    for path in sorted(directory.glob("*.json")):
        try:
            events.append(json.loads(path.read_text(encoding="utf-8")))
        except (ValueError, OSError) as exc:
            errors.append(f"{path.name}: {exc}")
    return events, errors


def footprint(mask, scale=1):
    """A cropped binary outline. It deliberately omits color and alpha values."""
    left, top, right, bottom = mask["bounds"]
    runs = sorted(((y-top)*scale+i, (x-left)*scale, length*scale)
                  for y, x, length in mask["mask_runs"] for i in range(scale))
    return identity(((right-left)*scale, (bottom-top)*scale, runs))


@dataclass(frozen=True)
class QueueItem:
    asset: dict
    mask: dict

    @property
    def key(self):
        return self.mask["id"]

    @property
    def platform(self):
        return self.asset["provenance"]["platform"]


class MaskReviewQueue:
    def __init__(self, report, report_path, catalog=DEFAULT_CATALOG):
        self.report, self.report_path = report, report_path
        self.report_hash = identity(report)
        android = original_sheets(report, "android")
        mobile = original_sheets(report, "mobile")
        exact = exact_sheet_index(android)
        covered, _ = catalog_coverage(report, catalog)
        targets = [a for a in mobile if a["id"] not in covered and a["fingerprints"]["exact"] not in exact]
        self.items = {platform: [QueueItem(asset, mask) for asset in assets for mask in asset["candidates"]]
                      for platform, assets in (("mobile", targets), ("android", android))}
        self.outlines = defaultdict(lambda: {"mobile": [], "android": []})
        self.keys = {}
        self.states, self.errors, self.gaps = {}, [], {}
        for platform, entries in self.items.items():
            for entry in entries:
                keys = [footprint(entry.mask)]
                if platform == "mobile":
                    keys.append(footprint(entry.mask, 2))
                self.keys[entry.key] = keys
                for key in keys:
                    self.outlines[key][platform].append(entry)
        for platform, entries in self.items.items():
            entries.sort(key=lambda item: (not self.has_counterpart(item), self._sort_key(item)))

    @staticmethod
    def _sort_key(item):
        prov = item.asset["provenance"]
        return (Path(prov["source"]).name, prov["member"], prov.get("entry", 0), prov.get("palette", 0),
                item.mask["frame"], -item.mask["pixel_count"], item.key)

    def has_counterpart(self, item):
        other = "android" if item.platform == "mobile" else "mobile"
        return any(self.outlines[key][other] for key in self.keys[item.key])

    def counterparts(self, item):
        other = "android" if item.platform == "mobile" else "mobile"
        return sorted({candidate.key: candidate for key in self.keys[item.key]
                       for candidate in self.outlines[key][other]}.values(), key=self._sort_key)

    def load(self, directory):
        self.events, self.errors = read_decisions(directory)
        self.states, _, self.gaps = mask_review_index(self.report, self.report_hash, self.events)

    def state(self, item):
        return self.states.get(item.key, "pending")

    def save(self, directory, item, decision, reviewer, note):
        self.load(directory)
        if self.state(item) != "pending":
            raise ValueError("This mask already has a saved decision. Reload the queue.")
        event = mask_decision(self.report_hash, item.mask, decision, reviewer, note)
        path = directory / f"mask-{identity(event)}.json"
        write_review(path, self.report_path, self.report, event, create_parent=directory == DEFAULT_REVIEWS)
        self.states[item.key] = decision
        return path

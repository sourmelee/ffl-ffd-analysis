"""Optional, in-memory cell provenance captured by the actual converter.

This describes material used by a rendering operation, not historical identity.
No mapping, image, recipe or native source is changed by tracing.
"""
from __future__ import annotations

from copy import deepcopy


class TileProvenance:
    def __init__(self):
        self.context = {}
        self.cells = {}
        self.images = {}
        self.output = None
        self.source = {}
        self.source_size = (16, 16)
        self.target_size = (32, 32)
        self.adaptation = "native"
        self.all_android = False

    def begin(self, image, spec):
        self.cells.clear()
        self.images.clear()
        self.all_android = False
        self.source = deepcopy(spec.get("mobile_source") or {})
        target = spec.get("android_target") or {}
        self.source_size = (int(self.source.get("cell_w") or 16), int(self.source.get("cell_h") or 16))
        self.target_size = (int(target.get("cell_w") or 32), int(target.get("cell_h") or 32))
        self.target = {k: target.get(k) for k in ("mc_id", "variant")}
        self.images["primary"] = image

    def _step(self, image_key, coordinates, source, action, flip=False):
        return {"image_key": image_key, "cell": tuple(coordinates), "source": dict(source),
                "action": action, "flip_h": bool(flip)}

    def crop(self, step):
        image = self.images.get(step["image_key"])
        if image is None:
            return None
        size = self.target_size if step["source"].get("platform") == "android" else self.source_size
        x, y = step["cell"][0] * size[0], step["cell"][1] * size[1]
        if x < 0 or y < 0 or x + size[0] > image.width or y + size[1] > image.height:
            return None
        return image.crop((x, y, x + size[0], y + size[1]))

    def cell(self, column, row):
        key = (column, row)
        if key not in self.cells:
            if self.all_android:
                step = self._step("android", key, {"platform": "android", **self.target}, "Android verbatim")
            else:
                step = self._step("primary", key, {"platform": "mobile", **self.source}, "Mobile identity cell")
            crop = self.crop(step)
            present = crop is not None
            visible = present and crop.getchannel("A").getbbox() is not None
            self.cells[key] = {"history": [step] if present else [],
                "contributors": [step] if visible else [], "warnings": [],
                "action": step["action"] if present else "Outside Mobile source grid"}
        return self.cells[key]

    def remap(self, destination, image, coordinates, source, flip=False, warning=None):
        cell = self.cell(*destination)
        image_key = ("remap", id(image))
        self.images[image_key] = image
        step = self._step(image_key, coordinates, {"platform": "mobile", **source}, "Mobile cell remap", flip)
        cell["history"].append(step)
        crop = self.crop(step)
        if crop is not None:
            low, high = crop.getchannel("A").getextrema()
            if high:
                cell["contributors"] = ([step] if low == 255 else cell["contributors"] + [step])
                cell["action"] = "Mobile cell remap" if low == 255 else "Alpha-masked Mobile remap"
            else:
                cell["warnings"].append("Transparent remap leaves the underlying cell unchanged.")
        if warning:
            cell["warnings"].append(warning)

    def warn_key(self, key, message):
        try:
            col, row = (int(value) for value in key.split(","))
        except (TypeError, ValueError, AttributeError):
            return
        if col >= 0 and row >= 0:
            self.cell(col, row)["warnings"].append(message)

    def recipe_cell(self, destination, action, donors):
        cell = self.cell(*destination)
        steps = []
        for image, coordinates, source in donors:
            image_key = ("recipe", id(image))
            self.images[image_key] = image
            steps.append(self._step(image_key, coordinates, {"platform": "mobile", **source}, action))
        cell["history"].extend(steps)
        cell["contributors"] = steps
        cell["action"] = action

    def android(self, destination, image, action):
        cell = self.cell(*destination)
        self.images["android"] = image
        source = {"platform": "android", **self.target,
                  "variant": self.context.get("fill_variant", self.target.get("variant"))}
        step = self._step("android", destination, source, action)
        cell["history"].append(step)
        cell["contributors"] = [step] if self.crop(step).getchannel("A").getbbox() else []
        cell["action"] = action

    def finish(self, image, adaptation="native"):
        self.output, self.adaptation = image, adaptation
        return image

    def verbatim(self, image, mc_id, variant):
        self.cells.clear()
        self.images.clear()
        self.all_android = True
        self.target = {"mc_id": mc_id, "variant": variant}
        self.images["android"] = image
        return self.finish(image, "verbatim")

    def describe(self, column, row):
        if self.output is None or column < 0 or row < 0:
            return None
        w, h = self.target_size
        if (column + 1) * w > self.output.width or (row + 1) * h > self.output.height:
            return None
        cell = self.cell(column, row)
        crop = self.output.crop((column * w, row * h, (column + 1) * w, (row + 1) * h))
        return {**deepcopy(cell), "context": deepcopy(self.context),
                "adaptation": self.adaptation, "transparent": crop.getchannel("A").getbbox() is None,
                "image": crop}

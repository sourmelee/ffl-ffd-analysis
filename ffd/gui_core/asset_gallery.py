"""Common lazy browser surface for existing gallery tabs (navigation is unchanged)."""
import csv
import json
from pathlib import Path

from PIL import Image, ImageDraw
from ..gui_stub import tk, ttk, filedialog
from .base import TabBase
from .thumb_list import ThumbList
from .image_panel import ImagePanel
from ..services.graphics import GraphicsCatalog


class AssetGalleryTab(TabBase):
    KIND = "characters"

    def __init__(self, parent, data):
        super().__init__(parent, data)
        self.catalog = GraphicsCatalog(self.data)
        self._selected, self._pinned = None, None
        self._items = {}
        self._build()
        self.on_data_change()

    def _build(self):
        top = ttk.Frame(self)
        top.pack(fill="x", padx=8, pady=5)
        self.src = tk.StringVar(value="mobile")
        for value, label in (("mobile", "Mobile + retained OBB art"), ("android", "Android")):
            ttk.Radiobutton(top, text=label, variable=self.src, value=value, command=self.on_data_change).pack(side="left", padx=3)
        self.slot = tk.StringVar(value="All sources")
        self.slot_cb = ttk.Combobox(top, textvariable=self.slot, state="readonly", width=22)
        self.slot_cb.pack(side="left", padx=6)
        self.slot_cb.bind("<<ComboboxSelected>>", lambda _e: self._filter_source())
        self.composed = tk.BooleanVar(value=True)
        if self.KIND == "backgrounds":
            ttk.Checkbutton(top, text="Compose background (frame 0)", variable=self.composed, command=self.on_data_change).pack(side="left")
        self.disk_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(top, text="Disk cache", variable=self.disk_var, command=self._disk_toggle).pack(side="right")
        ttk.Button(top, text="Clear caches", command=self._clear_caches).pack(side="right", padx=4)
        body = ttk.Panedwindow(self, orient="horizontal")
        body.pack(fill="both", expand=True, padx=8, pady=4)
        self.thumbs = ThumbList(body, on_select=self._select, thumb_size=64)
        body.add(self.thumbs, weight=1)
        right = ttk.Frame(body)
        body.add(right, weight=4)
        self.viewer = ImagePanel(right)
        self.viewer.pack(fill="both", expand=True)
        detail_frame = ttk.Frame(right)
        detail_frame.pack(fill="x",pady=4)
        self.details = tk.Text(detail_frame, height=12 if self.KIND == "monsters" else 7, wrap="word", font=("TkFixedFont", 9))
        scroll = ttk.Scrollbar(detail_frame,orient="vertical",command=self.details.yview)
        self.details.configure(yscrollcommand=scroll.set)
        self.details.pack(side="left",fill="both",expand=True)
        scroll.pack(side="right",fill="y")
        self.details.configure(state="disabled")
        bar = ttk.Frame(right)
        bar.pack(fill="x")
        for label, command in (("Pin comparison", self._pin), ("Show comparison", self._compare),
                               ("Copy metadata", self._copy), ("Export page sheet...", self._export_page),
                               ("Export catalog CSV...", self._export_csv)):
            ttk.Button(bar, text=label, command=command).pack(side="left", padx=2, pady=3)
        self.warn = ttk.Label(self, text="", wraplength=1200)
        self.warn.pack(fill="x", padx=8, pady=3)

    def on_data_change(self):
        previous = self._selected
        try:
            self._items = self.catalog.build(self.KIND, self.src.get(), self.composed.get())
            slots = ["All sources"] + sorted({a.source for a in self._items.values()})
            self.slot_cb.configure(values=slots)
            if self.slot.get() not in slots:
                self.slot.set("All sources")
            self._filter_source()
            self.viewer.show(None)
            self._selected = None
            self.details.configure(state="normal")
            self.details.delete("1.0", "end")
            self.details.configure(state="disabled")
            if previous in self._items:
                self.thumbs._click(previous)
            elif self.thumbs._filtered:
                preferred = next((key for key,_loader,_label in self.thumbs._filtered
                                  if self.KIND == "characters" and self._items[key].metadata.get("entry",
                                     self._items[key].metadata.get("model")) == 13), self.thumbs._filtered[0][0])
                self.thumbs._click(preferred)
            self.warn.configure(text=f"{len(self._items)} assets; chapter entries remain distinct. Search names, IDs, palettes or source. "
                                + ("; ".join(self.catalog.errors) if self.catalog.errors else "Thumbnails load one page at a time."))
        except Exception as exc:
            self.warn.configure(text=f"Catalogue failed: {exc}")

    def _filter_source(self):
        selected = self.slot.get()
        self.thumbs.set_items([(k, lambda k=k: self.catalog.thumbnail(k), a.label)
                               for k,a in self._items.items() if selected == "All sources" or a.source == selected])

    def _disk_toggle(self):
        self.catalog.disk.enabled = self.disk_var.get()

    def on_hide(self):
        if hasattr(self, "thumbs"):
            self.thumbs._cancel()

    def on_show(self):
        self.thumbs._render_page()

    def _clear_caches(self):
        self.catalog.images.clear()
        self.catalog.disk.clear()
        self.thumbs._thumb_cache.clear()
        self.warn.configure(text="Decoded-image, thumbnail and disk caches cleared. Sources remain loaded.")

    def _metadata(self, key):
        asset = self._items[key]
        image = self.catalog.image(key)
        meta = dict(asset.metadata, width=image.width, height=image.height, image_mode=image.mode,
                    visible_colors=len(image.getcolors(image.width*image.height) or []),
                    decoded_cache_mib=round(self.catalog.images.bytes/1048576, 2))
        if self.KIND == "characters":
            if self.src.get() == "mobile":
                meta["layout"] = "battle job sheet" if image.size == (112,48) else "field/other sheet"
                meta["animation_evidence"] = "Native field records: boot_data section 19; motion sets: section 20. Battle: btlanm.dat."
            else:
                meta["animation_evidence"] = "field_anm.dat / btlanm_sp.dat; file suffix can select a distinct body, not only a recolor"
        return meta

    def _select(self, key):
        try:
            meta = self._metadata(key)
            self._selected = key
            self.viewer.show(self.catalog.image(key), f"{meta.get('identity','')} · {meta['width']}×{meta['height']} · {key}")
            self.details.configure(state="normal")
            self.details.delete("1.0", "end")
            self.details.insert("end", "\n".join(f"{k}: {json.dumps(v,indent=2,ensure_ascii=False) if isinstance(v,(dict,list)) else v}" for k,v in meta.items()))
            self.details.configure(state="disabled")
        except Exception as exc:
            self.warn.configure(text=f"{key}: {exc}")

    def _copy(self):
        if self._selected:
            self.clipboard_clear()
            self.clipboard_append(json.dumps(self._metadata(self._selected), indent=2, ensure_ascii=False))

    def _pin(self):
        if self._selected:
            self._pinned = (self._selected, self.catalog.image(self._selected).copy())
            self.warn.configure(text=f"Pinned {self._selected}. Select another image and choose Show comparison.")

    def _compare(self):
        if not self._selected or not self._pinned:
            self.warn.configure(text="Pin one asset, then select another asset for comparison.")
            return
        left_key, left = self._pinned
        right = self.catalog.image(self._selected)
        w, h = max(left.width, right.width), max(left.height, right.height)
        out = Image.new("RGBA", (w*2+12,h+24), (40,40,48,255))
        out.alpha_composite(left, (0,24))
        out.alpha_composite(right, (w+12,24))
        draw = ImageDraw.Draw(out)
        draw.text((2,2), left_key[:55], fill="white")
        draw.text((w+14,2), self._selected[:55], fill="white")
        identical = left.size == right.size and left.tobytes() == right.tobytes()
        self.viewer.show(out, f"Native size comparison · {'pixel-identical' if identical else 'different pixels or dimensions'}")

    def _export_csv(self):
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".csv", initialfile=self.KIND+"_catalog.csv")
        if path:
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(("key", "label", "source", "metadata_json"))
                for key, asset in self._items.items():
                    writer.writerow((key, asset.label, asset.source, json.dumps(asset.metadata, ensure_ascii=False)))
            self.warn.configure(text=f"Exported {len(self._items)} catalog records without decoding every image.")

    def _export_page(self):
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".png", initialfile=self.KIND+"_page.png")
        if not path:
            return
        page = self.thumbs._filtered[self.thumbs._page*self.thumbs.PAGE_SIZE:(self.thumbs._page+1)*self.thumbs.PAGE_SIZE]
        if not page:
            return
        out = Image.new("RGB", (800, ((len(page)+4)//5)*110), (40,40,48))
        draw = ImageDraw.Draw(out)
        for i, (key,_loader,label) in enumerate(page):
            try:
                im = self.catalog.thumbnail(key, 80)
                x,y = (i%5)*160, (i//5)*110
                out.paste(im, (x,y+24), im)
                draw.text((x+2,y+2), key.split("|")[-2:][0]+" / "+key.split("|")[-1], fill="white")
            except Exception:
                continue
        out.save(path)
        self.warn.configure(text=f"Exported the {len(page)} filtered page assets to {Path(path).name}.")

"""Battle UI Ports — the Ports view for the battle UI (:mod:`ffd.ports.battle_ui`).

One item paints the Mobile jar's UI bitmaps into the Android UI sheets:

* **Left:** the chapter that gives the status-overlay animations, whether the jar was found,
  the groups (numbers, cursors, status, windows), *Add to set* / *Update item* / *Remove*.
* **Centre:** *Sheets* — ``sysimg0`` / ``sysimg1``, Android original beside the ported sheet;
  *Status overlays* — each of the eleven overlays frame by frame, Mobile (jar-exact drawing,
  2x) above the converted record (FFOracle's Android animation model); *Windows* — a window
  drawn the Android way with the original and the ported frame, and the Mobile window.
"""

from __future__ import annotations

import queue
import threading
import traceback

from ..gui_stub import tk, ttk
from ..gui_core.base import TabBase
from .model import PortItem
from .session import get_session

GROUP_TEXT = (("numbers", "damage / heal numbers"), ("cursors", "hand and act cursor"),
              ("status", "status icons and overlays"), ("windows", "window and gauge frames"))


class BattleUIPortTab(TabBase):
    LABEL = "UI Ports"

    def __init__(self, parent, data):
        super().__init__(parent, data)
        self.sess = get_session(self.data)
        self.sess.add_listener(self._refresh_item)
        self._job = 0
        self._results = queue.Queue()
        self.result = None
        self.frames = []            # [(mobile, android), ...] of the shown overlay
        self.frame = 0
        self.playing = False
        self._photos = []
        self._build()
        self._refresh_item()
        self.after_idle(self._reload)

    # ------------------------------------------------------------------ layout
    def _build(self):
        hp = ttk.Panedwindow(self, orient="horizontal")
        hp.pack(fill="both", expand=True, padx=6, pady=6)
        left = ttk.Frame(hp)
        hp.add(left, weight=1)
        r = 0
        ttk.Label(left, text="Mobile source", font=("TkDefaultFont", 9, "bold")).grid(row=r, column=0, sticky="w")
        r += 1
        self.slot_var = tk.StringVar()
        self.slot_cb = ttk.Combobox(left, textvariable=self.slot_var, state="readonly", width=24)
        self.slot_cb.grid(row=r, column=0, sticky="ew"); r += 1
        self.jar_lbl = ttk.Label(left, text="", wraplength=260, foreground="#555")
        self.jar_lbl.grid(row=r, column=0, sticky="w"); r += 1
        ttk.Label(left, text="Port", font=("TkDefaultFont", 9, "bold")).grid(row=r, column=0, sticky="w", pady=(6, 0))
        r += 1
        self.gv = {}
        for key, text in GROUP_TEXT:
            self.gv[key] = tk.BooleanVar(value=True)
            ttk.Checkbutton(left, text=text, variable=self.gv[key]).grid(row=r, column=0, sticky="w"); r += 1
        ttk.Label(left, text="Digits, status icons and the window frame at 2x; the hand at 2x on a "
                             "slightly larger sprite; the act cursor and gauge frame at 1x (Android "
                             "kept Mobile's pixel size there). Window body and gauge fill colours "
                             "are drawn by code and stay Android's.",
                  wraplength=260, foreground="#555", justify="left").grid(row=r, column=0, sticky="w"); r += 1
        bar = ttk.Frame(left)
        bar.grid(row=r, column=0, sticky="ew", pady=6); r += 1
        ttk.Button(bar, text="Preview", command=self._render).pack(side="left", padx=1)
        self.add_btn = ttk.Button(bar, text="Add to set", command=self._add)
        self.add_btn.pack(side="left", padx=1)
        ttk.Button(bar, text="Remove", command=self._remove).pack(side="left", padx=1)
        self.item_lbl = ttk.Label(left, text="", wraplength=260)
        self.item_lbl.grid(row=r, column=0, sticky="w"); r += 1
        self.msg = ttk.Label(left, text="", wraplength=260, justify="left", foreground="#555")
        self.msg.grid(row=r, column=0, sticky="w"); r += 1
        left.grid_columnconfigure(0, weight=1)

        mid = ttk.Frame(hp)
        hp.add(mid, weight=4)
        self.nb = ttk.Notebook(mid)
        self.nb.pack(fill="both", expand=True)
        sh = ttk.Frame(self.nb)
        self.nb.add(sh, text="Sheets")
        self.sheet_view = self._scroll_canvas(sh)
        st = ttk.Frame(self.nb)
        self.nb.add(st, text="Status overlays")
        bar = ttk.Frame(st)
        bar.pack(side="bottom", fill="x", pady=2)
        ttk.Label(bar, text="overlay").pack(side="left")
        self.anim_var = tk.StringVar(value="0")
        ac = ttk.Spinbox(bar, from_=0, to=10, textvariable=self.anim_var, width=4, command=self._render_status)
        ac.pack(side="left", padx=4)
        self.play_btn = ttk.Button(bar, text="▶", width=3, command=self._toggle_play)
        self.play_btn.pack(side="left")
        ttk.Button(bar, text="▶|", width=3, command=lambda: self._step(1)).pack(side="left")
        self.frame_lbl = ttk.Label(bar, text="", width=30)
        self.frame_lbl.pack(side="left", padx=6)
        body = ttk.Frame(st)
        body.pack(fill="both", expand=True)
        self.status_view = self._scroll_canvas(body)
        wn = ttk.Frame(self.nb)
        self.nb.add(wn, text="Windows")
        self.win_view = self._scroll_canvas(wn)

    @staticmethod
    def _scroll_canvas(parent):
        c = tk.Canvas(parent, bg="#202024", highlightthickness=0)
        vs = ttk.Scrollbar(parent, orient="vertical", command=c.yview)
        hs = ttk.Scrollbar(parent, orient="horizontal", command=c.xview)
        c.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        c.grid(row=0, column=0, sticky="nsew")
        vs.grid(row=0, column=1, sticky="ns")
        hs.grid(row=1, column=0, sticky="ew")
        parent.grid_rowconfigure(0, weight=1)
        parent.grid_columnconfigure(0, weight=1)
        return c

    # ------------------------------------------------------------------ data
    def on_data_change(self):
        if hasattr(self, "slot_cb"):
            self.after_idle(self._reload)

    def _item(self):
        return next((i for i in reversed(self.sess.portset.items) if i.kind == "battle_ui"), None)

    def _reload(self):
        try:
            src = self.sess.sources()
        except Exception as e:
            self.msg.configure(text=f"sources: {e}")
            return
        slots = [s for s in src.labels() if "btlanm.dat" in src.files(s)]
        self.slot_cb.configure(values=slots)
        it = self._item()
        if it is not None and it.source.get("slot") in slots:
            self.slot_var.set(it.source["slot"])
        elif self.slot_var.get() not in slots:
            self.slot_var.set(next((s for s in slots if "gladiator" in s.lower()), (slots or [""])[-1]))
        if src.jar:
            self.jar_lbl.configure(text="Mobile jar: " + ", ".join(sorted(src.jar)))
        else:
            self.jar_lbl.configure(text="The Mobile jar was not found: open it (Files) or put it at "
                                        "Mobile/Final_Fantasy_Legends.jar ($FFL_MOBILE_JAR).")

    def _groups(self):
        return [k for k, _t in GROUP_TEXT if self.gv[k].get()]

    def _refresh_item(self):
        if not hasattr(self, "item_lbl"):
            return
        it = self._item()
        if it is None:
            self.item_lbl.configure(text="not in the port set")
            self.add_btn.configure(text="Add to set")
            return
        self.item_lbl.configure(text=("" if it.enabled else "(off) ") + it.label())
        self.add_btn.configure(text="Update item")
        groups = (it.options or {}).get("groups")
        if groups is not None:
            for k, _t in GROUP_TEXT:
                self.gv[k].set(k in groups)

    def _add(self):
        new = PortItem("battle_ui", {"slot": self.slot_var.get()} if self.slot_var.get() else {},
                       {"mode": "replace"}, {"groups": self._groups()})
        old = self._item()
        if old is not None:
            new.id, new.enabled = old.id, old.enabled
            self.sess.portset.items[self.sess.portset.items.index(old)] = new
        else:
            self.sess.portset.items.append(new)
        self.sess.changed()

    def _remove(self):
        it = self._item()
        if it is not None:
            self.sess.portset.items.remove(it)
            self.sess.changed()

    # ------------------------------------------------------------------ work
    def _start(self, kind, fn):
        self._job += 1
        job = self._job
        self.msg.configure(text="rendering…")

        def work():
            try:
                res = (kind, fn(), None)
            except Exception as e:
                traceback.print_exc()
                res = (kind, None, str(e))
            self._results.put((job, res))      # Tk is only touched from the main thread (_poll)

        threading.Thread(target=work, daemon=True).start()
        self.after(60, self._poll)

    def _poll(self):
        try:
            job, res = self._results.get_nowait()
        except queue.Empty:
            self.after(60, self._poll)
            return
        if job != self._job:
            return
        kind, val, err = res
        if err:
            self.msg.configure(text=f"cannot convert: {err}")
            return
        if kind == "port":
            self.result, sheets_img, win_img, notes = val
            self._notes = "\n".join(notes)
            self.msg.configure(text=self._notes)
            self._show_image(self.sheet_view, sheets_img, "_sheet_photo")
            self._show_image(self.win_view, win_img, "_win_photo")
            self.nb.select(0)
            self._render_status()
        else:
            self.frames = val
            self.frame = 0
            self.msg.configure(text=getattr(self, "_notes", ""))
            self._show_status()

    def _port(self, slot: str, groups):
        from . import battle_ui as BU
        base, src = self.sess.base(), self.sess.sources()
        sheets = {k: base.original_image(st) for k, st in BU.SHEETS.items()}
        if any(v is None for v in sheets.values()) or base.file("sysanm.dat") is None:
            raise LookupError("the Android base has no sysimg0_0 / sysimg1_0 / sysanm.dat")
        files = src.files(slot) if slot else {}
        res = BU.port_battle_ui(src.jar, sheets, base.file("sysanm.dat"), files.get("btlanm.dat"), groups)
        return base, src, files, sheets, res

    def _render(self):
        slot, groups = self.slot_var.get(), self._groups()

        def fn():
            from PIL import Image
            from . import battle_ui as BU
            base, src, _files, sheets, res = self._port(slot, groups)
            panes = [BU.sheet_preview(sheets[k], res.sheets.get(st, sheets[k]), 2) for k, st in BU.SHEETS.items()]
            img = Image.new("RGBA", (max(p.width for p in panes), sum(p.height for p in panes) + 12), (32, 32, 36, 255))
            y = 0
            for pn in panes:
                img.alpha_composite(pn, (0, y))
                y += pn.height + 12
            sa_old = BU.SysAnm(base.file("sysanm.dat"))
            sa_new = BU.SysAnm(res.sysanm) if res.sysanm else sa_old
            new0 = res.sheets.get("sysimg0_0", sheets[0])
            wins = [BU.android_window(sheets[0], sa_old.record(0), 200, 72),
                    BU.android_window(new0, sa_new.record(0), 200, 72),
                    BU.mobile_window(BU.jar_bitmap(src.jar["icon_all.bmp"]), 100, 36).resize((200, 72), Image.NEAREST)]
            win = Image.new("RGBA", (3 * 216 + 8, 88), (70, 96, 70, 255))
            for i, w in enumerate(wins):
                win.alpha_composite(w, (8 + 216 * i, 8))
            win = win.resize((win.width * 2, win.height * 2), Image.NEAREST)
            notes = [f"{len(res.pieces)} pictures painted"
                     + (", status overlays rebuilt" if res.status is not None else "")] + res.notes
            notes.append("Windows: Android original | ported frame (Android body) | Mobile")
            return res, img, win, notes
        self._start("port", fn)

    def _render_status(self):
        if self.result is None or self.result.status is None:
            return
        slot = self.slot_var.get()
        try:
            anim = int(self.anim_var.get())
        except ValueError:
            anim = 0
        res = self.result

        def fn():
            from . import battle_ui as BU
            src = self.sess.sources()
            btl = src.files(slot).get("btlanm.dat")
            return BU.status_frames(btl, BU.jar_bitmap(src.jar["btl_system.bmp"]), res.status,
                                    res.sheets["sysimg1_0"], anim, 48, (128, 128), (72, 72, 88))
        self._start("status", fn)

    # ------------------------------------------------------------------ drawing
    def _show_image(self, canvas, img, attr):
        from ..gui_stub import ImageTk
        canvas.delete("all")
        ph = ImageTk.PhotoImage(img)
        setattr(self, attr, ph)
        canvas.create_image(0, 0, anchor="nw", image=ph)
        canvas.configure(scrollregion=(0, 0, img.width, img.height))

    def _show_status(self):
        from PIL import Image
        from ..gui_stub import ImageTk
        v = self.status_view
        v.delete("all")
        self._photos = []
        if not self.frames:
            return
        m, a = self.frames[min(self.frame, len(self.frames) - 1)]
        z = 3
        y = 4
        for title, im in (("Mobile — jar-exact drawing, 2x", m), ("Converted — Android animation model", a)):
            v.create_text(6, y, text=title, anchor="nw", fill="#ccc")
            y += 18
            big = im.convert("RGB").resize((im.width * z, im.height * z), Image.NEAREST)
            ph = ImageTk.PhotoImage(big)
            self._photos.append(ph)
            v.create_image(4, y, anchor="nw", image=ph)
            y += big.height + 8
        v.configure(scrollregion=(0, 0, 128 * z + 8, y))
        self.frame_lbl.configure(text=f"Mobile frame {self.frame} / {len(self.frames) - 1} (tick {2 * self.frame})")

    def _step(self, d):
        if self.frames:
            self.frame = (self.frame + d) % len(self.frames)
            self._show_status()

    def _toggle_play(self):
        self.playing = not self.playing
        self.play_btn.configure(text="❚❚" if self.playing else "▶")
        if self.playing:
            self._tick()

    def _tick(self):
        if not self.playing:
            return
        self._step(1)
        self.after(66, self._tick)          # 15 fps, the Mobile frame rate

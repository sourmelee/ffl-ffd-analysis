"""Browse and export Mobile and Android audio, including MLD-to-MIDI batches."""

from __future__ import annotations

import os
import tempfile
import threading
from pathlib import Path
from queue import Empty, SimpleQueue

from ..gui_stub import (
    tk, ttk, filedialog, messagebox, ScrolledText,
)
from ..music.parser import parse_snd
from ..gui_core.helpers import open_in_default_app
from ..gui_core.base import TabBase
from ..tools_view.settings import shared as tool_settings
from .midi import MldTrack, export_mld_batch, is_mld_player_jar


# Loose streamed audio the Android port may ship alongside snd.dat.
_ANDROID_AUDIO_EXTS = (".ogg", ".mp3", ".wav", ".m4a", ".mid", ".mmf", ".mld")
_MIDI_SETTINGS = "music_mld_midi"


class MusicTab(TabBase):
    LABEL = "Music"

    def __init__(self, parent, data):
        super().__init__(parent, data)

        # ---- Source toggle ------------------------------------------------
        top = ttk.Frame(self); top.pack(fill="x", padx=6, pady=4)
        ttk.Label(top, text="Source:").pack(side="left")
        self.src_var = tk.StringVar(value="Mobile")
        for v in ("Mobile", "Android"):
            ttk.Radiobutton(top, text=v, variable=self.src_var, value=v,
                            command=self.refresh).pack(side="left", padx=4)
        ttk.Label(top, text=("(Mobile = MFi/.mld melodies in snd.dat across "
                             "all loaded chapters;  Android = snd.dat melodies "
                             "+ streamed ogg/mp3 in the .obb)")
                  ).pack(side="left", padx=8)

        # ---- Body: track list + info pane ---------------------------------
        body = ttk.Frame(self); body.pack(fill="both", expand=True, padx=6, pady=4)
        left = ttk.Frame(body); left.pack(side="left", fill="y")
        ttk.Label(left, text="Tracks").pack(anchor="w")
        self.lst = tk.Listbox(left, width=48, height=24, exportselection=False)
        self.lst.pack(side="left", fill="y")
        sb = ttk.Scrollbar(left, command=self.lst.yview); sb.pack(side="left", fill="y")
        self.lst.config(yscrollcommand=sb.set)
        self.lst.bind("<<ListboxSelect>>", lambda e: self._on_select())

        right = ttk.Frame(body); right.pack(side="left", fill="both", expand=True, padx=8)
        self.info = ScrolledText(right, height=12, wrap="word")
        self.info.pack(fill="both", expand=True)

        # ---- Action bar ---------------------------------------------------
        btns = ttk.Frame(self); btns.pack(fill="x", padx=6, pady=4)
        self.btn_save = ttk.Button(btns, text="Save .mld...", command=self._save,
                                   state="disabled")
        self.btn_save.pack(side="left", padx=2)
        self.btn_open = ttk.Button(btns, text="Open in default app",
                                   command=self._open, state="disabled")
        self.btn_open.pack(side="left", padx=2)
        self.btn_all = ttk.Button(btns, text="Export all...",
                                  command=self._export_all, state="disabled")
        self.btn_all.pack(side="left", padx=2)
        self.btn_mid = ttk.Button(btns, text="Extract all .mld + MIDI...",
                                  command=self._export_midi, state="disabled")
        self.btn_mid.pack(side="left", padx=2)
        self.note = ttk.Label(btns, text="", foreground="#a00")
        self.note.pack(side="left", padx=12)

        # Each entry: {name, data, ext, fname, info}
        self.entries = []
        self._converting = False
        self.on_data_change()

    # -----------------------------------------------------------------------
    def on_data_change(self):
        self._sources = {"Mobile": self._load_mobile(), "Android": self._load_android()}
        self._mld_tracks = [MldTrack(source, entry["fname"], entry["data"])
                            for source, (entries, _) in self._sources.items()
                            for entry in entries if entry["ext"].lower() == ".mld"]
        self.refresh()

    def refresh(self):
        self.entries, note = self._sources[self.src_var.get()]
        self.lst.delete(0, "end")
        self.info.delete("1.0", "end")
        self.btn_save.config(state="disabled")
        self.btn_open.config(state="disabled")
        self.btn_all.config(state="normal" if self.entries else "disabled")
        self._update_midi_button()
        self.note.config(text=note or ("" if self.entries else "No audio tracks found."))

        for e in self.entries:
            self.lst.insert("end", e["name"])

    def _update_midi_button(self):
        self.btn_mid.config(
            text="Converting .mld..." if self._converting else "Extract all .mld + MIDI...",
            state="normal" if self._mld_tracks and not self._converting else "disabled",
        )

    # ---- loaders ----------------------------------------------------------
    @staticmethod
    def _snd_entries(tracks, source):
        """List parsed snd.dat SndEntry items under a source label."""
        for e in tracks:
            name = "%s   %s[%03d]   %s" % (source, e.bank_role, e.index, e.fmt)
            fname = "%s__%s_%03d%s" % (
                source.replace("/", "_"), e.bank_role, e.index, e.ext)
            extra = ""
            if e.fmt == "MFi":
                extra = ("MFi (DoCoMo). Raw .mld preserves the original audio data.\n"
                         "Use Extract all .mld + MIDI to export both formats.\n")
            yield {
                "name": name,
                "data": e.data,
                "ext": e.ext,
                "fname": fname,
                "info": ("%s melody -- %s\n"
                         "Bank %d (%s), slot %d\n"
                         "Size: %d bytes\n"
                         "Magic: %r   Header: %s\n%s" % (
                             e.fmt, source, e.bank, e.bank_role, e.index,
                             len(e.data), e.data[:4],
                             e.data[:12].hex(" "), extra)),
            }

    @staticmethod
    def _loose_entry(fname, raw, source=None):
        ext = "." + fname.rsplit(".", 1)[-1]
        name = f"{source}   {fname}" if source else fname
        out_name = f"{source}__{fname}" if source else fname
        return {
            "name": name, "data": raw, "ext": ext,
            "fname": out_name.replace("/", "_").replace("\\", "_"),
            "info": f"{name}\nSize: {len(raw)} bytes\nFormat: {ext}\n",
        }

    def _load_mobile(self):
        entries = []
        errs = []
        for slot, blob in self.data.find_in_sp_any_chapter("snd.dat"):
            try:
                entries.extend(self._snd_entries(parse_snd(blob), source=slot))
            except Exception as exc:
                errs.append("%s: %s" % (slot, exc))
        for slot, files in self.data.sp_slots.items():
            if files:
                entries.extend(self._loose_entry(fname, raw, slot) for fname, raw in files.items()
                               if fname.lower().endswith(".mld"))
        if errs:
            return entries, "Mobile parse errors: " + "; ".join(errs)
        return entries, "" if entries else "Load Mobile .sp files with audio via the Files tab."

    def _load_android(self):
        if "obb" not in self.data.archives_loaded():
            return [], "Load the Android .obb via the Files tab."
        entries = []
        note = ""
        # (a) MFi melodies in the Android snd.dat (identical container layout).
        snd = self.data.in_obb("snd.dat")
        if snd:
            try:
                entries.extend(self._snd_entries(parse_snd(snd), source="android/snd.dat"))
            except Exception as exc:
                note = "Android snd.dat parse error: %s" % exc
        # (b) loose streamed audio assets (ogg/mp3/...).
        entries.extend(self._loose_entry(fname, raw) for fname, raw in self.data.list_obb_all()
                       if fname.lower().endswith(_ANDROID_AUDIO_EXTS))
        return entries, note

    # ---- selection / single export ---------------------------------------
    def _on_select(self):
        sel = self.lst.curselection()
        if not sel:
            return
        e = self.entries[sel[0]]
        self.info.delete("1.0", "end")
        self.info.insert("1.0", e["info"])
        self.btn_save.config(state="normal")
        self.btn_open.config(state="normal")
        self.btn_save.config(text="Save %s..." % e["ext"])

    def _save(self):
        sel = self.lst.curselection()
        if not sel:
            return
        e = self.entries[sel[0]]
        path = filedialog.asksaveasfilename(
            defaultextension=e["ext"],
            initialfile=e["fname"],
            filetypes=[(e["ext"][1:].upper(), "*" + e["ext"]),
                       ("All files", "*.*")])
        if not path:
            return
        try:
            Path(path).write_bytes(e["data"])
            messagebox.showinfo("Saved", "Wrote %d bytes to:\n%s"
                                % (len(e["data"]), path))
        except Exception as exc:
            messagebox.showerror("Save failed", str(exc))

    def _export_all(self):
        if not self.entries:
            messagebox.showinfo("Export all", "No tracks loaded.")
            return
        dirpath = filedialog.askdirectory(
            title="Choose a folder to export all %d audio file(s) into"
                  % len(self.entries))
        if not dirpath:
            return
        base = Path(dirpath)
        n = err = 0
        for e in self.entries:
            try:
                (base / e["fname"]).write_bytes(e["data"])
                n += 1
            except Exception:
                err += 1
        msg = "Exported %d file(s) to:\n%s" % (n, base)
        if err:
            msg += "\n%d file(s) failed to write." % err
        messagebox.showinfo("Export all", msg)

    def _open(self):
        sel = self.lst.curselection()
        if not sel:
            return
        e = self.entries[sel[0]]
        try:
            tdir = tempfile.mkdtemp(prefix="ffd_audio_")
            p = Path(tdir) / e["fname"]
            p.write_bytes(e["data"])
            open_in_default_app(str(p))
        except Exception as exc:
            messagebox.showerror("Open failed", str(exc))

    def _export_midi(self):
        if self._converting or not self._mld_tracks:
            return
        settings = tool_settings()
        java = settings.path("java")
        if not java:
            messagebox.showerror("MLD to MIDI", "Install a Java JDK 11 or newer, then choose its "
                                 "java executable under Tools > Tool Runner > Your files.", parent=self)
            return

        jar_path = os.environ.get("FFD_MLD_PLAYER") or settings.remembered(_MIDI_SETTINGS).get("jar")
        jar = Path(jar_path).expanduser() if jar_path else None
        if jar is None or not is_mld_player_jar(jar):
            selection = filedialog.askopenfilename(
                parent=self, title="Select your copy of mld-player.jar",
                initialfile="mld-player.jar", filetypes=[("Java archive", "*.jar")],
            )
            if not selection:
                return
            jar = Path(selection)
            if not is_mld_player_jar(jar):
                messagebox.showerror("MLD to MIDI", "Choose the MLD Player JAR with the MIDI bridge exporter.",
                                     parent=self)
                return

        tracks = self._mld_tracks[:]
        selection = filedialog.askdirectory(
            parent=self, mustexist=True,
            title=f"Export {len(tracks)} MLD files and their MIDI versions from all loaded sources",
        )
        if not selection:
            return
        destination = Path(selection)
        self._converting = True
        self._update_midi_button()
        completed = SimpleQueue()

        def convert():
            try:
                completed.put(export_mld_batch(tracks, destination, java, jar))
            except Exception as exc:
                completed.put(exc)

        def finish():
            try:
                result = completed.get_nowait()
            except Empty:
                self.after(100, finish)
                return
            self._converting = False
            self._update_midi_button()
            if isinstance(result, Exception):
                messagebox.showerror("MLD to MIDI", str(result), parent=self)
                return
            if result.converted:
                settings.remember(_MIDI_SETTINGS, {"jar": str(jar.resolve())})
                settings.save()
            summary = (f"Extracted {result.extracted} .mld files and converted {result.converted} to MIDI."
                       f"\n\n{result.folder}")
            if result.report:
                if result.failed:
                    summary += f"\n\nFailed tracks: {result.failed}."
                summary += f"\nSee {result.report.name} for details."
                messagebox.showwarning("MLD to MIDI", summary, parent=self)
            else:
                messagebox.showinfo("MLD to MIDI", summary, parent=self)

        threading.Thread(target=convert, daemon=True, name="mld-midi-export").start()
        self.after(100, finish)

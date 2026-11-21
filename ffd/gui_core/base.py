"""Tab base class — subscribes to FFData change notifications."""

from __future__ import annotations

from ..data.ffdata import FFData
from ..gui_stub import ttk


class TabBase(ttk.Frame):
    def __init__(self, parent, data):
        super().__init__(parent)
        # Accept either an FFData directly (the normal case) or an object
        # that exposes a .data attribute (legacy wrapper case).
        if hasattr(data, "sp_slots") and hasattr(data, "add_listener"):
            self.data: FFData = data
        elif hasattr(data, "data"):
            self.data: FFData = data.data
        else:
            self.data: FFData = data
        self._managed = False
        self._active = True
        self._dirty = False
        self._refresh_job = None
        self.data.add_listener(self.request_refresh)

    def request_refresh(self):
        """Coalesce load notifications; hidden managed views refresh on activation."""
        self._dirty = True
        if self._managed and not self._active:
            return
        if self._refresh_job is None:
            self._refresh_job = self.after_idle(self._refresh_if_needed)

    def _refresh_if_needed(self):
        if self._refresh_job:
            self.after_cancel(self._refresh_job)
        self._refresh_job = None
        if self._dirty and (self._active or not self._managed):
            self._dirty = False
            self.on_data_change()

    def set_visible(self, visible):
        self._managed = True
        was_active = self._active
        if self._active and not visible:
            self.on_hide()
        self._active = visible
        if visible:
            self._refresh_if_needed()
            if not was_active:
                self.on_show()

    def on_hide(self):
        """Playback views stop their timers here; background analyses may continue."""

    def on_show(self):
        """Resume presentation work when a view becomes visible."""

    def destroy(self):
        if getattr(self, "_refresh_job", None):
            self.after_cancel(self._refresh_job)
            self._refresh_job = None
        self.on_hide()
        if hasattr(getattr(self, "data", None), "remove_listener"):
            self.data.remove_listener(self.request_refresh)
        super().destroy()

    def on_data_change(self):
        """Override in subclasses to refresh from updated FFData."""

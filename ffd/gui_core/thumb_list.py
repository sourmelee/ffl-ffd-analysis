"""Searchable, paged thumbnail list. Only one page owns Tk images/widgets."""
from PIL import Image
from ..gui_stub import tk, ttk, ImageTk
from ..services.cache import ByteLRU


class ThumbList(ttk.Frame):
    PAGE_SIZE = 40

    def __init__(self, parent, on_select, thumb_size=64):
        super().__init__(parent)
        self.on_select, self.thumb_size = on_select, thumb_size
        self._items, self._filtered, self._photos = [], [], []
        self._by_key = {}
        self._selected = None
        self._page, self._job, self._generation = 0, None, 0
        self._thumb_cache = ByteLRU(8*1024*1024, 160)
        self.search = tk.StringVar()
        bar = ttk.Frame(self)
        bar.pack(fill="x")
        ttk.Entry(bar, textvariable=self.search).pack(side="left", fill="x", expand=True)
        ttk.Button(bar, text="Clear", command=lambda: self.search.set("")).pack(side="left")
        self.search.trace_add("write", lambda *_: self._filter())
        style = f"Thumb{thumb_size}.Treeview"
        ttk.Style(self).configure(style, rowheight=thumb_size+10)
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(body, columns=("label",), show="tree", selectmode="browse", style=style)
        self.tree.column("#0", width=thumb_size+16, minwidth=thumb_size+16, stretch=False)
        self.tree.column("label", width=260, minwidth=100)
        sb = ttk.Scrollbar(body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self._select)
        self.tree.bind("<Control-Next>", lambda _e: self._turn(1))
        self.tree.bind("<Control-Prior>", lambda _e: self._turn(-1))
        foot = ttk.Frame(self)
        foot.pack(fill="x")
        self.prev = ttk.Button(foot, text="Previous", command=lambda: self._turn(-1))
        self.prev.pack(side="left")
        self.next = ttk.Button(foot, text="Next", command=lambda: self._turn(1))
        self.next.pack(side="right")
        self.count = ttk.Label(foot)
        self.count.pack(side="left", padx=4)
        self.bind("<Destroy>", self._destroyed, add="+")

    def _destroyed(self, event):
        if event.widget is self:
            self._cancel()

    def _cancel(self):
        self._generation += 1
        if self._job:
            self.after_cancel(self._job)
            self._job = None

    def clear(self):
        self._cancel()
        self._items, self._filtered, self._photos = [], [], []
        self._by_key.clear()
        self._thumb_cache.clear()
        self._selected = None
        self._page = 0
        self.tree.delete(*self.tree.get_children())
        self.count.configure(text="0 assets")

    def set_items(self, items):
        self.clear()
        self._items = list(items)
        self._by_key = {k: (image, label) for k, image, label in self._items}
        self._filter()

    def add(self, key, image, label):
        """Compatibility with old tabs; image may now be a zero-argument loader."""
        self._items.append((key, image, label))
        self._by_key[key] = image, label
        if self._job:
            self.after_cancel(self._job)
        self._job = self.after_idle(self._filter)

    def _filter(self):
        self._cancel()
        terms = self.search.get().lower().split()
        self._filtered = [row for row in self._items if all(t in row[2].lower() for t in terms)]
        self._page = 0
        self._render_page()

    def _turn(self, delta):
        pages = max(1, (len(self._filtered)+self.PAGE_SIZE-1)//self.PAGE_SIZE)
        self._page = max(0, min(pages-1, self._page+delta))
        self._render_page()
        return "break"

    def _render_page(self):
        self._cancel()
        self.tree.delete(*self.tree.get_children())
        self._photos = []
        start = self._page*self.PAGE_SIZE
        page = self._filtered[start:start+self.PAGE_SIZE]
        for key, _image, label in page:
            self.tree.insert("", "end", iid=key, values=(label,))
        self.count.configure(text=f"{start+1 if page else 0}–{start+len(page)} / {len(self._filtered)}")
        self.prev.configure(state="normal" if start else "disabled")
        self.next.configure(state="normal" if start+len(page) < len(self._filtered) else "disabled")
        if self._selected and self.tree.exists(self._selected):
            self.tree.selection_set(self._selected)
        generation = self._generation
        self._job = self.after(1, lambda: self._load_page(page, 0, generation))

    def _load_page(self, page, offset, generation):
        self._job = None
        if generation != self._generation or offset >= len(page):
            return
        key, image, label = page[offset]
        try:
            thumb = self._thumb_cache.get(key)
            if thumb is None:
                if callable(image):
                    image = image()
                if image is not None:
                    thumb = image.copy()
                    thumb.thumbnail((self.thumb_size, self.thumb_size), Image.Resampling.NEAREST)
                    self._thumb_cache[key] = thumb
            if thumb is not None:
                ph = ImageTk.PhotoImage(thumb, master=self)
                self._photos.append(ph)
                self.tree.item(key, image=ph)
        except Exception as exc:
            self.tree.item(key, values=(f"{label}\nPreview error: {type(exc).__name__}",))
        self._job = self.after(1, lambda: self._load_page(page, offset+1, generation))

    def _select(self, _event=None):
        selected = self.tree.selection()
        if selected and selected[0] != self._selected:
            self._selected = selected[0]
            self.on_select(self._selected)

    def _click(self, key):
        keys = [row[0] for row in self._filtered]
        if key in keys and not self.tree.exists(key):
            self._page = keys.index(key)//self.PAGE_SIZE
            self._render_page()
        if self.tree.exists(key):
            self.tree.selection_set(key)
            self.tree.see(key)
        self._selected = key
        self.on_select(key)

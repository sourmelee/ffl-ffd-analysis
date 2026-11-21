"""Integer-zoom image viewer with viewport-sized Tk images and pixel inspection."""
import math
from PIL import Image
from ..gui_stub import tk, ttk, filedialog, ImageTk


class ImagePanel(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        self._zoom, self._img, self._photo = 1, None, None
        self._job, self._pixel, self._image_item = None, "", None
        bar = ttk.Frame(self)
        bar.pack(fill="x")
        for label, command in (("−", self.zoom_out), ("+", self.zoom_in), ("1:1", self.actual_size), ("Fit", self.fit)):
            ttk.Button(bar, text=label, width=4, command=command).pack(side="left", padx=1, pady=2)
        self._zoom_lbl = ttk.Label(bar, text="100%")
        self._zoom_lbl.pack(side="left", padx=4)
        self.background = tk.StringVar(value="dark")
        bg = ttk.Combobox(bar, textvariable=self.background, values=("dark", "white", "magenta"), state="readonly", width=8)
        bg.pack(side="left")
        bg.bind("<<ComboboxSelected>>", lambda _e: self.canvas.configure(bg={"dark":"#222", "white":"#fff", "magenta":"#ff00ff"}[self.background.get()]))
        self._save_btn = ttk.Button(bar, text="Save PNG...", command=self.save_png)
        self._save_btn.pack(side="right", padx=2)
        ttk.Button(bar, text="Copy pixel", command=self._copy_pixel).pack(side="right")
        self._info = ttk.Label(self, text="", foreground="#666", wraplength=1000)
        self._info.pack(fill="x")
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(body, bg="#222", highlightthickness=0)
        hbar = ttk.Scrollbar(body, orient="horizontal", command=lambda *a: self._scroll("x", *a))
        vbar = ttk.Scrollbar(body, orient="vertical", command=lambda *a: self._scroll("y", *a))
        self.canvas.configure(xscrollcommand=hbar.set, yscrollcommand=vbar.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        vbar.grid(row=0, column=1, sticky="ns")
        hbar.grid(row=1, column=0, sticky="ew")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        self.pixel_info = ttk.Label(self, text="Move over the image to inspect source coordinates and RGBA.")
        self.pixel_info.pack(fill="x")
        self.canvas.bind("<Configure>", lambda _e: self._schedule())
        self.canvas.bind("<Motion>", self._hover)
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.canvas.bind("<Button-4>", lambda _e: self._scroll("y", "scroll", -1, "units"))
        self.canvas.bind("<Button-5>", lambda _e: self._scroll("y", "scroll", 1, "units"))
        self.canvas.bind("<ButtonPress-2>", lambda e: self.canvas.scan_mark(e.x,e.y))
        self.canvas.bind("<B2-Motion>", self._pan)

    def destroy(self):
        if self._job:
            self.after_cancel(self._job)
        super().destroy()

    def _scroll(self, axis, *args):
        getattr(self.canvas, axis+"view")(*args)
        self._schedule()

    def _wheel(self, event):
        self._scroll("x" if event.state & 1 else "y", "scroll", -int(event.delta/120) or (-1 if event.delta > 0 else 1), "units")
        return "break"

    def _pan(self, event):
        self.canvas.scan_dragto(event.x,event.y,gain=1)
        self._schedule()

    def _schedule(self):
        if self._job is None:
            self._job = self.after_idle(self._render)

    def show(self, img, info=""):
        self._img = img
        self._info.configure(text=info)
        self.canvas.xview_moveto(0)
        self.canvas.yview_moveto(0)
        self._pixel = ""
        self._render()

    def _render(self):
        if self._job:
            self.after_cancel(self._job)
        self._job = None
        self.canvas.delete("all")
        if self._img is None:
            self._photo = None
            self.canvas.configure(scrollregion=(0,0,0,0))
            return
        z = max(1,int(self._zoom))
        width, height = self._img.size
        self.canvas.configure(scrollregion=(0,0,width*z,height*z))
        vw = min(4096,max(64,self.canvas.winfo_width()))
        vh = min(4096,max(64,self.canvas.winfo_height()))
        x0 = max(0,int(self.canvas.canvasx(0))//z)
        y0 = max(0,int(self.canvas.canvasy(0))//z)
        x1 = min(width,x0+math.ceil(vw/z)+2)
        y1 = min(height,y0+math.ceil(vh/z)+2)
        if x1 <= x0 or y1 <= y0:
            return
        display = self._img.crop((x0,y0,x1,y1))
        if z != 1:
            display = display.resize((display.width*z,display.height*z),Image.Resampling.NEAREST)
        self._photo = ImageTk.PhotoImage(display, master=self)
        self._image_item = self.canvas.create_image(x0*z,y0*z,anchor="nw",image=self._photo)
        self._zoom_lbl.configure(text=f"{z*100}%")

    def _hover(self, event):
        if self._img is None:
            return
        x,y = int(self.canvas.canvasx(event.x)//self._zoom), int(self.canvas.canvasy(event.y)//self._zoom)
        if 0 <= x < self._img.width and 0 <= y < self._img.height:
            # Convert only one pixel when a caller passes P or RGB imagery.
            rgba = self._img.crop((x,y,x+1,y+1)).convert("RGBA").getpixel((0,0))
            self._pixel = f"x={x}, y={y}, RGBA={rgba}, #{rgba[0]:02X}{rgba[1]:02X}{rgba[2]:02X}"
            self.pixel_info.configure(text=self._pixel)

    def _copy_pixel(self):
        if self._pixel:
            self.clipboard_clear()
            self.clipboard_append(self._pixel)

    def zoom_in(self):
        self._zoom = min(16,self._zoom+1)
        self._render()

    def zoom_out(self):
        self._zoom = max(1,self._zoom-1)
        self._render()

    def actual_size(self):
        self._zoom = 1
        self._render()

    def fit(self):
        if self._img is not None:
            self._zoom = min(16,max(1,min(self.canvas.winfo_width()//self._img.width,
                                        self.canvas.winfo_height()//self._img.height)))
        self._render()

    def save_png(self):
        if self._img is not None:
            path = filedialog.asksaveasfilename(parent=self,defaultextension=".png",filetypes=[("PNG","*.png")])
            if path:
                self._img.save(path)

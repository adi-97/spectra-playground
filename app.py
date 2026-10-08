import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from matplotlib.colors import to_hex

import plot_ftir
import plot_xrd
from utilities import OKABE_ITO, PALETTE, csv_columns, parse_peaks

HERE = Path(__file__).resolve().parent
COLOR_CHOICES = PALETTE + ["yellow"]
FORMATS = ["png", "pdf", "svg", "tiff"]
DATA_TYPES = ["auto", "transmittance", "transmittance-fraction", "absorbance"]
HINT = {"foreground": "gray45"}


def to_float(text, name):
    text = str(text).strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        raise ValueError(f"{name}: '{text}' is not a number")


def color_hex(color):
    try:
        return to_hex(OKABE_ITO.get(color, color))
    except ValueError:
        return "#000000"


def open_path(path):
    if sys.platform.startswith("win"):
        os.startfile(path)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])


class SampleDialog(tk.Toplevel):
    def __init__(self, parent, kind, sample):
        super().__init__(parent)
        self.kind, self.sample, self.result = kind, dict(sample), None
        self.title(f"Sample: {Path(sample['file']).name}")
        self.transient(parent)
        self.resizable(False, False)
        body = ttk.Frame(self, padding=12)
        body.pack(fill="both", expand=True)
        self.row = 0

        ttk.Label(body, text="File").grid(row=0, column=0, sticky="w", pady=3)
        ttk.Label(body, text=sample["file"], wraplength=380).grid(row=0, column=1, columnspan=2,
                                                                  sticky="w")
        self.row = 1
        self.label = self.entry(body, "Label", sample.get("label", ""), "name in titles and legend")

        self.color = tk.StringVar(value=sample.get("color", "black"))
        ttk.Label(body, text="Colour").grid(row=self.row, column=0, sticky="w", pady=3)
        box = ttk.Frame(body)
        box.grid(row=self.row, column=1, columnspan=2, sticky="w")
        ttk.Combobox(box, textvariable=self.color, values=COLOR_CHOICES, width=18).pack(side="left")
        self.swatch = tk.Label(box, width=3, relief="solid", bd=1)
        self.swatch.pack(side="left", padx=6)
        ttk.Button(box, text="Pick…", command=self.pick_color).pack(side="left")
        self.color.trace_add("write", lambda *_: self.swatch.config(bg=color_hex(self.color.get())))
        self.swatch.config(bg=color_hex(self.color.get()))
        self.row += 1

        unit = "cm⁻¹" if kind == "ftir" else "° 2θ"
        example = "3300, 1650, 1030" if kind == "ftir" else "10.2, 19.8"
        self.peaks = self.entry(body, "Peaks", sample.get("peaks", "auto"),
                                f"auto | none | positions in {unit}, e.g. {example}")
        self.name_x = self.entry(body, "Name position", sample.get("name_x") or "",
                                 f"{unit} in the comparison; blank = automatic")
        self.note = self.entry(body, "Footer note", sample.get("note", ""),
                               "optional line in the comparison footer")

        if kind == "ftir":
            self.y = tk.StringVar(value=sample.get("y", "auto"))
            ttk.Label(body, text="Data type").grid(row=self.row, column=0, sticky="w", pady=3)
            ttk.Combobox(body, textvariable=self.y, values=DATA_TYPES, state="readonly",
                         width=22).grid(row=self.row, column=1, sticky="w")
            ttk.Label(body, text="auto: max > 3 means %T", **HINT).grid(row=self.row, column=2,
                                                                        sticky="w")
            self.row += 1
            self.baseline = tk.BooleanVar(value=sample.get("baseline", False))
            ttk.Checkbutton(body, text="Rubber-band baseline correction",
                            variable=self.baseline).grid(row=self.row, column=1, columnspan=2,
                                                         sticky="w", pady=3)
            self.row += 1
            smooth = sample.get("smooth") or ["", ""]
            self.band_lam = self.entry(body, "Smoothing λ (bands)", smooth[0],
                                       "after baseline; blank = off, e.g. 1500")
            self.flat_lam = self.entry(body, "Smoothing λ (flat)", smooth[1], "e.g. 100000")
        else:
            columns = csv_columns(sample["file"])
            self.column = tk.StringVar(value=sample.get("column", ""))
            if columns:
                ttk.Label(body, text="Intensity column").grid(row=self.row, column=0, sticky="w",
                                                              pady=3)
                ttk.Combobox(body, textvariable=self.column, values=[""] + columns[1:],
                             state="readonly", width=22).grid(row=self.row, column=1, sticky="w")
                ttk.Label(body, text="blank = second column", **HINT).grid(row=self.row,
                                                                           column=2, sticky="w")
                self.row += 1
            self.wavelength = self.entry(body, "Wavelength (Å)", sample.get("wavelength") or "",
                                         "blank = from file, else the default")

        buttons = ttk.Frame(body)
        buttons.grid(row=self.row, column=0, columnspan=3, sticky="e", pady=(10, 0))
        ttk.Button(buttons, text="OK", command=self.ok).pack(side="left", padx=4)
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="left")
        self.bind("<Return>", lambda _: self.ok())
        self.bind("<Escape>", lambda _: self.destroy())
        self.grab_set()
        self.label.focus_set()
        self.wait_window()

    def entry(self, body, text, value, hint=""):
        ttk.Label(body, text=text).grid(row=self.row, column=0, sticky="w", pady=3)
        widget = ttk.Entry(body, width=25)
        widget.insert(0, str(value))
        widget.grid(row=self.row, column=1, sticky="w")
        ttk.Label(body, text=hint, **HINT).grid(row=self.row, column=2, sticky="w", padx=(6, 0))
        self.row += 1
        return widget

    def pick_color(self):
        chosen = colorchooser.askcolor(color_hex(self.color.get()), parent=self)[1]
        if chosen:
            self.color.set(chosen)

    def ok(self):
        s = self.sample
        try:
            s["label"] = self.label.get().strip() or Path(s["file"]).stem
            s["color"] = self.color.get().strip() or "black"
            color_hex(s["color"])
            s["peaks"] = self.peaks.get().strip() or "auto"
            parse_peaks(s["peaks"])
            s["name_x"] = to_float(self.name_x.get(), "Name position")
            s["note"] = self.note.get().strip()
            if self.kind == "ftir":
                s["y"] = self.y.get()
                s["baseline"] = self.baseline.get()
                band = to_float(self.band_lam.get(), "Smoothing λ (bands)")
                flat = to_float(self.flat_lam.get(), "Smoothing λ (flat)")
                if (band is None) != (flat is None):
                    raise ValueError("Give both smoothing values, or leave both blank.")
                s["smooth"] = [band, flat] if band is not None else None
            else:
                s["column"] = self.column.get()
                s["wavelength"] = to_float(self.wavelength.get(), "Wavelength")
        except ValueError as err:
            messagebox.showerror("Check the values", str(err), parent=self)
            return
        self.result = s
        self.destroy()


class PreviewWindow(tk.Toplevel):
    def __init__(self, parent, result):
        super().__init__(parent)
        self.title("Preview")
        self.geometry("1000x850")
        self.figures = ([("Comparison", result["comparison"])] if result["comparison"] else []) \
            + [(Path(p).stem, p) for p in result["singles"]]
        top = ttk.Frame(self, padding=6)
        top.pack(fill="x")
        ttk.Label(top, text="Figure").pack(side="left")
        self.choice = ttk.Combobox(top, values=[name for name, _ in self.figures],
                                   state="readonly", width=40)
        self.choice.pack(side="left", padx=6)
        self.choice.bind("<<ComboboxSelected>>", lambda _: self.show(self.choice.current()))

        frame = ttk.Frame(self)
        frame.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(frame, bg="white", highlightthickness=0)
        ys = ttk.Scrollbar(frame, orient="vertical", command=self.canvas.yview)
        xs = ttk.Scrollbar(frame, orient="horizontal", command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        ys.pack(side="right", fill="y")
        xs.pack(side="bottom", fill="x")
        self.canvas.pack(fill="both", expand=True)
        self.bind("<MouseWheel>", lambda e: self.canvas.yview_scroll(-e.delta // 120, "units"))
        if self.figures:
            self.choice.current(0)
            self.show(0)

    def show(self, index):
        self.image = tk.PhotoImage(file=str(self.figures[index][1]))
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, image=self.image, anchor="nw")
        self.canvas.configure(scrollregion=(0, 0, self.image.width(), self.image.height()))


class Panel(ttk.Frame):
    def __init__(self, parent, module, kind):
        super().__init__(parent, padding=8)
        self.module, self.kind = module, kind
        self.samples, self.vars = [], {}
        self.last_dir, self.preview_dir = str(HERE.parent), None
        self.columnconfigure(0, weight=3)
        self.columnconfigure(1, weight=2)
        self.rowconfigure(0, weight=3)
        self.rowconfigure(2, weight=1)
        self.build_samples()
        self.build_options()
        self.build_run()
        self.defaults = {"samples": [], "options": self.state()["options"]}

    def build_samples(self):
        frame = ttk.LabelFrame(self, text="Samples (top to bottom = stack order)", padding=6)
        frame.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        cols = ("use", "label", "color", "peaks", "processing", "file")
        self.tree = ttk.Treeview(frame, columns=cols, show="headings", selectmode="extended")
        widths = {"use": 40, "label": 190, "color": 100, "peaks": 190, "processing": 130,
                  "file": 220}
        for c in cols:
            self.tree.heading(c, text="Plot" if c == "use" else c.capitalize())
            self.tree.column(c, width=widths[c], stretch=c in ("peaks", "file"),
                             anchor="center" if c == "use" else "w")
        self.tree.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.bind("<Double-1>", self.on_double)
        self.tree.bind("<Button-1>", self.on_click)
        self.tree.bind("<Delete>", lambda _: self.remove())

        bar = ttk.Frame(frame)
        bar.grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))
        for text, cmd in (("Add files…", self.add_files), ("Edit…", self.edit),
                          ("Remove", self.remove), ("Move up", lambda: self.move(-1)),
                          ("Move down", lambda: self.move(1)),
                          ("Plot on/off", self.toggle)):
            ttk.Button(bar, text=text, command=cmd).pack(side="left", padx=(0, 4))
        ttk.Label(frame, text="Double-click a row to edit it; click the Plot column to "
                              "include or leave out a sample.", **HINT).grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(4, 0))

    def build_options(self):
        frame = ttk.LabelFrame(self, text="Options", padding=8)
        frame.grid(row=0, column=1, sticky="nsew")
        frame.columnconfigure(1, weight=1)
        unit = "cm⁻¹" if self.kind == "ftir" else "° 2θ"
        d = self.module.DEFAULTS
        self.row = 0

        self.add_entry(frame, "xmin", "X min", "", f"{unit}; blank = data range")
        self.add_entry(frame, "xmax", "X max", "", f"{unit}; blank = data range")
        self.add_entry(frame, "all_peaks", "Peaks for all", "",
                       "overrides each sample; auto | none | list")
        self.add_entry(frame, "prominence", "Auto sensitivity", d["prominence"],
                       "fraction of range; lower finds more")
        self.add_entry(frame, "snap_window", "Snap window", d["snap_window"],
                       f"{unit}; listed peaks move to a maximum")
        if self.kind == "xrd":
            self.add_entry(frame, "wavelength", "Wavelength (Å)", d["wavelength"],
                           "for files that don't state it")
        self.add_check(frame, "make_single", "Individual figure for each sample", True)
        self.add_check(frame, "make_comparison", "Stacked comparison figure", True)
        self.add_check(frame, "normalize", "Scale each trace to its tallest labelled peak", True)
        self.add_entry(frame, "title", "Comparison title", "", "optional")
        self.add_entry(frame, "comparison_name", "Comparison file", d["comparison_name"],
                       "file name, no extension")
        ttk.Label(frame, text="Size W × H (in)").grid(row=self.row, column=0, sticky="w", pady=3)
        size = ttk.Frame(frame)
        size.grid(row=self.row, column=1, sticky="w")
        for i, key in enumerate(("width", "height")):
            self.vars[key] = tk.StringVar()
            if i:
                ttk.Label(size, text="×").pack(side="left", padx=3)
            ttk.Entry(size, textvariable=self.vars[key], width=7).pack(side="left")
        ttk.Label(frame, text="blank = automatic", **HINT).grid(row=self.row, column=2,
                                                                sticky="w", padx=(6, 0))
        self.row += 1

        self.add_check(frame, "auto_note", "Automatic footer note", True)
        self.note = tk.Text(frame, height=3, width=30, wrap="word", font=("Segoe UI", 9))
        self.note.grid(row=self.row, column=0, columnspan=3, sticky="ew", pady=(0, 4))
        self.row += 1
        self.vars["auto_note"].trace_add("write", lambda *_: self.sync_note())
        self.sync_note()

        ttk.Label(frame, text="Formats").grid(row=self.row, column=0, sticky="w", pady=3)
        fmts = ttk.Frame(frame)
        fmts.grid(row=self.row, column=1, columnspan=2, sticky="w")
        for f in FORMATS:
            self.vars[f"fmt_{f}"] = tk.BooleanVar(value=True)
            ttk.Checkbutton(fmts, text=f, variable=self.vars[f"fmt_{f}"]).pack(side="left")
        self.row += 1
        self.add_entry(frame, "dpi", "DPI", d["dpi"], "300 for drafts, 600 for print")

        ttk.Label(frame, text="Output folder").grid(row=self.row, column=0, sticky="w", pady=3)
        self.vars["outdir"] = tk.StringVar(value=str(HERE / d["outdir"]))
        out = ttk.Frame(frame)
        out.grid(row=self.row, column=1, columnspan=2, sticky="ew")
        out.columnconfigure(0, weight=1)
        ttk.Entry(out, textvariable=self.vars["outdir"]).grid(row=0, column=0, sticky="ew")
        ttk.Button(out, text="Browse…", command=self.browse_out).grid(row=0, column=1, padx=(4, 0))
        self.row += 1

    def add_entry(self, frame, key, text, value, hint):
        ttk.Label(frame, text=text).grid(row=self.row, column=0, sticky="w", pady=3)
        self.vars[key] = tk.StringVar(value="" if value is None else str(value))
        ttk.Entry(frame, textvariable=self.vars[key], width=16).grid(row=self.row, column=1,
                                                                     sticky="ew")
        ttk.Label(frame, text=hint, **HINT).grid(row=self.row, column=2, sticky="w", padx=(6, 0))
        self.row += 1

    def add_check(self, frame, key, text, value):
        self.vars[key] = tk.BooleanVar(value=value)
        ttk.Checkbutton(frame, text=text, variable=self.vars[key]).grid(
            row=self.row, column=0, columnspan=3, sticky="w", pady=2)
        self.row += 1

    def sync_note(self):
        auto = self.vars["auto_note"].get()
        self.note.configure(state="disabled" if auto else "normal",
                            background="#f0f0f0" if auto else "white")

    def build_run(self):
        bar = ttk.Frame(self)
        bar.grid(row=1, column=0, columnspan=2, sticky="ew", pady=8)
        self.buttons = []
        for text, cmd in (("Preview", lambda: self.start(True)),
                          ("Generate figures", lambda: self.start(False)),
                          ("Open output folder", self.open_out)):
            b = ttk.Button(bar, text=text, command=cmd)
            b.pack(side="left", padx=(0, 6))
            self.buttons.append(b)
        self.status = ttk.Label(bar, text="", **HINT)
        self.status.pack(side="left", padx=8)
        self.log_box = ScrolledText(self, height=8, font=("Consolas", 9), state="disabled")
        self.log_box.grid(row=2, column=0, columnspan=2, sticky="nsew")

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        for i, s in enumerate(self.samples):
            if self.kind == "ftir":
                parts = [] if s.get("y", "auto") == "auto" else [s["y"]]
                parts += ["baseline"] if s.get("baseline") else []
                parts += ["smoothing"] if s.get("smooth") else []
            else:
                parts = [s["column"]] if s.get("column") else []
                parts += [f"λ {s['wavelength']:g} Å"] if s.get("wavelength") else []
            tag = f"c{i}"
            self.tree.tag_configure(tag, foreground=color_hex(s["color"]))
            self.tree.insert("", "end", iid=str(i), tags=(tag,), values=(
                "✔" if s.get("include", True) else "", s["label"], s["color"], s["peaks"],
                ", ".join(parts), Path(s["file"]).name))

    def selected(self):
        return sorted(int(i) for i in self.tree.selection())

    def add_files(self):
        files = filedialog.askopenfilenames(parent=self, initialdir=self.last_dir,
                                            title=f"Add {self.module.NAME} data files",
                                            filetypes=self.module.FILETYPES)
        for f in files:
            self.last_dir = str(Path(f).parent)
            sample = {"file": f, "label": Path(f).stem, "include": True, "peaks": "auto",
                      "color": PALETTE[len(self.samples) % len(PALETTE)]}
            result = SampleDialog(self, self.kind, sample).result
            if result:
                self.samples.append(result)
                self.refresh()

    def edit(self, index=None):
        sel = [index] if index is not None else self.selected()
        if not sel:
            messagebox.showinfo("Edit", "Select a sample first.", parent=self)
            return
        result = SampleDialog(self, self.kind, self.samples[sel[0]]).result
        if result:
            self.samples[sel[0]] = result
            self.refresh()
            self.tree.selection_set(str(sel[0]))

    def on_double(self, event):
        row = self.tree.identify_row(event.y)
        if row and self.tree.identify_column(event.x) != "#1":
            self.edit(int(row))

    def on_click(self, event):
        if self.tree.identify_region(event.x, event.y) == "cell" \
                and self.tree.identify_column(event.x) == "#1":
            self.toggle([int(self.tree.identify_row(event.y))])
            return "break"

    def toggle(self, rows=None):
        for i in rows if rows is not None else self.selected():
            self.samples[i]["include"] = not self.samples[i].get("include", True)
        sel = self.tree.selection()
        self.refresh()
        self.tree.selection_set([r for r in sel if self.tree.exists(r)])

    def remove(self):
        for i in reversed(self.selected()):
            del self.samples[i]
        self.refresh()

    def move(self, step):
        sel = self.selected()
        if not sel:
            return
        for i in sel if step < 0 else reversed(sel):
            j = i + step
            if 0 <= j < len(self.samples) and j not in sel:
                self.samples[i], self.samples[j] = self.samples[j], self.samples[i]
                sel[sel.index(i)] = j
        self.refresh()
        self.tree.selection_set([str(i) for i in sel])

    def browse_out(self):
        folder = filedialog.askdirectory(parent=self, initialdir=self.vars["outdir"].get())
        if folder:
            self.vars["outdir"].set(folder)

    def open_out(self):
        path = Path(self.vars["outdir"].get())
        path.mkdir(parents=True, exist_ok=True)
        open_path(path)

    def collect(self):
        keep = ("file", "label", "color", "peaks", "name_x", "note", "y", "baseline", "smooth",
                "column", "wavelength")
        samples = [{k: s[k] for k in keep if s.get(k) not in (None, "", False)}
                   for s in self.samples if s.get("include", True)]
        if not samples:
            raise ValueError("Add at least one sample and tick it in the Plot column.")
        return samples

    def options(self):
        v = {k: var.get() for k, var in self.vars.items()}
        fmts = [f for f in FORMATS if v[f"fmt_{f}"]]
        if not fmts:
            raise ValueError("Tick at least one output format.")
        parse_peaks(v["all_peaks"], blank=None)
        width, height = to_float(v["width"], "Width"), to_float(v["height"], "Height")
        dpi = to_float(v["dpi"], "DPI")
        opts = {
            "xmin": to_float(v["xmin"], "X min"), "xmax": to_float(v["xmax"], "X max"),
            "all_peaks": v["all_peaks"].strip(),
            "prominence": to_float(v["prominence"], "Auto sensitivity"),
            "snap_window": to_float(v["snap_window"], "Snap window"),
            "make_single": v["make_single"], "make_comparison": v["make_comparison"],
            "normalize": v["normalize"], "title": v["title"].strip(),
            "note": None if v["auto_note"] else self.note.get("1.0", "end").strip(),
            "comparison_name": v["comparison_name"].strip() or None,
            "size": (width, height) if width and height else None,
            "formats": ",".join(fmts), "dpi": int(dpi) if dpi else None,
            "outdir": v["outdir"].strip() or None,
        }
        if self.kind == "xrd":
            opts["wavelength"] = to_float(v["wavelength"], "Wavelength")
        return opts

    def start(self, preview):
        try:
            samples, opts = self.collect(), self.options()
        except ValueError as err:
            messagebox.showerror("Check the values", str(err), parent=self)
            return
        if preview:
            if self.preview_dir:
                shutil.rmtree(self.preview_dir, ignore_errors=True)
            self.preview_dir = tempfile.mkdtemp(prefix="spectra_preview_")
            opts.update(formats="png", dpi=80, outdir=self.preview_dir)
        self.set_busy(True, "Making preview…" if preview else "Generating figures…")
        self.log("—" * 40)
        q = queue.Queue()

        def work():
            try:
                q.put(("done", self.module.run(samples, opts, log=lambda m: q.put(("log", m)))))
            except Exception as err:
                q.put(("error", str(err)))

        threading.Thread(target=work, daemon=True).start()
        self.after(100, self.poll, q, preview, opts["outdir"])

    def poll(self, q, preview, outdir):
        while not q.empty():
            kind, payload = q.get()
            if kind == "log":
                self.log(payload)
                continue
            self.set_busy(False, "")
            if kind == "error":
                self.log(f"ERROR: {payload}")
                messagebox.showerror("Could not plot", payload, parent=self)
            elif preview:
                PreviewWindow(self, payload)
            else:
                self.status.config(text=f"Saved to {outdir}")
            return
        self.after(100, self.poll, q, preview, outdir)

    def set_busy(self, busy, text):
        for b in self.buttons[:2]:
            b.configure(state="disabled" if busy else "normal")
        self.status.config(text=text)
        self.configure(cursor="watch" if busy else "")

    def log(self, text):
        self.log_box.configure(state="normal")
        self.log_box.insert("end", text + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def state(self):
        values = {k: var.get() for k, var in self.vars.items()}
        values["note"] = self.note.get("1.0", "end").strip()
        return {"samples": self.samples, "options": values}

    def load_state(self, state):
        self.samples = [dict(s) for s in state.get("samples", [])]
        options = {**self.defaults["options"], **state.get("options", {})}
        for k, value in options.items():
            if k in self.vars:
                self.vars[k].set(value)
        self.note.configure(state="normal")
        self.note.delete("1.0", "end")
        self.note.insert("1.0", options.get("note", ""))
        self.sync_note()
        self.refresh()


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Spectra Playground")
        self.geometry("1320x820")
        self.minsize(1100, 650)
        self.project = None
        self.tabs = ttk.Notebook(self)
        self.tabs.pack(fill="both", expand=True)
        self.panels = {"ftir": Panel(self.tabs, plot_ftir, "ftir"),
                       "xrd": Panel(self.tabs, plot_xrd, "xrd")}
        self.tabs.add(self.panels["ftir"], text="  FTIR  ")
        self.tabs.add(self.panels["xrd"], text="  XRD  ")

        menu = tk.Menu(self)
        file_menu = tk.Menu(menu, tearoff=False)
        file_menu.add_command(label="New project", command=self.new)
        file_menu.add_command(label="Open project…", command=self.open, accelerator="Ctrl+O")
        file_menu.add_command(label="Save project", command=self.save, accelerator="Ctrl+S")
        file_menu.add_command(label="Save project as…", command=lambda: self.save(True))
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.destroy)
        menu.add_cascade(label="File", menu=file_menu)
        self.config(menu=menu)
        self.bind("<Control-o>", lambda _: self.open())
        self.bind("<Control-s>", lambda _: self.save())

    def new(self):
        if messagebox.askyesno("New project", "Clear all samples and options?", parent=self):
            for panel in self.panels.values():
                panel.load_state(panel.defaults)
            self.project = None
            self.title("Spectra Playground")

    def open(self):
        path = filedialog.askopenfilename(parent=self, initialdir=str(HERE),
                                          filetypes=[("Spectra Playground project", "*.json")])
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            for state in data.values():
                for s in state.get("samples", []):
                    s["file"] = str((Path(path).parent / s["file"]).resolve())
            for kind, panel in self.panels.items():
                panel.load_state(data.get(kind, {}))
        except (OSError, ValueError) as err:
            messagebox.showerror("Open project", str(err), parent=self)
            return
        self.project = path
        self.title(f"Spectra Playground — {Path(path).name}")

    def save(self, ask=False):
        path = self.project
        if ask or not path:
            path = filedialog.asksaveasfilename(parent=self, initialdir=str(HERE),
                                                defaultextension=".json",
                                                filetypes=[("Spectra Playground project", "*.json")])
            if not path:
                return
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({k: p.state() for k, p in self.panels.items()}, fh, indent=2,
                      ensure_ascii=False)
        self.project = path
        self.title(f"Spectra Playground — {Path(path).name}")


if __name__ == "__main__":
    if sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
    App().mainloop()

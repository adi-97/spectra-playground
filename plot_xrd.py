from pathlib import Path

import numpy as np

from plotting import plot_single, plot_stacked, style
from utilities import (CU_KA1, crop, d_spacing, peak_spec, pick_peaks, prepare_samples,
                       read_data, wrap_note, write_table)

NAME = "XRD"
FILETYPES = [("XRD data", "*.uxd *.xy *.csv *.txt *.dat *.asc"), ("All files", "*.*")]
AXIS = {"xlabel": "2θ (°)", "invert": False, "pad": 0.02,
        "single_size": (10, 5.5), "single_lw": 1.0, "stack_lw": 1.2}
SNAP_SG = 15
REFINE_PTS = 3
DEFAULTS = {
    "xmin": None, "xmax": None, "all_peaks": "", "prominence": 0.04, "snap_window": 0.3,
    "make_single": True, "make_comparison": True, "normalize": True,
    "title": "", "note": None, "comparison_name": "XRD_comparison", "size": None,
    "formats": "png,pdf,svg,tiff", "dpi": 600, "outdir": "figures/xrd", "wavelength": CU_KA1,
}


def label_fmt(wl):
    return lambda px, _: f"{px:.2f}\n{d_spacing(px, wl):.3f}"


def build_note(samples, normalize):
    wls = {round(s["_wl"], 5) for s in samples}
    if len(wls) == 1:
        wl = wls.pop()
        lines = [f"λ = {wl:.4f} Å" + (" (Cu Kα1)." if abs(wl - CU_KA1) < 1e-3 else ".")]
    else:
        lines = ["λ per sample: " + ", ".join(f"{s['label']} {s['_wl']:.4f} Å" for s in samples)
                 + "."]
    steps = {round(s["_step"], 4) for s in samples if not s["_normalized"]}
    if len(steps) == 1:
        lines[0] += f" 2θ step {steps.pop():g}°."
    lines.append("Raw intensities: no background subtraction or smoothing.")
    lines += [s["note"] for s in samples if s.get("note")]
    lines.append("Labels: 2θ (°) / d-spacing (Å), d = λ / (2 sin θ).")
    lines.append("Traces scaled to their tallest labelled reflection and offset vertically."
                 if normalize else "Absolute counts, offset vertically.")
    return wrap_note(lines)


def run(samples, options, log=print):
    o = {**DEFAULTS, **{k: v for k, v in options.items() if v is not None or k == "note"}}
    outdir, fmt, dpi = Path(o["outdir"]), o["formats"], o["dpi"]
    xmin, xmax = o["xmin"], o["xmax"]
    style()
    samples = prepare_samples(samples, log)

    traces, rows, result = [], [], {"singles": [], "comparison": None, "table": None}
    for s in samples:
        s["_normalized"] = bool(s.get("column"))
        x, y, meta = read_data(s, log)
        s["_wl"] = s.get("wavelength") or meta.get("wavelength") or o["wavelength"]
        s["_step"] = float(np.median(np.diff(x)))
        x, y = crop(x, y, xmin, xmax)
        if len(x) < 5:
            log(f"{s['label']}: no data in the x range, skipped")
            continue
        unit = "normalized" if s["_normalized"] else "counts"
        peaks = pick_peaks(x, y, peak_spec(s, o["all_peaks"]), o["snap_window"], o["prominence"],
                           SNAP_SG, REFINE_PTS)
        rows += [(s["label"], s["path"].name, f"{px:.3f}", f"{d_spacing(px, s['_wl']):.4f}",
                  f"{py:.4g}", unit) for px, py in peaks]
        log(f"{s['label']}: {len(x)} pts, 2θ {', '.join(f'{p:.2f}' for p, _ in peaks) or '-'}")
        if o["make_single"]:
            xlim = (xmin if xmin is not None else np.floor(x.min()),
                    xmax if xmax is not None else np.ceil(x.max()))
            out = plot_single(x, y, peaks, axis=AXIS, xlim=xlim, title=s["label"],
                              color=s["color"], ylabel=f"Intensity ({unit})",
                              label_fmt=label_fmt(s["_wl"]), stem=outdir / f"XRD_{s['out']}",
                              fmt=fmt, dpi=dpi)
            result["singles"].append(out)
            log(f"  -> {out.name}")
        if not o["normalize"] and s["_normalized"]:
            log("  normalized data, left out of the absolute-count comparison")
            continue
        traces.append({"sample": s, "x": x, "y": y, "peaks": peaks, "fmt": label_fmt(s["_wl"])})

    if o["make_comparison"] and len(traces) >= 2:
        xlim = (xmin if xmin is not None else np.floor(min(t["x"].min() for t in traces)),
                xmax if xmax is not None else np.ceil(max(t["x"].max() for t in traces)))
        note = o["note"]
        if note is None:
            note = build_note([t["sample"] for t in traces], o["normalize"])
        out = plot_stacked(traces, axis=AXIS, xlim=xlim, ylabel="Intensity (a.u.)", note=note,
                           title=o["title"], normalize=o["normalize"], size=o["size"],
                           stem=outdir / o["comparison_name"], fmt=fmt, dpi=dpi)
        result["comparison"] = out
        log(f"Comparison -> {out.name}")
    elif o["make_comparison"]:
        log("Comparison needs at least two patterns; skipped")

    if rows:
        result["table"] = write_table(
            outdir / "xrd_peaks.csv",
            ["sample", "file", "two_theta_deg", "d_spacing_A", "intensity", "intensity_unit"],
            rows, log)
    return result

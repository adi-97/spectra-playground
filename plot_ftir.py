from pathlib import Path

import matplotlib.pyplot as plt

from plotting import finish_axes, plot_single, plot_stacked, save_fig, style
from utilities import (OKABE_ITO, correct_baseline, crop, peak_spec, pick_peaks,
                       prepare_samples, read_data, sci, to_absorbance, wrap_note, write_table)

NAME = "FTIR"
FILETYPES = [("FTIR data", "*.jws *.txt *.csv *.dat *.xy *.asc *.prn"), ("All files", "*.*")]
AXIS = {"xlabel": "Wavenumber (cm$^{-1}$)", "invert": True, "pad": 0.0,
        "single_size": (8, 5), "single_lw": 1.6, "stack_lw": 2.0}
DEFAULTS = {
    "xmin": None, "xmax": None, "all_peaks": "", "prominence": 0.04, "snap_window": 12,
    "make_single": True, "make_comparison": True, "normalize": True,
    "title": "", "note": None, "comparison_name": "FTIR_comparison", "size": None,
    "formats": "png,pdf,svg,tiff", "dpi": 600, "outdir": "figures/ftir",
}


def label_fmt(px, val):
    return f"{px:.0f}\n{val:.3f}"


def build_note(samples, normalize):
    lines = []
    kinds = {s["_kind"] for s in samples}
    if "transmittance" in kinds:
        lines.append("Absorbance A = −log$_{10}$(T/100).")
    elif "transmittance-fraction" in kinds:
        lines.append("Absorbance A = −log$_{10}$(T).")
    corrected = [s for s in samples if s.get("baseline")]
    for s in corrected:
        text = f"{s['label']}: rubber-band (convex-hull) baseline correction on absorbance"
        if s.get("smooth"):
            band, flat = s["smooth"]
            text += (f", region-adaptive Whittaker smoothing (λ = {sci(band)} in band regions, "
                     f"{sci(flat)} in band-free regions)")
        lines.append(text + ".")
    if corrected and len(corrected) < len(samples):
        lines.append("Other spectra as measured.")
    lines += [s["note"] for s in samples if s.get("note")]
    lines.append("Labels: wavenumber (cm$^{-1}$) / absorbance at band maximum.")
    lines.append("Traces scaled to their tallest labelled band and offset vertically."
                 if normalize else "Absolute absorbance, offset vertically.")
    return wrap_note(lines)


def plot_baseline(sample, x, a_raw, base, a_corr, xlim, stem, fmt, dpi):
    fig, (top, bottom) = plt.subplots(2, 1, figsize=(8, 7), sharex=True)
    top.plot(x, a_raw, color="0.5", lw=1, label="Raw")
    top.plot(x, base, color=OKABE_ITO["vermillion"], lw=1.4, label="Rubber-band baseline")
    top.legend(frameon=False)
    top.set_ylabel("Absorbance (a.u.)", fontsize=13)
    top.set_title(f"{sample['label']}: baseline correction", fontsize=14, fontweight="bold")
    bottom.plot(x, a_corr, color=sample["color"], lw=1.4, label="Baseline corrected")
    bottom.axhline(0, color="0.6", lw=0.8, ls="--")
    bottom.legend(frameon=False)
    finish_axes(bottom, xlim, AXIS, "Absorbance (a.u.)")
    top.tick_params(direction="out", width=1.2, labelsize=11)
    fig.tight_layout()
    out = save_fig(fig, stem, fmt, dpi)
    plt.close(fig)
    return out


def run(samples, options, log=print):
    o = {**DEFAULTS, **{k: v for k, v in options.items() if v is not None or k == "note"}}
    outdir, fmt, dpi = Path(o["outdir"]), o["formats"], o["dpi"]
    xmin, xmax = o["xmin"], o["xmax"]
    style()
    samples = prepare_samples(samples, log)

    traces, rows, result = [], [], {"singles": [], "comparison": None, "table": None}
    for s in samples:
        x, y, _ = read_data(s, log)
        a, s["_kind"] = to_absorbance(y, s.get("y"))
        x, a = crop(x, a, xmin, xmax)
        if len(x) < 5:
            log(f"{s['label']}: no data in the x range, skipped")
            continue
        xlim = (xmin if xmin is not None else x.min(), xmax if xmax is not None else x.max())
        if s.get("baseline"):
            a_raw = a
            a, baseline = correct_baseline(x, a_raw, s.get("smooth"))
            if o["make_single"]:
                out = plot_baseline(s, x, a_raw, baseline, a, xlim,
                                    outdir / f"{s['out']}_baseline", fmt, dpi)
                log(f"  baseline -> {out.name}")

        peaks = pick_peaks(x, a, peak_spec(s, o["all_peaks"]), o["snap_window"], o["prominence"])
        traces.append({"sample": s, "x": x, "y": a, "peaks": peaks, "fmt": label_fmt})
        rows += [(s["label"], s["path"].name, "yes" if s.get("baseline") else "no",
                  f"{px:.0f}", f"{py:.4f}") for px, py in sorted(peaks, key=lambda p: -p[0])]
        log(f"{s['label']}: {len(x)} pts, peaks {', '.join(f'{p:.0f}' for p, _ in peaks) or '-'}")
        if o["make_single"]:
            title = s["label"] + (" (baseline corrected)" if s.get("baseline") else "")
            out = plot_single(x, a, peaks, axis=AXIS, xlim=xlim, title=title, color=s["color"],
                              ylabel="Absorbance (a.u.)", label_fmt=label_fmt,
                              stem=outdir / s["out"], fmt=fmt, dpi=dpi)
            result["singles"].append(out)
            log(f"  -> {out.name}")

    if o["make_comparison"] and len(traces) >= 2:
        xlim = (xmin if xmin is not None else min(t["x"].min() for t in traces),
                xmax if xmax is not None else max(t["x"].max() for t in traces))
        note = o["note"]
        if note is None:
            note = build_note([t["sample"] for t in traces], o["normalize"])
        out = plot_stacked(traces, axis=AXIS, xlim=xlim, ylabel="Absorbance (a.u.)", note=note,
                           title=o["title"], normalize=o["normalize"], size=o["size"],
                           stem=outdir / o["comparison_name"], fmt=fmt, dpi=dpi)
        result["comparison"] = out
        log(f"Comparison -> {out.name}")
    elif o["make_comparison"]:
        log("Comparison needs at least two spectra; skipped")

    if traces:
        result["table"] = write_table(
            outdir / "peak_absorbance.csv",
            ["sample", "file", "baseline_corrected", "wavenumber_cm-1", "absorbance"], rows, log)
    return result

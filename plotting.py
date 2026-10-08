import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.transforms import offset_copy  # noqa: E402

PEAK_FONT = 8
NAME_FONT = 13
NOTE_FONT = 9
ARROW_PT = 14
LABEL_H = 2 * PEAK_FONT + 3
STEP_PT = LABEL_H
LEVELS = 3
LABEL_DEPTH_PT = ARROW_PT + (LEVELS - 1) * STEP_PT + LABEL_H + 3
LABEL_HALF_W = (5 * 0.62 * PEAK_FONT + 3) / 2


def style():
    plt.rcParams.update({
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "svg.fonttype": "none",
        "lines.solid_capstyle": "round",
        "lines.solid_joinstyle": "round",
        "font.family": "serif",
        "font.serif": ["Times New Roman", "Times", "DejaVu Serif"],
        "font.weight": "bold",
        "axes.labelweight": "bold",
        "axes.linewidth": 1.2,
        "mathtext.default": "regular",
    })


def shifted(ax, dy_pt, dx_pt=0.0):
    return offset_copy(ax.transData, fig=ax.figure, x=dx_pt, y=dy_pt, units="points")


def overlaps(a, b):
    return a[0] < b[1] and b[0] < a[1] and a[2] < b[3] and b[2] < a[3]


def axes_height_pt(ax):
    return ax.get_position().height * ax.figure.get_figheight() * 72


def segment_hits(seg, box):
    x0, y0, x1, y1 = seg
    for t in np.linspace(0.08, 1, 14):
        x, y = x0 + t * (x1 - x0), y0 + t * (y1 - y0)
        if box[0] < x < box[1] and box[2] < y < box[3]:
            return True
    return False


def annotate_peaks(ax, peaks, values=None, fmt=lambda px, val: f"{px:.0f}\n{val:.3f}"):
    if values is None:
        values = [py for _, py in peaks]
    to_pt = 72 / ax.figure.dpi
    half_w = LABEL_HALF_W
    candidates = [(level, side * 1.15 * half_w)
                  for level in range(LEVELS) for side in (0, 1, -1, 2, -2)]
    labels, arrows = [], []
    order = sorted(zip(peaks, values), key=lambda p: -p[0][1])
    pending = {round(px, 6): ax.transData.transform((px, py))[0] * to_pt
               for (px, py), _ in order}
    for (px, py), val in order:
        pending.pop(round(px, 6), None)
        dx, dy = ax.transData.transform((px, py)) * to_pt
        best = None
        for level, sx in candidates:
            depth = ARROW_PT + level * STEP_PT
            label = (dx + sx - half_w, dx + sx + half_w, dy + depth, dy + depth + LABEL_H)
            arrow = (dx, dy, dx + sx, dy + depth)
            hits = sum(overlaps(label, b) for b in labels) \
                + sum(segment_hits(s, label) for s in arrows) \
                + sum(segment_hits(arrow, b) for b in labels) \
                + 0.5 * sum(sx != 0 and label[0] < ox < label[1] for ox in pending.values())
            if best is None or hits < best[0]:
                best = (hits, depth, sx, label, arrow)
            if hits == 0:
                break
        _, depth, sx, label, arrow = best
        labels.append(label)
        arrows.append(arrow)
        ax.annotate(
            "", xy=(px, py), xycoords=shifted(ax, 2),
            xytext=(px, py), textcoords=shifted(ax, depth, sx),
            arrowprops=dict(arrowstyle="-|>", color="black", lw=0.8,
                            mutation_scale=7, shrinkA=0, shrinkB=0),
        )
        ax.text(px, py, fmt(px, val), transform=shifted(ax, depth + 1, sx),
                ha="center", va="bottom", fontsize=PEAK_FONT, fontweight="bold",
                linespacing=1.0)


def finish_axes(ax, xlim, axis, ylabel):
    lo, hi = xlim
    hi += axis.get("pad", 0) * (hi - lo)
    ax.set_xlim((hi, lo) if axis.get("invert") else (lo, hi))
    ax.set_xlabel(axis["xlabel"], fontsize=13)
    ax.set_ylabel(ylabel, fontsize=13)
    ax.tick_params(direction="out", width=1.2, labelsize=11)


def save_fig(fig, stem, fmt, dpi):
    stem.parent.mkdir(parents=True, exist_ok=True)
    paths = []
    for ext in fmt.split(","):
        ext = ext.strip().lower().lstrip(".")
        path = stem.with_name(f"{stem.name}.{ext}")
        kwargs = {"dpi": dpi, "facecolor": "white"}
        if ext in ("tif", "tiff"):
            kwargs["pil_kwargs"] = {"compression": "tiff_lzw"}
        try:
            fig.savefig(path, **kwargs)
        except OSError as err:
            raise ValueError(f"Could not write {path} ({err}). "
                             "If it is open in a viewer, close it and try again.")
        paths.append(path)
    return paths[0]


def plot_single(x, y, peaks, *, axis, xlim, title, color, ylabel, label_fmt, stem, fmt, dpi):
    fig, ax = plt.subplots(figsize=axis["single_size"])
    ax.plot(x, y, color=color, lw=axis["single_lw"])
    ax.set_title(title, fontsize=14, fontweight="bold")
    finish_axes(ax, xlim, axis, ylabel)
    fig.tight_layout()

    h = axes_height_pt(ax)
    pad_pt = 6
    depth = LABEL_DEPTH_PT if peaks else 2 * pad_pt
    span = (y.max() - y.min()) or 1.0
    total = span / (1 - (depth + pad_pt) / h)
    ax.set_ylim(y.min() - pad_pt / h * total, y.max() + depth / h * total)
    annotate_peaks(ax, peaks, fmt=label_fmt)
    out = save_fig(fig, stem, fmt, dpi)
    plt.close(fig)
    return out


# Without name_x, use the lowest stretch of the trace that is clear of peak labels.
def place_name(ax, x, y, off, label, peaks, name_x=None):
    fig = ax.figure
    renderer = fig.canvas.get_renderer()
    text = ax.text(x[0], y[0] + off, label, transform=shifted(ax, 6), ha="left",
                   va="bottom", fontsize=NAME_FONT, fontweight="bold")
    width = text.get_window_extent(renderer).width
    xp = ax.transData.transform(np.column_stack([x, np.zeros_like(x)]))[:, 0]
    if name_x is not None:
        lefts = [ax.transData.transform((name_x, 0))[0] - width / 2]
    else:
        box = ax.get_window_extent(renderer)
        margin = 4 * fig.dpi / 72
        lo = max(box.x0, xp.min()) + margin
        hi = min(box.x1, xp.max()) - width - margin
        lefts = np.linspace(lo, max(hi, lo), 120)
    peak_px = [ax.transData.transform((px, 0))[0] for px, _ in peaks]
    clear = (LABEL_HALF_W * 3.3 + 2) * fig.dpi / 72
    best = None
    for left in lefts:
        inside = (xp >= left) & (xp <= left + width)
        if not inside.any():
            continue
        hits = sum(left - clear < p < left + width + clear for p in peak_px)
        key = (hits, y[inside].max())
        if best is None or key < best[0]:
            best = (key, left)
    if best is None:
        left, top = lefts[0], y.max()
    else:
        (_, top), left = best
    text.set_x(ax.transData.inverted().transform((left, 0))[0])
    text.set_y(top + off)


def plot_stacked(traces, *, axis, xlim, ylabel, note, title, normalize, size, stem, fmt, dpi):
    n = len(traces)
    ncol = 2 if n > 3 else 1
    note_lines = note.count("\n") + 1 if note else 0
    footer_pt = max(note_lines * NOTE_FONT * 1.3, -(-n // ncol) * NOTE_FONT * 1.5 + 8) + 10
    width, height = size or (11, max(6.0, 1.9 * n + 1.8) + footer_pt / 72)
    fig, ax = plt.subplots(figsize=(width, height))

    prepared = []
    for t in traces:
        y, peaks = t["y"], t["peaks"]
        values = [py for _, py in peaks]
        if normalize:
            lo = y.min()
            hi = max(values) if peaks else y.max()
            scale = 1.0 / ((hi - lo) or 1.0)
            y = (y - lo) * scale
            peaks = [(px, (py - lo) * scale) for px, py in peaks]
        prepared.append(dict(t, y=y, peaks=peaks, values=values))

    ax.set_yticks([])
    finish_axes(ax, xlim, axis, ylabel)
    if title:
        ax.set_title(title, fontsize=15, fontweight="bold")
    if note:
        fig.text(0.01, 0.006, note, ha="left", va="bottom", fontsize=NOTE_FONT,
                 fontweight="normal", style="italic", linespacing=1.3)
    handles = [Line2D([], [], color=t["sample"]["color"], lw=2.5, label=t["sample"]["label"])
               for t in prepared]
    fig.legend(handles=handles, loc="lower right", bbox_to_anchor=(0.995, 0.004),
               ncol=ncol, fontsize=NOTE_FONT, frameon=True, edgecolor="0.6", fancybox=False,
               handlelength=1.8, columnspacing=1.2, borderpad=0.5)
    fig.tight_layout(rect=(0, footer_pt / 72 / height, 1, 1))

    h = axes_height_pt(ax)
    gap_pt = LABEL_DEPTH_PT if any(t["peaks"] for t in prepared) else NAME_FONT * 1.4 + 10
    bottom_pt = 8
    spans = sum((t["y"].max() - t["y"].min()) or 1.0 for t in prepared)
    room = 1 - (n * gap_pt + bottom_pt) / h
    if room <= 0.05:
        raise ValueError(f"{n} traces don't fit; make the comparison figure taller")
    total = spans / room
    gap = gap_pt / h * total

    offsets = [0.0] * n
    top = None
    for i in range(n - 1, -1, -1):
        y = prepared[i]["y"]
        offsets[i] = 0.0 if top is None else top + gap - y.min()
        top = y.max() + offsets[i]
    ax.set_ylim(prepared[-1]["y"].min() - bottom_pt / h * total, top + gap)

    for t, off in zip(prepared, offsets):
        ax.plot(t["x"], t["y"] + off, color=t["sample"]["color"], lw=axis["stack_lw"])
        annotate_peaks(ax, [(px, py + off) for px, py in t["peaks"]], t["values"], t["fmt"])
        place_name(ax, t["x"], t["y"], off, t["sample"]["label"], t["peaks"],
                   t["sample"].get("name_x"))

    out = save_fig(fig, stem, fmt, dpi)
    plt.close(fig)
    return out

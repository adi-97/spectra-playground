import csv
import hashlib
import struct
import textwrap
from pathlib import Path

import numpy as np
from scipy import sparse
from scipy.ndimage import gaussian_filter1d
from scipy.signal import find_peaks, savgol_filter
from scipy.sparse.linalg import spsolve

OKABE_ITO = {
    "black": "#000000", "orange": "#E69F00", "sky_blue": "#56B4E9",
    "bluish_green": "#009E73", "yellow": "#F0E442", "blue": "#0072B2",
    "vermillion": "#D55E00", "reddish_purple": "#CC79A7",
}
# Yellow is left out: too faint on white.
PALETTE = ["black", "vermillion", "blue", "bluish_green", "reddish_purple", "orange", "sky_blue"]

NOTE_WIDTH = 95
BASELINE_SG = 21
BAND_THRESHOLD = 0.12
CU_KA1 = 1.5406


def _clean(x, y):
    x, y = np.asarray(x, float), np.asarray(y, float)
    ok = np.isfinite(x) & np.isfinite(y)
    order = np.argsort(x[ok])
    return x[ok][order], y[ok][order]


def read_jws(path):
    import olefile

    with olefile.OleFileIO(str(path)) as ole:
        info = ole.openstream("DataInfo").read()
        y = np.frombuffer(ole.openstream("Y-Data").read(), dtype="<f4").astype(float)
    npoints = struct.unpack_from("<I", info, 20)[0]
    x_first, x_last = struct.unpack_from("<2d", info, 24)
    return _clean(np.linspace(x_first, x_last, npoints), y[:npoints])


def read_xy(path):
    xs, ys = [], []
    with open(path, encoding="latin-1") as fh:
        for line in fh:
            parts = line.replace(",", " ").replace(";", " ").split()
            if len(parts) < 2:
                continue
            try:
                x, y = float(parts[0]), float(parts[1])
            except ValueError:
                continue
            xs.append(x)
            ys.append(y)
    return _clean(xs, ys)


def csv_columns(path):
    with open(path, encoding="utf-8-sig", errors="replace") as fh:
        first = fh.readline()
    names = [n.strip() for n in first.split(",")]
    try:
        [float(n) for n in names]
        return []
    except ValueError:
        return names if len(names) > 1 else []


def read_columns(path, column, x_column=None):
    d = np.genfromtxt(path, delimiter=",", names=True, encoding="utf-8-sig")
    names = d.dtype.names
    for name in (column, x_column):
        if name and name not in names:
            raise ValueError(f"{Path(path).name}: no column '{name}'. Columns: {', '.join(names)}")
    return _clean(d[x_column or names[0]], d[column])


def read_uxd(path):
    xs, ys, wl = [], [], None
    with open(path, encoding="latin-1") as fh:
        for line in fh:
            if line.startswith("_WL1"):
                wl = float(line.split("=")[1])
            if line[:1] in ("_", ";"):
                continue
            parts = line.split()
            if len(parts) != 2:
                continue
            try:
                xs.append(float(parts[0]))
                ys.append(float(parts[1]))
            except ValueError:
                continue
    return (*_clean(xs, ys), wl)


def read_data(sample, log=print):
    path = sample["path"]
    ext = path.suffix.lower()
    meta = {}
    if sample.get("column"):
        x, y = read_columns(path, sample["column"], sample.get("x_column"))
    elif ext == ".jws":
        try:
            x, y = read_jws(path)
        except ImportError:
            txt = path.with_suffix(".txt")
            if not txt.is_file():
                raise ValueError(f"{path.name}: reading .jws needs olefile (pip install olefile)")
            log(f"olefile not installed; reading {txt.name} instead")
            x, y = read_xy(txt)
    elif ext == ".uxd":
        x, y, wl = read_uxd(path)
        if wl:
            meta["wavelength"] = wl
    else:
        x, y = read_xy(path)
    if len(x) < 2:
        raise ValueError(f"{path.name}: no numeric x/y data found")
    return x, y, meta


def resolve_color(color, index=0):
    if not color or color == "auto":
        color = PALETTE[index % len(PALETTE)]
    return OKABE_ITO.get(color, color)


def slug(text):
    return "".join(c if c.isalnum() or c in "-._" else "_" for c in str(text)).strip("_")


def prepare_samples(entries, log=print):
    samples = [dict(s) for s in entries]
    if not samples:
        raise ValueError("No samples to plot.")
    used = set()
    for i, s in enumerate(samples):
        s["path"] = Path(s["file"])
        if not s["path"].is_file():
            raise ValueError(f"File not found: {s['path']}")
        stem = s["path"].stem
        s["label"] = s.get("label") or stem
        s["color"] = resolve_color(s.get("color"), i)
        out = first = slug(stem + (f"_{s['column']}" if s.get("column") else ""))
        n = 2
        while out in used:
            out, n = f"{first}_{n}", n + 1
        used.add(out)
        s["out"] = out
    warn_duplicates(samples, log)
    return samples


def warn_duplicates(samples, log=print):
    seen = {}
    for s in samples:
        p = s["path"].resolve()
        prev = seen.setdefault(hashlib.sha1(p.read_bytes()).hexdigest(), p)
        if prev != p:
            log(f"WARNING: {p.name} is byte-identical to {prev.name}")


# "auto" -> "auto", "none" -> [], "3300, 1650" -> [3300.0, 1650.0]
def parse_peaks(value, blank="auto"):
    if value is None:
        return blank
    if isinstance(value, (list, tuple)):
        return [float(v) for v in value]
    text = str(value).strip().lower()
    if not text:
        return blank
    if text == "auto":
        return "auto"
    if text == "none":
        return []
    try:
        return [float(v) for v in text.replace(";", ",").split(",") if v.strip()]
    except ValueError:
        raise ValueError(f"Peaks must be 'auto', 'none' or numbers separated by commas, not '{value}'")


def peak_spec(sample, all_peaks=None):
    override = parse_peaks(all_peaks, blank=None)
    return override if override is not None else parse_peaks(sample.get("peaks"))


def crop(x, y, lo, hi):
    keep = np.ones_like(x, dtype=bool)
    if lo is not None:
        keep &= x >= lo
    if hi is not None:
        keep &= x <= hi
    return x[keep], y[keep]


def write_table(path, header, rows, log=print):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)
    log(f"Peak table -> {path.name}")
    return path


def wrap_note(lines):
    return "\n".join(textwrap.fill(line, NOTE_WIDTH, break_on_hyphens=False)
                     for line in lines if line)


def sci(v):
    e = int(np.floor(np.log10(v)))
    m = v / 10 ** e
    return f"10$^{{{e}}}$" if abs(m - 1) < 1e-9 else f"{m:g}×10$^{{{e}}}$"


# Listed positions snap to the nearest maximum within `window`; shoulders stay put.
def pick_peaks(x, y, spec, window, prominence=0.04, smooth_pts=0, refine_pts=0):
    if isinstance(spec, list) and not spec:
        return []
    ys = y
    if smooth_pts and len(y) > smooth_pts:
        ys = savgol_filter(y, smooth_pts, 2)
    if spec == "auto":
        idx, _ = find_peaks(ys, prominence=prominence * (ys.max() - ys.min()), distance=8)
        idx = list(idx)
    else:
        maxima, _ = find_peaks(ys)
        idx = []
        for t in spec:
            if t < x.min() or t > x.max():
                continue
            near = maxima[np.abs(x[maxima] - t) <= window]
            if near.size:
                idx.append(near[np.argmin(np.abs(x[near] - t))])
            else:
                idx.append(np.argmin(np.abs(x - t)))
    if refine_pts:
        refined = []
        for i in idx:
            lo, hi = max(i - refine_pts, 0), min(i + refine_pts + 1, len(x))
            refined.append(lo + np.argmax(y[lo:hi]))
        idx = refined
    return [(x[i], y[i]) for i in sorted({int(i) for i in idx})]


def to_absorbance(y, kind="auto"):
    if kind in (None, "", "auto"):
        kind = "transmittance" if np.nanmax(y) > 3 else "absorbance"
    if kind == "transmittance":
        return -np.log10(np.clip(y, 1e-3, None) / 100), kind
    if kind == "transmittance-fraction":
        return -np.log10(np.clip(y, 1e-5, None)), kind
    if kind == "absorbance":
        return y.copy(), kind
    raise ValueError(f"unknown data type '{kind}'")


def rubberband(x, a):
    hull = []
    for i in range(len(x)):
        while len(hull) >= 2:
            i0, i1 = hull[-2], hull[-1]
            if (a[i1] - a[i0]) * (x[i] - x[i0]) >= (a[i] - a[i0]) * (x[i1] - x[i0]):
                hull.pop()
            else:
                break
        hull.append(i)
    return np.interp(x, x[hull], a[hull])


def whittaker(y, lam):
    n = len(y)
    d = sparse.diags([1, -2, 1], [0, -1, -2], shape=(n, n - 2))
    return spsolve((sparse.eye(n) + lam * d.dot(d.T)).tocsc(), y)


def adaptive_smooth(y, band_lam, flat_lam, threshold=BAND_THRESHOLD):
    flat = whittaker(y, flat_lam)
    band = whittaker(y, band_lam)
    mask = gaussian_filter1d((flat > threshold * flat.max()).astype(float), 15)
    return mask * band + (1 - mask) * flat


def correct_baseline(x, a, smooth=None):
    base = rubberband(x, savgol_filter(a, min(BASELINE_SG, len(a) // 2 * 2 - 1), 2))
    a = a - base
    if smooth:
        a = adaptive_smooth(a, *smooth)
    return a, base


def d_spacing(two_theta, wl):
    return wl / (2 * np.sin(np.radians(two_theta) / 2))

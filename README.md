# Spectra Playground

Desktop app for publication-style FTIR and XRD figures. It makes a figure for each sample, a stacked comparison and a CSV of the labelled peaks.

## Start

```
pip install -r requirements.txt
python app.py
```

## Use

1. Choose the **FTIR** or **XRD** tab and click **Add files…**. For each file, enter its label, colour and peaks (`auto`, `none`, or positions such as `3300, 1650`).
2. Double-click a row to edit it. **Move up/down** sets the stack order, and the **Plot** tick column includes or leaves out a sample.
3. Set the options: x range, peaks for all samples, figures to make, title, formats, DPI and output folder.
4. Click **Preview** for a quick look, or **Generate figures** to save the files.

**File → Save / Open project** stores the samples and options as `.json`.

## Input files

`.jws` (JASCO), `.uxd` (Bruker), and any text, CSV or `.xy` file with x,y columns.

## Files

| File | Purpose |
|---|---|
| `app.py` | Front end |
| `plot_ftir.py`, `plot_xrd.py` | Make the figures and peak table |
| `plotting.py` | Layout and peak labels |
| `utilities.py` | Readers, peak picking, baseline correction |

If saving fails with *Invalid argument*, the figure is open in a viewer. Close it and try again.

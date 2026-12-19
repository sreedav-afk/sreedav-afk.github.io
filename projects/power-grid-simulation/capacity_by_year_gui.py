#!/usr/bin/env python3
"""
eia860_capacity_by_year_gui.py

Tkinter GUI version of the EIA-860 "U.S. utility-scale electric generating
capacity by initial operating year" chart builder.

Same data pipeline and filtering logic as the CLI version
(eia860_capacity_by_year.py) -- this file just wraps it in a simple desktop
GUI so the input file, sheet, and output path can be picked interactively
instead of via command-line arguments. The input file path is never
hard-coded; it's chosen at runtime through the "Browse..." button.

USAGE
-----
    python eia860_capacity_by_year_gui.py

Then in the window:
    1. Click "Browse..." next to "Input file" and select the 2025 EIA-860
       generator-level file (.xlsx, .xls, or .csv).
    2. (Optional) Type an Excel sheet name if you want to force a specific
       tab; leave blank to auto-detect the "Operable" sheet.
    3. Click "Browse..." next to "Output PNG" to choose where to save the
       chart (or accept the default).
    4. Click "Run".
    5. The validation summary prints in the log box, and the chart appears
       embedded in the window once done. The PNG is also saved to disk.
"""

import os
import sys
import threading
import traceback

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("TkAgg")
import matplotlib.ticker as mticker
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

import tkinter as tk
from tkinter import ttk, filedialog, scrolledtext, messagebox


# ===========================================================================
# CORE DATA PIPELINE
# (identical logic to the CLI script -- filtering rules, category mapping,
# aggregation, and plotting are unchanged; only the interface around them
# is new)
# ===========================================================================

CATEGORY_COLORS = {
    "Solar": "#FFD400",             # yellow
    "Wind": "#1B5E20",              # dark green
    "Natural Gas": "#C9A063",       # light brown
    "Gas": "#5C3A21",               # dark brown (other/manufactured gases)
    "Hydroelectric": "#027ACF",     # blue
    "Nuclear": "#D62728",           # red
    "Coal": "#000000",              # black
    "Petroleum": "#7B2D8E",         # purple
    "Geothermal": "#E67E22",        # orange
    "Biomass": "#8FCB6B",           # light green
    "Battery Storage": "#1100FF",   # dark green (distinct shade from Wind --
                                     # your list has both as "dark green"; using
                                     # two different dark greens so they're not
                                     # indistinguishable in the legend/stack.
                                     # Swap this to match Wind exactly if you'd
                                     # rather they be identical.)
    "Other": "#808080",             # grey
}

# Stacking order, bottom to top.
STACK_ORDER = ["Coal", "Petroleum", "Gas", "Natural Gas", "Nuclear",
               "Hydroelectric", "Geothermal", "Biomass", "Other",
               "Wind", "Solar", "Battery Storage"]

# ---------------------------------------------------------------------------
# EIA-860 "Energy Source Code" -> generation category.
# Reference: EIA-860 instructions, Schedule 3 energy source code table.
#
# Notes on judgment calls (documented so they're easy to override):
#   - "Natural Gas" (light brown) = NG only.
#   - "Gas" (dark brown) = other/manufactured gaseous fuels that are NOT
#     natural gas: Blast Furnace Gas (BFG), Other Gas (OG), Propane (PG),
#     and coal/petroleum-derived synthesis gases (SGC, SGP). This matches
#     EIA's own "Other Gases" grouping used in its generation-source charts.
#   - "Biomass" (light green) includes solid/liquid/gas biomass fuels and
#     municipal solid waste (AB, BLQ, LFG, MSB, MSN, MSW, OBG, OBL, OBS,
#     SLW, TDF, WDL, WDS). EIA sometimes reports MSW/TDF separately from
#     "pure" biomass; they're folded in here to match your 10-category list.
#   - "Battery Storage" (dark green) = energy-source code MWH (electricity
#     used for storage). Real EIA-860 files usually also flag storage via
#     the Technology field ("Batteries"), so map_energy_category() below
#     ALSO checks the Technology column and overrides to "Battery Storage"
#     if it mentions "batter" -- catching storage units whose Energy
#     Source 1 code doesn't cleanly say MWH.
#   - "Other" = anything left over (hydrogen, purchased steam, waste heat,
#     and any code not recognized at all).
# ---------------------------------------------------------------------------
ENERGY_SOURCE_TO_CATEGORY = {
    # Coal
    "ANT": "Coal", "BIT": "Coal", "LIG": "Coal", "SUB": "Coal",
    "WC": "Coal", "RC": "Coal", "SC": "Coal", "COL": "Coal",
    # Natural Gas (light brown) vs. Gas / other gases (dark brown)
    "NG": "Natural Gas",
    "BFG": "Gas", "OG": "Gas", "PG": "Gas", "SGC": "Gas", "SGP": "Gas",
    # Petroleum
    "DFO": "Petroleum", "JF": "Petroleum", "KER": "Petroleum",
    "PC": "Petroleum", "RFO": "Petroleum", "WO": "Petroleum",
    # Nuclear
    "NUC": "Nuclear",
    # Hydroelectric
    "WAT": "Hydroelectric",
    # Wind
    "WND": "Wind",
    # Solar
    "SUN": "Solar",
    # Geothermal
    "GEO": "Geothermal",
    # Biomass (incl. municipal solid waste / waste-derived fuels)
    "AB": "Biomass", "BLQ": "Biomass", "LFG": "Biomass", "MSW": "Biomass",
    "MSB": "Biomass", "MSN": "Biomass", "OBG": "Biomass", "OBL": "Biomass",
    "OBS": "Biomass", "SLW": "Biomass", "TDF": "Biomass", "WDL": "Biomass",
    "WDS": "Biomass",
    # Battery storage
    "MWH": "Battery Storage",
    # Other
    "H2": "Other", "PUR": "Other", "WH": "Other", "OTH": "Other",
}

OPERATING_STATUS_CODES = {"OP"}
REPORT_YEAR = 2025


def _find_col(df, keywords_any, keywords_all=None, exclude=None):
    exclude = exclude or []
    for c in df.columns:
        cl = str(c).strip().lower()
        if any(ex in cl for ex in exclude):
            continue
        if keywords_all and not all(k in cl for k in keywords_all):
            continue
        if any(k in cl for k in keywords_any):
            return c
    return None


def detect_columns(df):
    """Inspect the actual column names in the supplied file rather than
    assuming fixed EIA-860 header names."""
    cols = {
        "plant": _find_col(df, ["plant code", "plant id"]),
        "generator": _find_col(df, ["generator id"]),
        "status": _find_col(df, ["status"]),
        "op_year": _find_col(df, ["operating year"]),
        "capacity": _find_col(df, ["nameplate capacity"]),
        "energy_source": _find_col(df, ["energy source 1"], keywords_all=["energy source", "1"])
                          or _find_col(df, ["energy source"]),
        "technology": _find_col(df, ["technology"]),
        "retire_year": _find_col(df, ["retirement year"]),
    }
    missing = [k for k in ("plant", "generator", "status", "op_year", "capacity")
               if cols[k] is None]
    if missing:
        raise ValueError(
            f"Could not locate required column(s): {missing}. "
            f"Available columns were: {list(df.columns)}"
        )
    return cols


def _detect_header_row(path, sheet_name, max_scan_rows=8):
    raw = pd.read_excel(path, sheet_name=sheet_name, header=None, nrows=max_scan_rows)
    best_row, best_score = 0, -1
    for i in range(len(raw)):
        row = raw.iloc[i]
        joined = " ".join(str(x) for x in row if pd.notna(x)).lower()
        score = row.notna().sum()
        if any(k in joined for k in ("plant code", "generator id", "nameplate")):
            score += 10
        if score > best_score:
            best_score, best_row = score, i
    return best_row


def load_generator_data(input_path, sheet_name=None):
    """Read the EIA-860 generator-level file. Path is always supplied by
    the caller (via the GUI file picker) -- never hard-coded."""
    ext = os.path.splitext(input_path)[1].lower()

    if ext in (".xlsx", ".xls"):
        xls = pd.ExcelFile(input_path)
        if not sheet_name:
            sheet_name = next(
                (s for s in xls.sheet_names if "operable" in s.lower()),
                xls.sheet_names[0],
            )
        header_row = _detect_header_row(input_path, sheet_name)
        df = pd.read_excel(input_path, sheet_name=sheet_name, header=header_row)
    elif ext == ".csv":
        df = pd.read_csv(input_path, low_memory=False)
    else:
        raise ValueError(f"Unsupported file type '{ext}'. Expected .xlsx, .xls, or .csv")

    df.columns = [str(c).strip().replace("\n", " ") for c in df.columns]
    return df


def filter_operating_generators(df, cols):
    """Filtering logic (documented rules -- mirrors the CLI script):
      (a) Status must be an "operating" code (default: 'OP').
      (b) Operating Year must be present, numeric, and <= 2025.
      (c) Nameplate Capacity must be present, numeric, and non-negative.
      (d) Any Retirement Year <= 2025 (if the column exists) is excluded.
      Then deduplicate on (Plant Code, Generator ID) so each physical
      generator is counted exactly once.
    """
    n_start = len(df)
    exclusions = {}
    work = df.copy()

    status_clean = work[cols["status"]].astype(str).str.strip().str.upper()
    mask_status = status_clean.isin(OPERATING_STATUS_CODES)
    exclusions["non_operating_status"] = int((~mask_status).sum())
    work = work[mask_status]

    op_year_numeric = pd.to_numeric(work[cols["op_year"]], errors="coerce")
    mask_year_missing = op_year_numeric.isna()
    mask_year_future = op_year_numeric > REPORT_YEAR
    exclusions["missing_or_invalid_operating_year"] = int(mask_year_missing.sum())
    exclusions["operating_year_after_report_year"] = int((mask_year_future & ~mask_year_missing).sum())
    work = work[~mask_year_missing & ~mask_year_future]
    op_year_numeric = op_year_numeric[work.index]

    capacity_numeric = pd.to_numeric(work[cols["capacity"]], errors="coerce")
    mask_cap_missing = capacity_numeric.isna() | (capacity_numeric < 0)
    exclusions["missing_or_invalid_capacity"] = int(mask_cap_missing.sum())
    work = work[~mask_cap_missing]

    if cols["retire_year"] is not None:
        retire_year_numeric = pd.to_numeric(work[cols["retire_year"]], errors="coerce")
        mask_retired = retire_year_numeric.notna() & (retire_year_numeric <= REPORT_YEAR)
        exclusions["retirement_year_on_or_before_report_year"] = int(mask_retired.sum())
        work = work[~mask_retired]

    work = work.copy()
    work["_operating_year"] = pd.to_numeric(work[cols["op_year"]], errors="coerce").astype(int)
    work["_capacity_mw"] = pd.to_numeric(work[cols["capacity"]], errors="coerce")

    before_dedup = len(work)
    work = work.drop_duplicates(subset=[cols["plant"], cols["generator"]], keep="first")
    exclusions["duplicate_generator_records_dropped"] = before_dedup - len(work)

    exclusions["total_excluded"] = n_start - len(work)
    return work, exclusions


def map_energy_category(df, cols):
    """Map each generator's energy source code to a generation category.
    Falls back to 'Other' for unrecognized codes (reported to the caller).

    Battery storage is special-cased: in addition to the MWH energy-source
    code, we also check the Technology column for "batter" (matches
    "Batteries", "Battery Storage", etc.), since that's how EIA-860 more
    reliably flags storage units -- some storage generators don't use MWH
    as Energy Source 1.
    """
    df = df.copy()

    if cols["energy_source"] is None:
        df["_category"] = "Other"
        unmapped_codes = set()
    else:
        raw_codes = df[cols["energy_source"]].astype(str).str.strip().str.upper()
        df["_category"] = raw_codes.map(ENERGY_SOURCE_TO_CATEGORY).fillna("Other")
        known_codes = set(ENERGY_SOURCE_TO_CATEGORY.keys())
        unmapped_codes = set(raw_codes.unique()) - known_codes - {"NAN", "NONE", ""}

    if cols.get("technology"):
        tech_clean = df[cols["technology"]].astype(str).str.lower()
        is_storage = tech_clean.str.contains("batter", na=False)
        df.loc[is_storage, "_category"] = "Battery Storage"

    return df, unmapped_codes


def aggregate_capacity(df):
    """Sum nameplate capacity by year x category, convert MW -> GW, and
    reindex over the full continuous year range (missing years stay at
    zero -- nothing is interpolated or smoothed)."""
    grouped = (
        df.groupby(["_operating_year", "_category"])["_capacity_mw"]
        .sum()
        .unstack(fill_value=0.0)
    )
    for cat in STACK_ORDER:
        if cat not in grouped.columns:
            grouped[cat] = 0.0
    grouped = grouped[STACK_ORDER]

    full_years = np.arange(int(grouped.index.min()), REPORT_YEAR + 1)
    grouped = grouped.reindex(full_years, fill_value=0.0)
    grouped.index.name = "operating_year"

    return grouped / 1000.0  # MW -> GW


def build_figure(grouped_gw, start_year=None):
    """Build the stacked-bar matplotlib Figure (returned, not saved --
    caller decides whether to embed in the GUI and/or save to disk).

    `start_year`, if given, trims the DISPLAYED x-axis range to
    start_year..REPORT_YEAR. This only affects the chart -- it does not
    change what data was included/aggregated (the validation summary still
    reflects the full filtered dataset). If start_year is None or falls
    before the earliest year in the data, the full range is shown as before.

    Uses matplotlib.figure.Figure directly (not pyplot.subplots) because
    this runs on a background thread -- pyplot's global figure manager
    assumes it's only ever touched from the main thread, and calling it
    from a worker thread can crash or behave inconsistently with the
    TkAgg backend.
    """
    plot_data = grouped_gw
    if start_year is not None:
        plot_data = grouped_gw.loc[grouped_gw.index >= start_year]
        if len(plot_data) == 0:
            raise ValueError(
                f"Chosen start decade ({start_year}) is after the latest "
                f"in-service year in the data ({grouped_gw.index.max()}). "
                "Choose an earlier decade."
            )

    fig = Figure(figsize=(11, 6), dpi=100)
    ax = fig.add_subplot(111)

    years = plot_data.index.values
    bottom = np.zeros(len(years))

    for cat in STACK_ORDER:
        values = plot_data[cat].values
        if values.sum() == 0:
            continue
        ax.bar(years, values, bottom=bottom, width=1.0,
               color=CATEGORY_COLORS[cat], label=cat, edgecolor="none")
        bottom += values

    ax.set_title("U.S. Utility-Scale Electric Generating Capacity by Initial Operating Year",
                 fontsize=12, fontweight="bold", pad=12)
    ax.set_xlabel("Initial Operating Year", fontsize=10)
    ax.set_ylabel("Generating Capacity (GW)", fontsize=10)
    ax.set_xlim(years.min() - 1, REPORT_YEAR + 1)
    ax.xaxis.set_major_locator(mticker.MultipleLocator(10))
    ax.xaxis.set_minor_locator(mticker.MultipleLocator(1))
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.grid(axis="y", linestyle="-", linewidth=0.5, alpha=0.3)
    ax.set_axisbelow(True)
    ax.legend(loc="upper left", frameon=False, fontsize=8, title="Generation Category", title_fontsize=8)
    fig.tight_layout()
    return fig


def build_summary_text(df, grouped_gw, exclusions, unmapped_codes):
    lines = []
    lines.append("=" * 66)
    lines.append("VALIDATION SUMMARY")
    lines.append("=" * 66)
    lines.append(f"Generators included:        {len(df):,}")
    lines.append(f"Total capacity included:    {grouped_gw.values.sum():,.2f} GW")
    lines.append(f"Earliest in-service year:   {int(df['_operating_year'].min())}")
    lines.append(f"Latest in-service year:     {int(df['_operating_year'].max())}")
    lines.append("")
    lines.append("Capacity by generation category (GW):")
    for cat, val in grouped_gw.sum(axis=0).sort_values(ascending=False).items():
        lines.append(f"  {cat:<15} {val:>10,.2f} GW")
    lines.append("")
    lines.append("Records excluded (by reason):")
    for reason, count in exclusions.items():
        if reason == "total_excluded":
            continue
        lines.append(f"  {reason:<45} {count:>8,}")
    lines.append(f"  {'TOTAL EXCLUDED':<45} {exclusions['total_excluded']:>8,}")
    if unmapped_codes:
        lines.append("")
        lines.append(f"NOTE: unrecognized energy source code(s) mapped to 'Other': "
                      f"{sorted(unmapped_codes)}")
    lines.append("=" * 66)
    return "\n".join(lines)


def run_pipeline(input_path, sheet_name, output_path, log_fn, start_year=None):
    """Runs the full pipeline and returns (figure, summary_text). Reports
    progress via log_fn(str). `start_year` only trims the chart's displayed
    x-axis range (see build_figure) -- it does not change which generators
    are included in the underlying data or the validation summary."""
    log_fn(f"Reading: {input_path}")
    df_raw = load_generator_data(input_path, sheet_name=sheet_name or None)
    log_fn(f"Loaded {len(df_raw):,} raw rows.")

    cols = detect_columns(df_raw)
    log_fn("Detected columns:")
    for k, v in cols.items():
        log_fn(f"    {k:<15} -> {v}")

    df_clean, exclusions = filter_operating_generators(df_raw, cols)
    df_clean, unmapped_codes = map_energy_category(df_clean, cols)

    if len(df_clean) == 0:
        raise RuntimeError("No generators remained after filtering -- check "
                            "the detected columns and status codes above.")

    grouped_gw = aggregate_capacity(df_clean)
    if start_year is not None:
        log_fn(f"Displaying chart from {start_year} onward (per selected start decade).")
    fig = build_figure(grouped_gw, start_year=start_year)
    fig.savefig(output_path, dpi=300, bbox_inches="tight")
    log_fn(f"Saved chart to: {output_path}")

    summary = build_summary_text(df_clean, grouped_gw, exclusions, unmapped_codes)
    return fig, summary


# ===========================================================================
# TKINTER GUI
# ===========================================================================

class EiaGuiApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("EIA-860 Capacity-by-Year Chart Builder")
        self.geometry("1150x800")
        self.minsize(900, 650)

        self.input_path_var = tk.StringVar()
        self.sheet_var = tk.StringVar()
        self.output_path_var = tk.StringVar(
            value=os.path.join(os.getcwd(), "us_utility_scale_capacity_by_year.png")
        )

        self._build_widgets()
        self.current_fig = None

    def _build_widgets(self):
        pad = {"padx": 8, "pady": 6}

        form = ttk.Frame(self)
        form.pack(side="top", fill="x", **pad)

        # Input file row
        ttk.Label(form, text="Input file (EIA-860 generator data):").grid(row=0, column=0, sticky="w")
        ttk.Entry(form, textvariable=self.input_path_var, width=70).grid(row=1, column=0, sticky="we", padx=(0, 6))
        ttk.Button(form, text="Browse...", command=self._browse_input).grid(row=1, column=1)

        # Sheet name row
        ttk.Label(form, text="Excel sheet name (optional -- auto-detects 'Operable' if blank):").grid(
            row=2, column=0, sticky="w", pady=(10, 0))
        ttk.Entry(form, textvariable=self.sheet_var, width=40).grid(row=3, column=0, sticky="w")

        # Output file row
        ttk.Label(form, text="Output PNG:").grid(row=4, column=0, sticky="w", pady=(10, 0))
        ttk.Entry(form, textvariable=self.output_path_var, width=70).grid(row=5, column=0, sticky="we", padx=(0, 6))
        ttk.Button(form, text="Browse...", command=self._browse_output).grid(row=5, column=1)

        # Start decade row
        ttk.Label(form, text="Start x-axis from decade:").grid(row=6, column=0, sticky="w", pady=(10, 0))
        decade_choices = ["Auto (earliest data year)"] + [str(y) for y in range(1900, 2030, 10)]
        self.start_decade_var = tk.StringVar(value=decade_choices[0])
        self.start_decade_combo = ttk.Combobox(
            form, textvariable=self.start_decade_var, values=decade_choices,
            state="readonly", width=25,
        )
        self.start_decade_combo.grid(row=7, column=0, sticky="w")

        form.columnconfigure(0, weight=1)

        # Run button + status
        run_row = ttk.Frame(self)
        run_row.pack(side="top", fill="x", **pad)
        self.run_button = ttk.Button(run_row, text="Run", command=self._on_run)
        self.run_button.pack(side="left")
        self.status_var = tk.StringVar(value="Ready.")
        ttk.Label(run_row, textvariable=self.status_var).pack(side="left", padx=12)

        # Main split: log on the left, chart on the right
        main = ttk.PanedWindow(self, orient="horizontal")
        main.pack(side="top", fill="both", expand=True, **pad)

        log_frame = ttk.Frame(main)
        ttk.Label(log_frame, text="Log / validation summary").pack(anchor="w")
        self.log_box = scrolledtext.ScrolledText(log_frame, width=55, wrap="word",
                                                   font=("Courier New", 9))
        self.log_box.pack(fill="both", expand=True)
        main.add(log_frame, weight=1)

        chart_frame = ttk.Frame(main)
        ttk.Label(chart_frame, text="Chart preview").pack(anchor="w")
        self.chart_container = ttk.Frame(chart_frame)
        self.chart_container.pack(fill="both", expand=True)
        main.add(chart_frame, weight=2)

    def _browse_input(self):
        path = filedialog.askopenfilename(
            title="Select EIA-860 generator-level file",
            filetypes=[("EIA-860 data files", "*.xlsx *.xls *.csv"), ("All files", "*.*")],
        )
        if path:
            self.input_path_var.set(path)
            # Suggest an output filename alongside the input file.
            out_dir = os.path.dirname(path) or os.getcwd()
            self.output_path_var.set(os.path.join(out_dir, "us_utility_scale_capacity_by_year.png"))

    def _browse_output(self):
        path = filedialog.asksaveasfilename(
            title="Save chart as...",
            defaultextension=".png",
            filetypes=[("PNG image", "*.png")],
            initialfile=os.path.basename(self.output_path_var.get()),
        )
        if path:
            self.output_path_var.set(path)

    def _log(self, msg):
        self.log_box.insert("end", msg + "\n")
        self.log_box.see("end")
        self.update_idletasks()

    def _on_run(self):
        input_path = self.input_path_var.get().strip()
        output_path = self.output_path_var.get().strip()
        sheet_name = self.sheet_var.get().strip()

        decade_choice = self.start_decade_var.get().strip()
        start_year = None if decade_choice.startswith("Auto") else int(decade_choice)

        if not input_path:
            messagebox.showerror("Missing input", "Please choose an EIA-860 input file first.")
            return
        if not os.path.exists(input_path):
            messagebox.showerror("File not found", f"Could not find:\n{input_path}")
            return
        if not output_path:
            messagebox.showerror("Missing output", "Please choose an output PNG path.")
            return

        self.run_button.config(state="disabled")
        self.status_var.set("Running...")
        self.log_box.delete("1.0", "end")

        thread = threading.Thread(
            target=self._run_in_background,
            args=(input_path, sheet_name, output_path, start_year),
            daemon=True,
        )
        thread.start()

    def _run_in_background(self, input_path, sheet_name, output_path, start_year):
        try:
            fig, summary = run_pipeline(input_path, sheet_name, output_path,
                                         self._log_threadsafe, start_year=start_year)
            self.after(0, self._on_success, fig, summary)
        except Exception as exc:
            tb = traceback.format_exc()
            self.after(0, self._on_error, str(exc), tb)

    def _log_threadsafe(self, msg):
        self.after(0, self._log, msg)

    def _on_success(self, fig, summary):
        self._log("\n" + summary)
        self.status_var.set("Done.")
        self.run_button.config(state="normal")
        self._embed_figure(fig)

    def _on_error(self, msg, tb):
        self._log(f"\nERROR: {msg}\n{tb}")
        self.status_var.set("Failed.")
        self.run_button.config(state="normal")
        messagebox.showerror("Error", msg)

    def _embed_figure(self, fig):
        for child in self.chart_container.winfo_children():
            child.destroy()
        # Drop the old Figure reference so it can be garbage-collected.
        # (Not a pyplot-tracked figure, so no plt.close() is needed here.)
        self.current_fig = fig

        canvas = FigureCanvasTkAgg(fig, master=self.chart_container)
        canvas.draw()
        canvas.get_tk_widget().pack(fill="both", expand=True)


def main():
    app = EiaGuiApp()
    app.mainloop()


if __name__ == "__main__":
    main()
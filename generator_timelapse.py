#!/usr/bin/env python3
"""
EIA-860 generator buildout timelapse (MP4)
==========================================

Reads the raw EIA-860 Excel files (Generator + Plant), and renders an MP4
showing U.S. generators appearing on a map in the year they first came into
service. Generators never disappear, so the video shows cumulative growth.

Run with a window (dropdowns + slider):

    python generator_timelapse.py

Run without a window:

    python generator_timelapse.py --headless --generator 3_1_Generator_Y2025.xlsx \
        --plant 2___Plant_Y2025.xlsx --start 1990 --end 2025 --duration 30

Everything you are likely to want to change is in the CONFIG section below.
"""
from __future__ import annotations

import argparse
import csv
import queue
import shutil
import sys
import threading
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # render off-screen; the Tk window is separate

import geopandas as gpd
import numpy as np
import pandas as pd
from matplotlib import font_manager
from matplotlib.animation import FFMpegWriter, FuncAnimation
from matplotlib.figure import Figure
from pyproj import Transformer

# =============================================================================
# CONFIG
# =============================================================================

# ---- Output ----------------------------------------------------------------
OUTPUT_FILENAME = "EIA860_generator_timelapse.mp4"
FPS = 30
VIDEO_WIDTH_PX, VIDEO_HEIGHT_PX, DPI = 1920, 1080, 100
MIN_SECONDS, MAX_SECONDS = 10, 60

# ---- Data ------------------------------------------------------------------
# "nameplate" or "summer". Nameplate is the default.
CAPACITY_FIELD = "nameplate"

# Label used in the video footnote. Change it if your file is a different vintage.
DATASET_AS_OF_LABEL = "12/31/2025"

# In-service years outside this range are treated as invalid and reported.
VALID_YEAR_RANGE = (1880, 2025)

# Year the start-year dropdown defaults to (if it exists in the data).
DEFAULT_START_YEAR = 1990

# Keep only these EIA operating status codes (OP = operating, SB = standby,
# OA = out of service but expected back, OS = out of service, not expected back).
# Set to None to keep every status in the sheet.
STATUS_INCLUDE = ["OP", "SB", "OA", "OS"]

# If True, only generators with valid coordinates are counted in the statistics,
# so the numbers always match what is drawn on the map.
STATS_REQUIRE_COORDINATES = True

# EIA sometimes has positive longitudes for U.S. plants (missing minus sign).
FIX_POSITIVE_LONGITUDE = True

# ---- Column mapping ----------------------------------------------------------
# Each key maps to a list of accepted header names (case and extra spaces are
# ignored). Columns are found by NAME, never by position. If your file uses a
# different header, add it to the list.
#
# Generator sheet ("Operable" tab of 3_1_Generator_YYYY.xlsx)
GENERATOR_COLUMNS = {
    "plant_code": ["Plant Code"],
    "generator_id": ["Generator ID"],
    "state": ["State", "Plant State"],
    "capacity_nameplate": ["Nameplate Capacity (MW)"],
    "capacity_summer": ["Summer Capacity (MW)"],
    "year": ["Operating Year"],
    "energy_source": ["Energy Source 1", "Energy Source Code"],
    "prime_mover": ["Prime Mover", "Prime Mover Code"],
    "status": ["Status"],
}
GENERATOR_REQUIRED = ["plant_code", "generator_id", "year", "energy_source"]
GENERATOR_SHEET_HINTS = ["Operable"]

# Plant sheet ("Plant" tab of 2___Plant_YYYY.xlsx)
PLANT_COLUMNS = {
    "plant_code": ["Plant Code"],
    "latitude": ["Latitude"],
    "longitude": ["Longitude"],
    "state": ["State"],
}
PLANT_REQUIRED = ["plant_code", "latitude", "longitude"]
PLANT_SHEET_HINTS = ["Plant"]

# ---- Map -------------------------------------------------------------------
# The map is drawn in an Albers equal-area projection (EPSG:5070).
MAP_CRS = "EPSG:5070"

# Tried in order. The first that works is cached in ./map_cache/.
# Set LOCAL_STATES_FILE to a shapefile/GeoJSON path to skip downloading.
LOCAL_STATES_FILE = None
STATE_SOURCES = [
    ("census_zip", "https://www2.census.gov/geo/tiger/GENZ2022/shp/cb_2022_us_state_20m.zip"),
    ("geojson", "https://raw.githubusercontent.com/python-visualization/folium/main/examples/data/us-states.json"),
]
MAP_CACHE_DIR = Path(__file__).resolve().parent / "map_cache"

# ---- Look ------------------------------------------------------------------
THEME = "dark"  # "dark" or "light"
THEMES = {
    "dark": dict(bg="#0b1220", text="#f2f5f9", muted="#8fa1b8",
                 state_fill="#141d2e", state_edge="#2f3d57", divider="#2f3d57"),
    "light": dict(bg="#ffffff", text="#14202e", muted="#5c6b7d",
                  state_fill="#eef1f5", state_edge="#b4bfce", divider="#d3d9e1"),
}
FONT_CANDIDATES = ["Segoe UI", "Inter", "Helvetica Neue", "Arial", "DejaVu Sans"]

TITLE = "U.S. Electric Generator Buildout"

# Marker area (points^2) grows with sqrt(capacity), clipped to [MIN, MAX].
MARKER_MIN_SIZE = 4.0
MARKER_MAX_SIZE = 130.0
MARKER_CAPACITY_CLIP_MW = 1500.0  # anything larger is drawn at MARKER_MAX_SIZE
MARKER_ALPHA = 0.80

# New generators fade/scale in during this fraction of each year's frames; the
# rest of the year is a hold. Statistics count up over the same window.
ANIM_FRACTION = 0.6

# ---- Energy source colors -----------------------------------------------------
# Replace this with the blue from your own project color scheme.
HYDRO_BLUE = "#1f78d1"

ENERGY_SOURCE_COLORS = {
    "Coal": "#8a8a8a",
    "Natural Gas": "#f5a623",
    "Petroleum": "#e5484d",
    "Nuclear": "#b45fe0",
    "Hydroelectric": HYDRO_BLUE,
    "Pumped Storage": "#7fa7c9",
    "Wind": "#2fd0b5",
    "Solar": "#ffdd33",
    "Biomass": "#56b357",
    "Geothermal": "#a0522d",
    "Battery Storage": "#ff8fab",
    "Other": "#d9c6a5",
}

# ---- EIA energy source code -> displayed category --------------------------------
# Codes are the EIA-860 "Energy Source" codes. Any code not listed here falls
# into "Other" and is reported as a warning.
ENERGY_SOURCE_CATEGORY = {
    # Coal
    "ANT": "Coal", "BIT": "Coal", "LIG": "Coal", "SUB": "Coal", "WC": "Coal",
    "RC": "Coal", "SGC": "Coal",
    # Natural gas
    "NG": "Natural Gas",
    # Petroleum (liquids, petroleum coke, propane, petroleum-derived syngas)
    "DFO": "Petroleum", "JF": "Petroleum", "KER": "Petroleum", "PC": "Petroleum",
    "PG": "Petroleum", "RFO": "Petroleum", "WO": "Petroleum", "SGP": "Petroleum",
    # Nuclear
    "NUC": "Nuclear",
    # Water (conventional hydro; pumped storage is split out by prime mover)
    "WAT": "Hydroelectric",
    # Wind, solar, geothermal
    "WND": "Wind", "SUN": "Solar", "GEO": "Geothermal",
    # Biomass: ag byproducts, black liquor, landfill gas, MSW, other biomass
    # gas/liquid/solid, sludge, wood liquids/solids
    "AB": "Biomass", "BLQ": "Biomass", "LFG": "Biomass", "MSW": "Biomass",
    "MSB": "Biomass", "OBG": "Biomass", "OBL": "Biomass", "OBS": "Biomass",
    "SLW": "Biomass", "WDL": "Biomass", "WDS": "Biomass",
    # Energy storage (EIA reports batteries with the code MWH)
    "MWH": "Battery Storage",
    # Other, non-renewable
    "BFG": "Other", "OG": "Other", "MSN": "Other", "TDF": "Other",
    "WH": "Other", "PUR": "Other", "H2": "Other", "OTH": "Other",
}

# ---- Renewable definition -----------------------------------------------------
# Based on EIA's renewable energy sources: conventional hydro, wind, solar,
# geothermal, and biomass. Pumped storage, batteries, non-biogenic waste and
# tire-derived fuel are NOT counted as renewable.
RENEWABLE_CODES = {
    "WAT", "WND", "SUN", "GEO",
    "AB", "BLQ", "LFG", "MSW", "MSB", "OBG", "OBL", "OBS", "SLW", "WDL", "WDS",
}

# ---- Geography -------------------------------------------------------------------
STATE_NAMES = {
    "AL": "Alabama", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware",
    "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia", "ID": "Idaho",
    "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas",
    "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska",
    "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico",
    "NY": "New York", "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio",
    "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island",
    "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas",
    "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
    "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
}
CONUS_STATES = set(STATE_NAMES)
NAME_TO_ABBR = {name.lower(): abbr for abbr, name in STATE_NAMES.items()}
LAT_RANGE, LON_RANGE = (24.0, 50.0), (-125.0, -66.0)

# ---- Layout (figure fractions) ------------------------------------------------------
MAP_RECT = [0.010, 0.060, 0.725, 0.850]
PANEL_RECT = [0.750, 0.045, 0.235, 0.905]
STAT_LABEL_Y = [0.470, 0.350, 0.255, 0.160, 0.065]  # panel-axes coordinates


class DataError(Exception):
    """Raised for problems with the input files that the user can fix."""


class RenderCancelled(Exception):
    pass


# =============================================================================
# 1. LOADING
# =============================================================================

def _norm(text) -> str:
    return " ".join(str(text).strip().lower().split())


def _open_source(path):
    p = Path(path)
    if not p.exists():
        raise DataError(f"File not found: {p}")
    if p.suffix.lower() in (".xlsx", ".xlsm", ".xls"):
        return pd.ExcelFile(p)
    if p.suffix.lower() == ".csv":
        return p
    raise DataError(f"Unsupported file type: {p.suffix} (use .xlsx or .csv)")


def _sheet_names(src):
    return list(src.sheet_names) if isinstance(src, pd.ExcelFile) else [None]


def _preview(src, sheet, nrows=8):
    """First few rows as lists, used to find the header row."""
    if isinstance(src, pd.ExcelFile):
        df = pd.read_excel(src, sheet_name=sheet, header=None, nrows=nrows)
        return [[v for v in row] for row in df.values.tolist()]
    rows = []
    with open(src, newline="", encoding="utf-8", errors="replace") as f:
        for i, row in enumerate(csv.reader(f)):
            if i >= nrows:
                break
            rows.append(row)
    return rows


def _find_table(src, columns, required, hints):
    """Find the sheet and header row that contain all required columns."""
    names = _sheet_names(src)
    ordered = [n for h in hints for n in names if n and _norm(h) in _norm(n)]
    ordered += [n for n in names if n not in ordered]
    for sheet in ordered:
        for row_idx, row in enumerate(_preview(src, sheet)):
            cells = {_norm(v) for v in row if pd.notna(v) and str(v).strip()}
            if all(any(_norm(a) in cells for a in columns[k]) for k in required):
                return sheet, row_idx
    return None, None


def _read_table(path, columns, required, hints, what, log):
    src = _open_source(path)
    sheet, header_row = _find_table(src, columns, required, hints)
    if header_row is None:
        needed = ", ".join(f"{k} {columns[k]}" for k in required)
        raise DataError(
            f"Could not find the {what} table in {Path(path).name}.\n"
            f"Looked for a sheet with columns: {needed}.\n"
            f"Edit the column mapping in the CONFIG section if your headers differ."
        )
    wanted = {_norm(a) for alts in columns.values() for a in alts}
    kwargs = dict(header=header_row, usecols=lambda c: _norm(c) in wanted)
    if isinstance(src, pd.ExcelFile):
        df = pd.read_excel(src, sheet_name=sheet, **kwargs)
    else:
        df = pd.read_csv(src, encoding="utf-8", encoding_errors="replace", **kwargs)
    rename = {}
    for key, alts in columns.items():
        for col in df.columns:
            if _norm(col) in {_norm(a) for a in alts} and col not in rename:
                rename[col] = key
                break
    df = df.rename(columns=rename)[list(rename.values())]
    for key in columns:
        if key not in df.columns:
            df[key] = np.nan
    log(f"Read {what}: sheet '{sheet}' ({len(df):,} rows)" if sheet else f"Read {what}: {len(df):,} rows")
    return df


def load_data(generator_path, plant_path=None, log=print):
    """Read the generator and plant tables. Returns (generators, plants)."""
    if not generator_path:
        raise DataError("Choose the EIA-860 Generator file first.")
    gen = _read_table(generator_path, GENERATOR_COLUMNS, GENERATOR_REQUIRED,
                      GENERATOR_SHEET_HINTS, "generator table", log)
    plant_source = plant_path or generator_path  # plant sheet may be in the same workbook
    plant = _read_table(plant_source, PLANT_COLUMNS, PLANT_REQUIRED,
                        PLANT_SHEET_HINTS, "plant table", log)
    return gen, plant


# =============================================================================
# 2. CLEANING
# =============================================================================

def _ids_to_str(series: pd.Series) -> pd.Series:
    """Generator IDs as clean strings (1.0 -> '1')."""
    def fix(v):
        if pd.isna(v):
            return ""
        if isinstance(v, float) and v.is_integer():
            return str(int(v))
        return str(v).strip()
    return series.map(fix)


def is_renewable(energy_source_code, prime_mover=None) -> bool:
    """True if an EIA energy source code counts as renewable.

    Renewable = conventional hydro, wind, solar, geothermal and biomass codes
    (see RENEWABLE_CODES). Pumped storage (prime mover PS) uses the water code
    but is not a renewable source, so it is excluded.
    """
    code = str(energy_source_code).strip().upper()
    if code == "WAT" and str(prime_mover).strip().upper() == "PS":
        return False
    return code in RENEWABLE_CODES


def map_energy_sources(df: pd.DataFrame, log=print) -> pd.DataFrame:
    """Add a displayed 'category' column from the EIA energy source code."""
    code = df["energy_source"].astype("string").str.strip().str.upper().fillna("")
    pm = df["prime_mover"].astype("string").str.strip().str.upper().fillna("")
    category = code.map(ENERGY_SOURCE_CATEGORY)

    unknown = code[category.isna() & (code != "")]
    if len(unknown):
        counts = unknown.value_counts().to_dict()
        log(f"WARNING: {len(unknown):,} generators have energy-source codes not in the mapping "
            f"(shown as Other): {counts}")
    blank = int((code == "").sum())
    if blank:
        log(f"WARNING: {blank:,} generators have no energy-source code (shown as Other).")

    category = category.fillna("Other")
    category = category.mask((code == "WAT") & (pm == "PS"), "Pumped Storage")
    category = category.mask((pm == "BA") & (category == "Other"), "Battery Storage")
    df = df.copy()
    df["energy_source"] = code
    df["prime_mover"] = pm
    df["category"] = category.astype(str)
    return df


def classify_renewables(df: pd.DataFrame) -> pd.DataFrame:
    """Add a boolean 'renewable' column using is_renewable()."""
    combos = df[["energy_source", "prime_mover"]].drop_duplicates()
    lookup = {(c, p): is_renewable(c, p) for c, p in combos.itertuples(index=False)}
    df = df.copy()
    df["renewable"] = [lookup[(c, p)] for c, p in zip(df["energy_source"], df["prime_mover"])]
    return df


def clean_data(gen: pd.DataFrame, plant: pd.DataFrame, log=print) -> pd.DataFrame:
    """Clean, merge, validate and filter. Prints a summary of everything dropped.

    Duplicates: a generator is identified by Plant Code + Generator ID. If that
    pair appears more than once, only the first row is kept.
    """
    cap_key = "capacity_nameplate" if CAPACITY_FIELD == "nameplate" else "capacity_summer"
    if gen[cap_key].isna().all():
        raise DataError(f"The generator table has no values for the '{CAPACITY_FIELD}' capacity column "
                        f"{GENERATOR_COLUMNS[cap_key]}. Change CAPACITY_FIELD or the column mapping.")

    warnings = []
    n_loaded = len(gen)

    gen = gen.copy()
    gen["plant_code"] = pd.to_numeric(gen["plant_code"], errors="coerce")
    n_noplant = int(gen["plant_code"].isna().sum())
    gen = gen.dropna(subset=["plant_code"])
    gen["plant_code"] = gen["plant_code"].astype(int)
    gen["generator_id"] = _ids_to_str(gen["generator_id"])
    gen["state"] = gen["state"].astype("string").str.strip().str.upper()
    if n_noplant:
        warnings.append(f"{n_noplant:,} rows had no plant code and were dropped")

    # --- duplicates
    dup = gen.duplicated(["plant_code", "generator_id"], keep="first")
    n_dup = int(dup.sum())
    gen = gen.loc[~dup].copy()
    if n_dup:
        warnings.append(f"{n_dup:,} duplicate generator rows (same plant + generator ID) were dropped")

    # --- plant coordinates
    plant = plant.copy()
    plant["plant_code"] = pd.to_numeric(plant["plant_code"], errors="coerce")
    plant = plant.dropna(subset=["plant_code"]).drop_duplicates("plant_code")
    plant["plant_code"] = plant["plant_code"].astype(int)
    plant["latitude"] = pd.to_numeric(plant["latitude"], errors="coerce")
    plant["longitude"] = pd.to_numeric(plant["longitude"], errors="coerce")
    plant["state"] = plant["state"].astype("string").str.strip().str.upper()
    gen = gen.merge(plant[["plant_code", "latitude", "longitude", "state"]]
                    .rename(columns={"state": "plant_state"}), on="plant_code", how="left")
    gen["state"] = gen["state"].fillna(gen["plant_state"])
    no_plant_match = int(gen["latitude"].isna().sum())

    # --- status filter
    if STATUS_INCLUDE and gen["status"].notna().any():
        status = gen["status"].astype("string").str.strip().str.upper()
        drop = status.notna() & ~status.isin(STATUS_INCLUDE)
        if drop.any():
            warnings.append(f"{int(drop.sum()):,} generators excluded by status "
                            f"{status[drop].value_counts().to_dict()} (keeping {STATUS_INCLUDE})")
        gen = gen.loc[~drop].copy()

    # --- geography: contiguous U.S. only
    outside = ~gen["state"].isin(CONUS_STATES)
    if outside.any():
        warnings.append(f"{int(outside.sum()):,} generators outside the contiguous U.S. were excluded "
                        f"{gen.loc[outside, 'state'].fillna('missing').value_counts().head(8).to_dict()}")
    gen = gen.loc[~outside].copy()

    # --- year
    year = pd.to_numeric(gen["year"], errors="coerce")
    missing_year = int(year.isna().sum())
    lo, hi = VALID_YEAR_RANGE
    bad_year = year.notna() & ((year < lo) | (year > hi) | (year % 1 != 0))
    if missing_year:
        warnings.append(f"{missing_year:,} generators have no in-service year")
    if bad_year.any():
        warnings.append(f"{int(bad_year.sum()):,} generators have an invalid in-service year "
                        f"(outside {lo}-{hi}): {sorted(year[bad_year].unique().tolist())[:8]}")
    gen["year"] = year.where(~bad_year)
    valid_year = gen["year"].notna()

    # --- capacity
    cap = pd.to_numeric(gen[cap_key], errors="coerce")
    missing_cap = int(cap.isna().sum())
    nonpos = int((cap <= 0).sum())
    if missing_cap:
        warnings.append(f"{missing_cap:,} generators have no {CAPACITY_FIELD} capacity")
    if nonpos:
        warnings.append(f"{nonpos:,} generators have zero or negative {CAPACITY_FIELD} capacity")
    gen["capacity"] = cap.where(cap > 0)
    valid_cap = gen["capacity"].notna()

    # --- coordinates
    lat, lon = gen["latitude"], gen["longitude"]
    if FIX_POSITIVE_LONGITUDE:
        fix = lon.between(-LON_RANGE[1], -LON_RANGE[0])
        if fix.any():
            warnings.append(f"{int(fix.sum()):,} plants had a positive longitude; sign flipped")
        lon = lon.where(~fix, -lon)
    gen["latitude"], gen["longitude"] = lat, lon
    missing_coord = int((lat.isna() | lon.isna()).sum())
    valid_coord = lat.between(*LAT_RANGE) & lon.between(*LON_RANGE)
    if missing_coord:
        warnings.append(f"{missing_coord:,} generators have missing latitude/longitude "
                        f"({no_plant_match:,} of them have no matching plant row)")
    off_map = int((~valid_coord).sum()) - missing_coord
    if off_map > 0:
        warnings.append(f"{off_map:,} generators have coordinates outside the contiguous U.S. box")
    gen["has_coords"] = valid_coord

    gen = map_energy_sources(gen, log=lambda m: warnings.append(m.replace("WARNING: ", "")))
    gen = classify_renewables(gen)

    keep = valid_year & valid_cap
    dropped_mw = float(cap[~keep].sum()) if (~keep).any() else 0.0
    if STATS_REQUIRE_COORDINATES:
        no_coord_keep = keep & ~valid_coord
        if no_coord_keep.any():
            warnings.append(f"{int(no_coord_keep.sum()):,} otherwise-valid generators "
                            f"({cap[no_coord_keep].sum() / 1000:,.1f} GW) lack valid coordinates and are "
                            f"excluded from both the map and the statistics")
        keep = keep & valid_coord
    out = gen.loc[keep].copy()
    out["year"] = out["year"].astype(int)

    # --- summary
    log("")
    log("DATA SUMMARY")
    log("-" * 44)
    log(f"Loaded generators:              {n_loaded:,}")
    log(f"Used in video:                  {len(out):,}")
    if len(out):
        log(f"Year range:                     {out['year'].min()}-{out['year'].max()}")
    log(f"With valid coordinates:         {int(valid_coord.sum()):,}")
    log(f"With valid capacity:            {int(valid_cap.sum()):,}")
    log(f"Renewable generators:           {int(out['renewable'].sum()):,}")
    log(f"Capacity field:                 {CAPACITY_FIELD}")
    counts = out["category"].value_counts()
    log("Energy-source categories:")
    for cat in ENERGY_SOURCE_COLORS:
        if cat in counts:
            log(f"   {cat:<18}{counts[cat]:>8,}")
    if warnings:
        log("")
        log("WARNINGS")
        for w in warnings:
            log(f" - {w}")
    log("-" * 44)
    if out.empty:
        raise DataError("No usable generators remain after cleaning. See the warnings above.")
    return out.reset_index(drop=True)


# =============================================================================
# 3. YEARLY PRECOMPUTATION
# =============================================================================

@dataclass
class Timing:
    start_year: int
    end_year: int
    duration: float
    fps: int
    number_of_years: int
    seconds_per_year: float
    total_frames: int


def compute_timing(start_year, end_year, duration, fps=FPS) -> Timing:
    n = end_year - start_year + 1
    return Timing(start_year, end_year, duration, fps, n, duration / n, round(duration * fps))


def validate_selection(start_year, end_year, duration, available_years):
    """Return an error message, or None if the selection is fine."""
    if start_year is None or end_year is None:
        return "Choose a start year and an end year."
    if start_year > end_year:
        return "Start year must be less than or equal to the end year."
    if start_year not in available_years or end_year not in available_years:
        return "Selected years must exist in the dataset."
    if not (MIN_SECONDS <= duration <= MAX_SECONDS):
        return f"Video length must be between {MIN_SECONDS} and {MAX_SECONDS} seconds."
    return None


@dataclass
class YearlyData:
    start_year: int
    end_year: int
    yearly_total_capacity: dict      # year -> MW installed by end of that year
    yearly_renewable_capacity: dict  # year -> MW
    yearly_state_capacity: dict      # year -> {state: MW}
    yearly_highest_state: dict       # year -> (state abbr, MW)
    yearly_generators: dict          # year -> number of generators drawn so far
    xy: np.ndarray                   # projected coordinates, sorted by year
    years: np.ndarray                # in-service year of each drawn generator
    rgba: np.ndarray                 # base color per generator
    sizes: np.ndarray                # base marker area per generator
    categories_present: list


def marker_sizes(mw: np.ndarray) -> np.ndarray:
    """Square-root scaling with a floor and a ceiling (documented in README)."""
    frac = np.sqrt(np.clip(mw, 0, MARKER_CAPACITY_CLIP_MW) / MARKER_CAPACITY_CLIP_MW)
    return MARKER_MIN_SIZE + (MARKER_MAX_SIZE - MARKER_MIN_SIZE) * frac


def _hex_to_rgba(color: str, alpha: float):
    color = color.lstrip("#")
    r, g, b = (int(color[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return (r, g, b, alpha)


def prepare_yearly_data(df: pd.DataFrame, start_year: int, end_year: int) -> YearlyData:
    """Precompute every per-year number once so frames only do lookups."""
    work = df[df["year"] <= end_year]
    base_year = min(start_year - 1, int(work["year"].min()))
    years = np.arange(base_year, end_year + 1)

    total = work.groupby("year")["capacity"].sum().reindex(years, fill_value=0).cumsum()
    renew = (work[work["renewable"]].groupby("year")["capacity"].sum()
             .reindex(years, fill_value=0).cumsum())
    by_state = (work.pivot_table(index="year", columns="state", values="capacity", aggfunc="sum")
                .reindex(years).fillna(0).cumsum())

    yearly_total = {int(y): float(v) for y, v in total.items()}
    yearly_renew = {int(y): float(v) for y, v in renew.items()}
    yearly_state, yearly_top = {}, {}
    for y, row in by_state.iterrows():
        yearly_state[int(y)] = {s: float(v) for s, v in row.items()}
        top = row.idxmax() if row.max() > 0 else ""
        yearly_top[int(y)] = (top, float(row.max()) if top else 0.0)

    # --- drawn generators (sorted by year so newest are drawn on top)
    draw = work[work["has_coords"]].sort_values("year", kind="stable")
    transformer = Transformer.from_crs("EPSG:4326", MAP_CRS, always_xy=True)
    x, y = transformer.transform(draw["longitude"].to_numpy(), draw["latitude"].to_numpy())
    xy = np.column_stack([x, y])
    yrs = draw["year"].to_numpy()
    colors = np.array([_hex_to_rgba(ENERGY_SOURCE_COLORS[c], MARKER_ALPHA) for c in draw["category"]])
    sizes = marker_sizes(draw["capacity"].to_numpy())
    counts = {int(yr): int(np.searchsorted(yrs, yr, side="right")) for yr in years}
    present = [c for c in ENERGY_SOURCE_COLORS if c in set(draw["category"])]

    return YearlyData(start_year, end_year, yearly_total, yearly_renew, yearly_state, yearly_top,
                      counts, xy, yrs, colors, sizes, present)


def calculate_statistics(data: YearlyData, year: int, t: float) -> dict:
    """Statistics for a frame. t in [0, 1] blends from the previous year to this one."""
    prev = year - 1
    lerp = lambda a, b: a + (b - a) * t
    state, _ = data.yearly_highest_state[year]
    state_prev = data.yearly_state_capacity[prev].get(state, 0.0) if state else 0.0
    state_now = data.yearly_state_capacity[year].get(state, 0.0) if state else 0.0
    return {
        "year": year,
        "total": lerp(data.yearly_total_capacity[prev], data.yearly_total_capacity[year]),
        "renewable": lerp(data.yearly_renewable_capacity[prev], data.yearly_renewable_capacity[year]),
        "state": STATE_NAMES.get(state, "None") if state else "None",
        "state_capacity": lerp(state_prev, state_now),
    }


def format_capacity(mw: float) -> str:
    """MW in, display string out. Sensible rounding, no fake precision."""
    if mw >= 10_000:
        return f"{mw / 1000:,.0f} GW"
    if mw >= 1_000:
        return f"{mw / 1000:,.1f} GW"
    return f"{mw:,.0f} MW"


# =============================================================================
# 4. MAP + FIGURE
# =============================================================================

def _download(url: str, dest: Path):
    req = urllib.request.Request(url, headers={"User-Agent": "eia860-timelapse"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        dest.write_bytes(resp.read())


def _normalize_states(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    cols = {c.lower(): c for c in gdf.columns}
    if "stusps" in cols:
        gdf["abbr"] = gdf[cols["stusps"]].astype(str)
    elif "name" in cols:
        gdf["abbr"] = gdf[cols["name"]].astype(str).str.lower().map(NAME_TO_ABBR)
    else:
        raise DataError("The states file needs a STUSPS or name column.")
    if gdf.crs is None:
        gdf = gdf.set_crs("EPSG:4326")
    gdf = gdf[gdf["abbr"].isin(CONUS_STATES)]
    if len(gdf) < 48:
        raise DataError(f"Expected 49 contiguous states/DC in the map file, found {len(gdf)}.")
    return gdf[["abbr", "geometry"]].to_crs(MAP_CRS)


def load_states(log=print) -> gpd.GeoDataFrame:
    """Contiguous U.S. state outlines. Downloads once, then uses ./map_cache/."""
    if LOCAL_STATES_FILE:
        return _normalize_states(gpd.read_file(LOCAL_STATES_FILE))
    MAP_CACHE_DIR.mkdir(exist_ok=True)
    errors = []
    # Prefer a source that is already cached so repeat runs never hit the network.
    def cached(source):
        kind, url = source
        if kind == "census_zip":
            folder = MAP_CACHE_DIR / Path(url).stem
            return folder.exists() and next(folder.glob("*.shp"), None) is not None
        return (MAP_CACHE_DIR / Path(url).name).exists()
    for kind, url in sorted(STATE_SOURCES, key=lambda src: not cached(src)):
        try:
            if kind == "census_zip":
                folder = MAP_CACHE_DIR / Path(url).stem
                shp = next(folder.glob("*.shp"), None) if folder.exists() else None
                if shp is None:
                    log("Downloading state boundaries (U.S. Census cartographic boundary file)...")
                    zpath = MAP_CACHE_DIR / Path(url).name
                    _download(url, zpath)
                    with zipfile.ZipFile(zpath) as z:
                        z.extractall(folder)
                    shp = next(folder.glob("*.shp"))
                return _normalize_states(gpd.read_file(shp))
            path = MAP_CACHE_DIR / Path(url).name
            if not path.exists():
                log("Downloading state boundaries (GeoJSON fallback)...")
                _download(url, path)
            return _normalize_states(gpd.read_file(path))
        except Exception as exc:  # try the next source
            errors.append(f"{url}: {exc}")
            log(f"Could not use {Path(url).name} ({type(exc).__name__}); trying the next map source...")
    raise DataError("Could not get a U.S. states map file.\n" + "\n".join(errors) +
                    "\nDownload a states shapefile/GeoJSON and set LOCAL_STATES_FILE in the CONFIG section.")


def pick_font() -> str:
    available = {f.name for f in font_manager.fontManager.ttflist}
    return next((f for f in FONT_CANDIDATES if f in available), "DejaVu Sans")


def create_map(fig, states, theme):
    ax = fig.add_axes(MAP_RECT)
    states.plot(ax=ax, facecolor=theme["state_fill"], edgecolor=theme["state_edge"],
                linewidth=0.8, zorder=1)
    minx, miny, maxx, maxy = states.total_bounds
    padx, pady = (maxx - minx) * 0.01, (maxy - miny) * 0.01
    ax.set_xlim(minx - padx, maxx + padx)
    ax.set_ylim(miny - pady, maxy + pady)
    ax.set_aspect("equal")
    ax.axis("off")
    scatter = ax.scatter(np.empty(0), np.empty(0), s=1, linewidths=0, edgecolors="none", zorder=3)
    return ax, scatter


def create_legend(panel, categories, theme, font):
    panel.text(0.0, 0.985, "ENERGY SOURCE", color=theme["muted"], fontsize=13,
               fontweight="bold", va="top", family=font)
    top, floor = 0.935, 0.545
    step = min(0.037, (top - floor) / max(len(categories) - 1, 1))
    for i, cat in enumerate(categories):
        y = top - i * step
        panel.scatter([0.025], [y], s=170, color=ENERGY_SOURCE_COLORS[cat], linewidths=0,
                      clip_on=False)
        panel.text(0.085, y, cat, color=theme["text"], fontsize=15, va="center", family=font)


def create_statistics_panel(panel, theme, font):
    """Static labels plus text objects that are updated every frame."""
    panel.plot([0, 1], [0.505, 0.505], color=theme["divider"], linewidth=1.2)
    labels = ["YEAR", "TOTAL INSTALLED CAPACITY", "TOTAL RENEWABLE CAPACITY",
              "HIGHEST-CAPACITY STATE", "STATE CAPACITY"]
    sizes = [50, 34, 34, 28, 34]
    keys = ["year", "total", "renewable", "state", "state_capacity"]
    values = {}
    for i, (label, size, key) in enumerate(zip(labels, sizes, keys)):
        y = STAT_LABEL_Y[i]
        panel.text(0.0, y, label, color=theme["muted"], fontsize=12.5, fontweight="bold",
                   va="top", family=font)
        values[key] = panel.text(0.0, y - 0.028, "", color=theme["text"], fontsize=size,
                                 fontweight="bold", va="top", family=font)
    return values


def build_figure(states, data: YearlyData, timing: Timing):
    theme = THEMES[THEME]
    font = pick_font()
    fig = Figure(figsize=(VIDEO_WIDTH_PX / DPI, VIDEO_HEIGHT_PX / DPI), dpi=DPI,
                 facecolor=theme["bg"])
    ax, scatter = create_map(fig, states, theme)

    fig.text(0.015, 0.975, TITLE, color=theme["text"], fontsize=30, fontweight="bold",
             va="top", family=font)
    cap_word = "Nameplate" if CAPACITY_FIELD == "nameplate" else "Summer"
    fig.text(0.015, 0.925, f"Cumulative {cap_word.lower()} capacity of generators by year first in service",
             color=theme["muted"], fontsize=14, va="top", family=font)
    fig.text(0.015, 0.022,
             f"Generators operating as of {DATASET_AS_OF_LABEL}; retired units are not shown. "
             f"Marker area scales with {cap_word.lower()} capacity. Source: U.S. EIA, Form EIA-860.",
             color=theme["muted"], fontsize=11, va="bottom", family=font)

    panel = fig.add_axes(PANEL_RECT)
    panel.set_xlim(0, 1)
    panel.set_ylim(0, 1)
    panel.axis("off")
    create_legend(panel, data.categories_present, theme, font)
    texts = create_statistics_panel(panel, theme, font)
    return fig, scatter, texts


# =============================================================================
# 5. ANIMATION
# =============================================================================

def _smoothstep(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return x * x * (3 - 2 * x)


def frame_state(frame: int, timing: Timing):
    """Map a frame number to (year, eased progress).

    The video is split into equal time slices, one per year. Because the slice
    boundaries are computed from the frame number (not rounded per year), the
    total frame count is exactly round(duration * fps).
    """
    pos = frame * timing.number_of_years / timing.total_frames
    idx = min(int(pos), timing.number_of_years - 1)
    progress = pos - idx
    return timing.start_year + idx, _smoothstep(progress / ANIM_FRACTION)


def create_animation(fig, scatter, texts, data: YearlyData, timing: Timing, on_frame=None):
    def update(frame):
        year, t = frame_state(frame, timing)
        k_prev = data.yearly_generators[year - 1]
        k_cur = data.yearly_generators[year]

        colors = data.rgba[:k_cur].copy()
        sizes = data.sizes[:k_cur].copy()
        if k_cur > k_prev:  # this year's new generators fade and scale in
            colors[k_prev:, 3] = MARKER_ALPHA * t
            sizes[k_prev:] *= 0.35 + 0.65 * t
        scatter.set_offsets(data.xy[:k_cur] if k_cur else np.empty((0, 2)))
        scatter.set_sizes(sizes)
        scatter.set_facecolor(colors if k_cur else "none")

        s = calculate_statistics(data, year, t)
        texts["year"].set_text(str(year))
        texts["total"].set_text(format_capacity(s["total"]))
        texts["renewable"].set_text(format_capacity(s["renewable"]))
        texts["state"].set_text(s["state"])
        texts["state_capacity"].set_text(format_capacity(s["state_capacity"]))
        return []

    return FuncAnimation(fig, update, frames=timing.total_frames, blit=False,
                         repeat=False, cache_frame_data=False)


def configure_ffmpeg():
    path = shutil.which("ffmpeg")
    if not path:
        try:
            import imageio_ffmpeg
            path = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            path = None
    if not path:
        raise DataError("FFmpeg was not found. Install it (see README) or run: pip install imageio-ffmpeg")
    matplotlib.rcParams["animation.ffmpeg_path"] = path
    return path


def export_video(anim, timing: Timing, output_path, progress=None, cancel_event=None):
    configure_ffmpeg()
    writer = FFMpegWriter(fps=timing.fps, codec="libx264",
                          extra_args=["-pix_fmt", "yuv420p", "-crf", "18", "-preset", "medium",
                                      "-movflags", "+faststart"])

    def callback(i, n):
        if cancel_event is not None and cancel_event.is_set():
            raise RenderCancelled()
        if progress:
            progress(i + 1, n)

    anim.save(str(output_path), writer=writer, dpi=DPI, progress_callback=callback)


def render_video(df, states, start_year, end_year, duration, output_path,
                 progress=None, cancel_event=None, log=print):
    """Full pipeline for one video. Returns the output path."""
    timing = compute_timing(start_year, end_year, duration)
    data = prepare_yearly_data(df, start_year, end_year)
    fig, scatter, texts = build_figure(states, data, timing)
    anim = create_animation(fig, scatter, texts, data, timing)
    try:
        export_video(anim, timing, output_path, progress, cancel_event)
    except RenderCancelled:
        Path(output_path).unlink(missing_ok=True)
        raise
    log("")
    log(f"Video created: {output_path}")
    log(f"  Video duration: {timing.total_frames / timing.fps:.2f} s")
    log(f"  Start year:     {start_year}")
    log(f"  End year:       {end_year}")
    log(f"  FPS:            {timing.fps}")
    log(f"  Resolution:     {VIDEO_WIDTH_PX} x {VIDEO_HEIGHT_PX}")
    log(f"  Frames:         {timing.total_frames}")
    return output_path


# =============================================================================
# 6. INTERFACE
# =============================================================================

def build_gui(args):
    import tkinter as tk
    from tkinter import filedialog, messagebox, scrolledtext, ttk

    root = tk.Tk()
    root.title("EIA-860 Generator Timelapse")
    root.minsize(760, 720)
    msgs: queue.Queue = queue.Queue()
    state = {"df": None, "states": None, "years": [], "busy": False, "cancel": threading.Event()}

    gen_var = tk.StringVar(value=args.generator or "")
    plant_var = tk.StringVar(value=args.plant or "")
    out_var = tk.StringVar(value=str(Path(args.output or OUTPUT_FILENAME).resolve()))
    start_var, end_var = tk.StringVar(), tk.StringVar()
    dur_var = tk.IntVar(value=args.duration or 30)
    info_vars = {k: tk.StringVar(value="-") for k in ("years", "count", "duration", "per_year", "frames")}
    progress_text = tk.StringVar(value="")

    pad = dict(padx=10, pady=4)
    main = ttk.Frame(root, padding=12)
    main.pack(fill="both", expand=True)
    main.columnconfigure(1, weight=1)

    def browse(var, title, save=False):
        if save:
            p = filedialog.asksaveasfilename(title=title, defaultextension=".mp4",
                                             filetypes=[("MP4 video", "*.mp4")], initialfile=Path(var.get()).name)
        else:
            p = filedialog.askopenfilename(title=title, filetypes=[("EIA-860 files", "*.xlsx *.xlsm *.csv"),
                                                                   ("All files", "*.*")])
        if p:
            var.set(p)

    # -- files
    files = ttk.LabelFrame(main, text="1. EIA-860 data")
    files.pack(fill="x", **pad)
    files.columnconfigure(1, weight=1)
    ttk.Label(files, text="Generator file:").grid(row=0, column=0, sticky="w", **pad)
    ttk.Entry(files, textvariable=gen_var).grid(row=0, column=1, sticky="ew", **pad)
    ttk.Button(files, text="Browse...", command=lambda: browse(gen_var, "Generator file")).grid(row=0, column=2, **pad)
    ttk.Label(files, text="Plant file:").grid(row=1, column=0, sticky="w", **pad)
    ttk.Entry(files, textvariable=plant_var).grid(row=1, column=1, sticky="ew", **pad)
    ttk.Button(files, text="Browse...", command=lambda: browse(plant_var, "Plant file")).grid(row=1, column=2, **pad)
    ttk.Label(files, text="Leave the plant file empty if the Plant sheet is in the same workbook.",
              foreground="#666").grid(row=2, column=1, sticky="w", padx=10)
    load_btn = ttk.Button(files, text="Load data")
    load_btn.grid(row=3, column=1, sticky="w", **pad)

    # -- controls
    ctl = ttk.LabelFrame(main, text="2. Time controls")
    ctl.pack(fill="x", **pad)
    ctl.columnconfigure(1, weight=1)
    ttk.Label(ctl, text="Start year:").grid(row=0, column=0, sticky="w", **pad)
    start_cb = ttk.Combobox(ctl, textvariable=start_var, state="disabled", width=10)
    start_cb.grid(row=0, column=1, sticky="w", **pad)
    ttk.Label(ctl, text="End year:").grid(row=1, column=0, sticky="w", **pad)
    end_cb = ttk.Combobox(ctl, textvariable=end_var, state="disabled", width=10)
    end_cb.grid(row=1, column=1, sticky="w", **pad)
    ttk.Label(ctl, text="Video length:").grid(row=2, column=0, sticky="w", **pad)
    slide_box = ttk.Frame(ctl)
    slide_box.grid(row=2, column=1, sticky="w", **pad)
    tk.Scale(slide_box, from_=MIN_SECONDS, to=MAX_SECONDS, orient="horizontal", resolution=1,
             variable=dur_var, showvalue=True, length=340).pack(side="left")
    ttk.Label(slide_box, text="seconds").pack(side="left", padx=6, anchor="s")

    box = ttk.Frame(ctl)
    box.grid(row=3, column=0, columnspan=3, sticky="w", padx=10, pady=(6, 8))
    for r, (label, key) in enumerate([("Years:", "years"), ("Number of years:", "count"),
                                      ("Video duration:", "duration"), ("Time per year:", "per_year"),
                                      ("Frames:", "frames")]):
        ttk.Label(box, text=label, width=18).grid(row=r, column=0, sticky="w")
        ttk.Label(box, textvariable=info_vars[key], font=("TkDefaultFont", 10, "bold")).grid(row=r, column=1, sticky="w")

    # -- output + generate
    outf = ttk.LabelFrame(main, text="3. Output")
    outf.pack(fill="x", **pad)
    outf.columnconfigure(0, weight=1)
    ttk.Entry(outf, textvariable=out_var).grid(row=0, column=0, sticky="ew", **pad)
    ttk.Button(outf, text="Save as...", command=lambda: browse(out_var, "Save video", save=True)).grid(row=0, column=1, **pad)
    btns = ttk.Frame(outf)
    btns.grid(row=1, column=0, sticky="w", padx=10, pady=6)
    gen_btn = ttk.Button(btns, text="Generate Video", state="disabled")
    gen_btn.pack(side="left")
    cancel_btn = ttk.Button(btns, text="Cancel", state="disabled",
                            command=lambda: state["cancel"].set())
    cancel_btn.pack(side="left", padx=8)
    bar = ttk.Progressbar(outf, mode="determinate", maximum=100)
    bar.grid(row=2, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 2))
    ttk.Label(outf, textvariable=progress_text).grid(row=3, column=0, sticky="w", padx=10, pady=(0, 6))

    # -- log
    logbox = scrolledtext.ScrolledText(main, height=14, font=("Consolas", 9), state="disabled")
    logbox.pack(fill="both", expand=True, **pad)

    def log(text):
        msgs.put(("log", text))

    def write_log(text):
        logbox.configure(state="normal")
        logbox.insert("end", text + "\n")
        logbox.see("end")
        logbox.configure(state="disabled")

    def current_selection():
        try:
            return int(start_var.get()), int(end_var.get())
        except ValueError:
            return None, None

    def refresh_info(*_):
        s, e = current_selection()
        d = dur_var.get()
        if s is None or e is None or e < s:
            for v in info_vars.values():
                v.set("-")
            if s is not None and e is not None:
                info_vars["years"].set("Start year is after end year")
            return
        t = compute_timing(s, e, d)
        info_vars["years"].set(f"{s}\u2013{e}")
        info_vars["count"].set(str(t.number_of_years))
        info_vars["duration"].set(f"{d} seconds")
        info_vars["per_year"].set(f"{t.seconds_per_year:.3f} seconds")
        info_vars["frames"].set(f"{t.total_frames} at {t.fps} FPS")

    for v in (start_var, end_var, dur_var):
        v.trace_add("write", refresh_info)

    def set_busy(busy):
        state["busy"] = busy
        ready = state["df"] is not None
        load_btn.configure(state="disabled" if busy else "normal")
        gen_btn.configure(state="normal" if (ready and not busy) else "disabled")
        cancel_btn.configure(state="normal" if busy and state.get("rendering") else "disabled")
        combo_state = "readonly" if (ready and not busy) else "disabled"
        start_cb.configure(state=combo_state)
        end_cb.configure(state=combo_state)

    # -- actions
    def do_load():
        gen_path, plant_path = gen_var.get().strip(), plant_var.get().strip() or None
        state["rendering"] = False
        set_busy(True)
        progress_text.set("Loading data...")

        def work():
            try:
                gen, plant = load_data(gen_path, plant_path, log)
                df = clean_data(gen, plant, log)
                st = state["states"] or load_states(log)
                msgs.put(("loaded", df, st))
            except Exception as exc:
                msgs.put(("error", str(exc)))
        threading.Thread(target=work, daemon=True).start()

    def on_loaded(df, st):
        state["df"], state["states"] = df, st
        years = sorted(df["year"].unique().tolist())
        state["years"] = years
        labels = [str(y) for y in years]
        start_cb.configure(values=labels)
        end_cb.configure(values=labels)
        default_start = next((y for y in years if y >= DEFAULT_START_YEAR), years[0])
        start_var.set(str(args.start if args.start in years else default_start))
        end_var.set(str(args.end if args.end in years else years[-1]))
        progress_text.set("Data loaded. Pick your years and video length, then click Generate Video.")
        set_busy(False)
        refresh_info()

    def do_generate():
        s, e = current_selection()
        d = dur_var.get()
        err = validate_selection(s, e, d, state["years"])
        if err:
            messagebox.showerror("Check your selection", err)
            return
        out = out_var.get().strip()
        if not out:
            messagebox.showerror("Output", "Choose where to save the video.")
            return
        state["cancel"].clear()
        state["rendering"] = True
        set_busy(True)
        bar["value"] = 0
        progress_text.set("Generating video...")

        def work():
            try:
                render_video(state["df"], state["states"], s, e, d, out,
                             progress=lambda i, n: msgs.put(("progress", i, n)),
                             cancel_event=state["cancel"], log=log)
                msgs.put(("done", out))
            except RenderCancelled:
                msgs.put(("cancelled",))
            except Exception as exc:
                msgs.put(("error", str(exc)))
        threading.Thread(target=work, daemon=True).start()

    def poll():
        try:
            while True:
                m = msgs.get_nowait()
                kind = m[0]
                if kind == "log":
                    write_log(m[1])
                elif kind == "loaded":
                    on_loaded(m[1], m[2])
                elif kind == "progress":
                    i, n = m[1], m[2]
                    bar["value"] = 100 * i / n
                    progress_text.set(f"Generating video...   Frame {i} / {n}   {100 * i // n}%")
                elif kind == "done":
                    bar["value"] = 100
                    progress_text.set(f"Video created: {m[1]}")
                    state["rendering"] = False
                    set_busy(False)
                    messagebox.showinfo("Done", f"Video created:\n{m[1]}")
                elif kind == "cancelled":
                    progress_text.set("Cancelled.")
                    state["rendering"] = False
                    set_busy(False)
                elif kind == "error":
                    progress_text.set("Something went wrong. See the log.")
                    write_log("ERROR: " + m[1])
                    state["rendering"] = False
                    set_busy(False)
                    messagebox.showerror("Error", m[1])
        except queue.Empty:
            pass
        root.after(100, poll)

    load_btn.configure(command=do_load)
    gen_btn.configure(command=do_generate)
    refresh_info()
    poll()
    return root


# =============================================================================
# 7. ENTRY POINT
# =============================================================================

def run_headless(args):
    gen, plant = load_data(args.generator, args.plant)
    df = clean_data(gen, plant)
    years = sorted(df["year"].unique().tolist())
    start = args.start if args.start is not None else years[0]
    end = args.end if args.end is not None else years[-1]
    err = validate_selection(start, end, args.duration, years)
    if err:
        raise DataError(err)
    states = load_states()

    def progress(i, n):
        sys.stdout.write(f"\rGenerating video... Frame {i} / {n}   {100 * i // n}%")
        sys.stdout.flush()

    render_video(df, states, start, end, args.duration, Path(args.output).resolve(), progress=progress)


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="EIA-860 generator buildout timelapse")
    p.add_argument("--generator", help="EIA-860 generator Excel/CSV file")
    p.add_argument("--plant", help="EIA-860 plant Excel/CSV file (optional if in same workbook)")
    p.add_argument("--start", type=int)
    p.add_argument("--end", type=int)
    p.add_argument("--duration", type=int, default=30, help=f"seconds, {MIN_SECONDS}-{MAX_SECONDS}")
    p.add_argument("--output", default=OUTPUT_FILENAME)
    p.add_argument("--headless", action="store_true", help="skip the window and render immediately")
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    if args.headless:
        try:
            run_headless(args)
        except DataError as exc:
            sys.exit(f"Error: {exc}")
        return
    root = build_gui(args)
    root.mainloop()


if __name__ == "__main__":
    main()
#!/usr/bin/env python3
"""
ENTROPY - Transformer Thermal Load Shedding Simulator (Texas Heat Wave)
=======================================================================

A simulation (works standalone; can OPTIONALLY mirror the LEDs to a real
ESP32 over serial) of the
thermal load-shedding logic used by the ENTROPY transformer monitor.

Run on Windows (or macOS / Linux):

    python entropy_thermal_load_shedding_sim.py

Requirements: Python 3.8+ with Tkinter (included with the python.org
Windows installer). No third-party packages.

How the simulation works
------------------------
* A 10 kVA pole-mount distribution transformer serves a cluster of homes.
* You add / remove household loads (W or kW). Total load -> per-unit load K.
* A simplified IEEE C57.91-style thermal model computes the winding
  HOT-SPOT temperature:
      top-oil rise  : first-order lag toward an "ultimate" value that grows
                      with K^2 (copper I^2R losses)  -> thermal inertia
      hot-spot gradient: grows with K^1.6
      hot-spot      = ambient + top-oil rise + gradient
* Three shedding stages (same logic as the ESP32 firmware):
      Stage 1 @ 110 C -> Load 1 OFF  (Green  LED, GPIO26)
      Stage 2 @ 120 C -> Load 2 OFF  (Yellow LED, GPIO27)
      Stage 3 @ 130 C -> Load 3 OFF  (Red    LED, GPIO32)
* Real transformers heat over hours, so the clock is accelerated
  (slider: simulated minutes per real second).

File layout
-----------
  1. CONFIG / CONSTANTS     - ratings, thresholds, GPIO map, colors
  2. HELPERS                - color mixing, formatting
  3. ThermalModel           - physics + shedding logic (no GUI code)
  4. App (Tkinter GUI)      - layout, drawing, captions, demo script
"""

import math
import time
import tkinter as tk
from dataclasses import dataclass
from tkinter import ttk, messagebox

try:                                   # optional: only needed for hardware mirror
    import serial
    from serial.tools import list_ports
except ImportError:                    # simulation still works without pyserial
    serial = None
    list_ports = None

# =============================================================================
# 1. CONFIG / CONSTANTS
# =============================================================================

# --- Transformer ---------------------------------------------------------
RATED_KVA = 10.0            # nameplate rating
POWER_FACTOR = 0.95         # typical residential mix
RATED_KW = RATED_KVA * POWER_FACTOR

# --- Simplified thermal model (IEEE C57.91 flavored) ---------------------
TOP_OIL_RISE_RATED = 55.0   # C, top-oil rise at rated load
HOTSPOT_GRADIENT_RATED = 25.0  # C, winding hot-spot over top-oil at rated load
LOSS_RATIO_R = 5.0          # load losses / no-load losses at rated load
OIL_EXPONENT_N = 0.8
GRADIENT_EXPONENT_M = 1.6
OIL_TAU_MIN = 60.0          # top-oil time constant (simulated minutes)

# --- Shedding ------------------------------------------------------------
STAGE_TEMPS = {1: 110.0, 2: 120.0, 3: 130.0}   # hot-spot trip temps (C)
STAGE_GAP_S = 1.6           # real seconds between stages (easy to follow)
RESTORE_MARGIN_C = 10.0     # must cool this far below a stage to restore it
RAMP_PER_S = 0.45           # load level change per real second (smooth ramp)

# --- ENTROPY LED assignments --------------------------------------------
LED_INFO = {
    1: dict(name="LOAD 1", color="GREEN",  gpio=26, hex="#22c55e",
            desc="low-priority loads"),
    2: dict(name="LOAD 2", color="YELLOW", gpio=27, hex="#facc15",
            desc="comfort / convenience loads"),
    3: dict(name="LOAD 3", color="RED",    gpio=32, hex="#ef4444",
            desc="heavy cooling (A/C) loads"),
}

# --- Household load catalog: (name, watts, group) ------------------------
# group 0 = essential (never shed), 1..3 = shed stage that controls it
CATALOG = [
    ("Refrigerator & lights", 500, 0),
    ("Pool pump", 1500, 1),
    ("Electric clothes dryer", 5000, 1),
    ("EV charger (Level 2)", 7200, 1),
    ("Microwave oven", 1100, 2),
    ("Electric oven / range", 3000, 2),
    ("Electric water heater", 4500, 2),
    ("Central A/C - 3-ton", 3500, 3),
    ("Central A/C - 4-ton", 4500, 3),
]

# Loads present when the app opens / resets (all three groups populated)
INITIAL_LOADS = ["Refrigerator & lights", "Pool pump", "Microwave oven",
                 "Central A/C - 3-ton"]

AMBIENT_DEFAULT_C = 40.0     # ~104 F Texas heat-wave afternoon
AMBIENT_MIN_C, AMBIENT_MAX_C = 25.0, 46.0
SPEED_DEFAULT = 20           # simulated minutes per real second
SIM_START_MINUTES = 14 * 60  # 2:00 PM

# Scripted "Heat Wave Demo": (real seconds, action, argument)
DEMO_STEPS = [
    (0.0, "amb", 42.0),                      # heat wave builds
    (3.0, "add", "Electric clothes dryer"),   # Load 1 group -> Stage 1
    (11.0, "add", "Electric water heater"),   # Load 2 group
    (14.0, "add", "Electric oven / range"),   # -> Stage 2
    (22.0, "amb", 44.0),                      # record afternoon heat
    (23.0, "add", "Central A/C - 4-ton"),     # Load 3 group
    (26.0, "add", "Central A/C - 3-ton"),     # -> Stage 3
]

# --- GUI palette ---------------------------------------------------------
BG = "#0b1220"
HEADER = "#111c33"
CARD = "#16213a"
CARD2 = "#0f1a30"
BORDER = "#26365a"
TEXT = "#f1f5f9"
MUTED = "#94a3b8"
ACCENT = "#38bdf8"
ORANGE = "#fb923c"
GOOD = "#22c55e"
WARN = "#f59e0b"
DANGER = "#ef4444"
FONT = "Segoe UI"
MONO = "Consolas"
TICK_MS = 50

# --- Optional ESP32 serial link (same protocol as the LED control panel) ---
COM_PORT = "COM7"      # change to the port shown in Windows Device Manager
BAUD_RATE = 115200     # commands sent: "1 on", "2 off", "3 on", "all on", "all off"

LEVEL_COLORS = {"info": ACCENT, "good": GOOD, "warn": WARN, "danger": DANGER}

# Gauge / bar ranges
BAR_MAX_PCT = 250.0
T_MIN, T_MAX = 40.0, 150.0


# =============================================================================
# 2. HELPERS
# =============================================================================

def mix(c1, c2, t):
    """Blend two '#rrggbb' colors (t=0 -> c1, t=1 -> c2)."""
    t = max(0.0, min(1.0, t))
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def fmt_power(w):
    if w >= 1000:
        return f"{w / 1000:.2f}".rstrip("0").rstrip(".") + " kW"
    return f"{w:.0f} W"


def c_to_f(c):
    return c * 9 / 5 + 32


def clock_text(minutes):
    m = int(minutes) % (24 * 60)
    h, mm = divmod(m, 60)
    suffix = "AM" if h < 12 else "PM"
    h12 = h % 12 or 12
    return f"{h12}:{mm:02d} {suffix}"


def aging_factor(hotspot_c):
    """IEEE C57.91 insulation aging acceleration factor (110 C reference)."""
    return math.exp(15000 / 383 - 15000 / (hotspot_c + 273))


def fmt_aging(v):
    if v >= 100:
        return f"{v:.0f}x"
    return f"{v:.2f}x" if v < 1 else f"{v:.1f}x"


def group_label(g):
    return "Essential" if g == 0 else f"Load {g}"


# =============================================================================
# 3. THERMAL MODEL (no GUI code - can be tested on its own)
# =============================================================================

@dataclass
class Load:
    uid: int
    name: str
    watts: float
    group: int          # 0 essential, 1..3 shed stage
    level: float = 0.0  # actual power fraction 0..1 (ramps smoothly)


class ThermalModel:
    def __init__(self):
        self.loads = []
        self._uid = 0
        self.shed = {1: False, 2: False, 3: False}
        self.ambient = AMBIENT_DEFAULT_C
        self.top_oil = 0.0
        self.hotspot = 0.0
        self.prev_hotspot = 0.0
        self.last_event_t = -999.0
        self.reset()

    # ---- load management ------------------------------------------------
    def reset(self):
        self.loads.clear()
        self._uid = 0
        self.shed = {1: False, 2: False, 3: False}
        self.last_event_t = -999.0
        self.ambient = AMBIENT_DEFAULT_C
        by_name = {n: (w, g) for n, w, g in CATALOG}
        for name in INITIAL_LOADS:
            w, g = by_name[name]
            self.add_load(name, w, g, snap=True)
        self.settle()

    def add_load(self, name, watts, group, snap=False):
        self._uid += 1
        ld = Load(self._uid, name, float(watts), group, 1.0 if snap else 0.0)
        self.loads.append(ld)
        return ld

    def remove_load(self, uid):
        for ld in self.loads:
            if ld.uid == uid:
                self.loads.remove(ld)
                return ld
        return None

    def is_shed(self, group):
        return group in self.shed and self.shed[group]

    # ---- power numbers --------------------------------------------------
    def actual_w(self):
        return sum(l.watts * l.level for l in self.loads)

    def target_w(self):
        """What the load will settle at (ignores ramping)."""
        return sum(l.watts for l in self.loads if not self.is_shed(l.group))

    def group_actual_w(self, g):
        return sum(l.watts * l.level for l in self.loads if l.group == g)

    def group_installed_w(self, g):
        return sum(l.watts for l in self.loads if l.group == g)

    @staticmethod
    def k_ratio(watts):
        return (watts / 1000.0 / POWER_FACTOR) / RATED_KVA

    @staticmethod
    def pct(watts):
        return watts / 1000.0 / RATED_KW * 100.0

    # ---- thermal physics ------------------------------------------------
    def ultimate(self, watts, ambient=None):
        """Steady-state (top_oil_rise, hotspot) for a given load in watts."""
        amb = self.ambient if ambient is None else ambient
        k = max(self.k_ratio(watts), 0.0)
        r = LOSS_RATIO_R
        oil = TOP_OIL_RISE_RATED * ((k * k * r + 1) / (r + 1)) ** OIL_EXPONENT_N
        grad = HOTSPOT_GRADIENT_RATED * k ** GRADIENT_EXPONENT_M
        return oil, amb + oil + grad

    def _gradient(self, watts):
        k = max(self.k_ratio(watts), 0.0)
        return HOTSPOT_GRADIENT_RATED * k ** GRADIENT_EXPONENT_M

    def settle(self):
        """Jump straight to steady state (used before the sim is started)."""
        w = self.actual_w()
        self.top_oil, self.hotspot = self.ultimate(w)
        self.prev_hotspot = self.hotspot

    def step_loads(self, dt):
        for ld in self.loads:
            target = 0.0 if self.is_shed(ld.group) else 1.0
            if ld.level < target:
                ld.level = min(target, ld.level + RAMP_PER_S * dt)
            elif ld.level > target:
                ld.level = max(target, ld.level - RAMP_PER_S * dt)

    def step_thermal(self, dt_sim_min):
        w = self.actual_w()
        oil_ult, _ = self.ultimate(w)
        alpha = 1 - math.exp(-dt_sim_min / OIL_TAU_MIN)
        self.top_oil += (oil_ult - self.top_oil) * alpha
        self.prev_hotspot = self.hotspot
        self.hotspot = self.ambient + self.top_oil + self._gradient(w)

    # ---- protection logic ----------------------------------------------
    def check_shedding(self, now):
        if now - self.last_event_t < STAGE_GAP_S:
            return None
        for g in (1, 2, 3):
            if not self.shed[g]:
                if self.hotspot >= STAGE_TEMPS[g]:
                    kw = self.group_installed_w(g) / 1000.0
                    self.shed[g] = True
                    self.last_event_t = now
                    return ("shed", g, kw)
                return None
        return None

    def check_restore(self, now):
        """Auto-restore the most recently shed stage once safely cooled."""
        if now - self.last_event_t < STAGE_GAP_S * 2:
            return None
        for g in (3, 2, 1):
            if self.shed[g]:
                if self.hotspot > STAGE_TEMPS[g] - RESTORE_MARGIN_C:
                    return None
                future_w = self.target_w() + self.group_installed_w(g)
                _, predicted = self.ultimate(future_w)
                if predicted > STAGE_TEMPS[g] - 3.0:
                    return None  # would just trip again
                self.shed[g] = False
                self.last_event_t = now
                return ("restore", g, self.group_installed_w(g) / 1000.0)
        return None

    def restore_all(self, now):
        stages = [g for g in (3, 2, 1) if self.shed[g]]
        for g in stages:
            self.shed[g] = False
        self.last_event_t = now
        return stages


# =============================================================================
# 3b. OPTIONAL ESP32 SERIAL LINK
# =============================================================================

class HardwareLink:
    """Thin wrapper around pyserial. Does nothing unless connected."""

    def __init__(self):
        self.ser = None
        self.ready = False

    @property
    def connected(self):
        return self.ser is not None and self.ser.is_open and self.ready

    def connect(self, port):
        if serial is None:
            raise RuntimeError("pyserial is not installed.\nRun:  pip install pyserial")
        self.ser = serial.Serial(port, BAUD_RATE, timeout=0.2, write_timeout=1)
        self.ready = False

    def finish(self):
        self.ser.reset_input_buffer()
        self.ready = True

    def send(self, cmd):
        if not self.connected:
            return False
        try:
            self.ser.write((cmd + "\n").encode("utf-8"))
            return True
        except Exception:
            return False

    def close(self, all_off=True):
        if self.ser is not None:
            try:
                if all_off and self.ser.is_open and self.ready:
                    self.ser.write(b"all off\n")
                    time.sleep(0.1)
                self.ser.close()
            except Exception:
                pass
        self.ser = None
        self.ready = False


# =============================================================================
# 4. GUI
# =============================================================================

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("ENTROPY - Transformer Thermal Load Shedding Simulator")
        self.configure(bg=BG)
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w, h = min(1500, sw - 40), min(900, sh - 90)
        self.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 2 - 20)}")
        self.minsize(1180, 680)

        self.model = ThermalModel()
        self.hw = HardwareLink()
        self.running = False
        self.started = False
        self.sim_minutes = SIM_START_MINUTES
        self.led_level = {1: 1.0, 2: 1.0, 3: 1.0}
        self.disp_temp = self.model.hotspot
        self.peak_temp = self.model.hotspot
        self.demo_queue = []
        self.demo_t = 0.0
        self.amb_target = None

        # event-flag state machine for captions
        self.flag_warm = False
        self.flag_over = False
        self.flag_cooling = False
        self.flag_normal = False

        self._setup_style()
        self._build_ui()
        self.reset(first=True)

        self._last = time.perf_counter()
        self.after(TICK_MS, self._tick)
        self.protocol("WM_DELETE_WINDOW", self.close_app)
        self.after(800, lambda: self._hw_toggle(auto=True))   # auto-connect COM7

    # ------------------------------------------------------------------
    # Styling helpers
    # ------------------------------------------------------------------
    def _setup_style(self):
        s = ttk.Style(self)
        try:
            s.theme_use("clam")
        except tk.TclError:
            pass
        s.configure("Treeview", background=CARD2, fieldbackground=CARD2,
                    foreground=TEXT, rowheight=28, font=(FONT, 11),
                    borderwidth=0)
        s.configure("Treeview.Heading", background=BORDER, foreground=TEXT,
                    font=(FONT, 11, "bold"), relief="flat")
        s.map("Treeview", background=[("selected", "#1d4ed8")],
              foreground=[("selected", "white")])
        s.configure("TCombobox", fieldbackground=CARD2, background=BORDER,
                    foreground=TEXT, arrowcolor=TEXT, bordercolor=BORDER,
                    lightcolor=BORDER, darkcolor=BORDER, padding=6)
        s.map("TCombobox", fieldbackground=[("readonly", CARD2)],
              foreground=[("readonly", TEXT)],
              selectbackground=[("readonly", CARD2)],
              selectforeground=[("readonly", TEXT)])
        s.configure("Vertical.TScrollbar", background=BORDER, troughcolor=CARD2,
                    bordercolor=CARD2, arrowcolor=TEXT)
        self.option_add("*TCombobox*Listbox.background", CARD2)
        self.option_add("*TCombobox*Listbox.foreground", TEXT)
        self.option_add("*TCombobox*Listbox.selectBackground", "#1d4ed8")
        self.option_add("*TCombobox*Listbox.font", (FONT, 12))

    def _card(self, parent, title):
        f = tk.Frame(parent, bg=CARD, highlightbackground=BORDER,
                     highlightthickness=1)
        if title:
            tk.Label(f, text=title, bg=CARD, fg=MUTED,
                     font=(FONT, 11, "bold")).pack(anchor="w", padx=14, pady=(10, 2))
        return f

    def _button(self, parent, text, cmd, bg, fg="white", size=13, pady=8, padx=14):
        b = tk.Button(parent, text=text, command=cmd, bg=bg, fg=fg,
                      activebackground=mix(bg, "#ffffff", 0.25),
                      activeforeground=fg, relief="flat", bd=0,
                      cursor="hand2", font=(FONT, size, "bold"),
                      padx=padx, pady=pady)
        b.bind("<Enter>", lambda e: b.config(bg=mix(bg, "#ffffff", 0.15)))
        b.bind("<Leave>", lambda e: b.config(bg=bg))
        return b

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------
    def _build_ui(self):
        self.columnconfigure(0, weight=5, uniform="cols")
        self.columnconfigure(1, weight=9, uniform="cols")
        self.columnconfigure(2, weight=6, uniform="cols")
        self.rowconfigure(1, weight=1)

        # ---- header ----
        hdr = tk.Frame(self, bg=HEADER)
        hdr.grid(row=0, column=0, columnspan=3, sticky="ew")
        tk.Label(hdr, text="\u26a1 ENTROPY", bg=HEADER, fg=ACCENT,
                 font=(FONT, 24, "bold")).pack(side="left", padx=(18, 8), pady=10)
        tk.Label(hdr, text="Transformer Thermal Load Shedding  \u2022  Texas Heat Wave",
                 bg=HEADER, fg=TEXT, font=(FONT, 17)).pack(side="left", pady=10)
        self.lbl_clock = tk.Label(hdr, text="", bg=HEADER, fg=ORANGE,
                                  font=(FONT, 18, "bold"))
        self.lbl_clock.pack(side="right", padx=18)
        self.lbl_mode = tk.Label(hdr, text="", bg=HEADER, fg=MUTED,
                                 font=(FONT, 12, "bold"))
        self.lbl_mode.pack(side="right", padx=10)
        self.btn_hw = self._button(hdr, "Reconnect", self._hw_toggle, "#7c3aed",
                                   size=11, pady=3, padx=10)
        self.btn_hw.pack(side="right", padx=(0, 6))
        self.lbl_hw = tk.Label(hdr, text=f"ESP32 {COM_PORT}: connecting...", bg=HEADER,
                               fg=MUTED, font=(FONT, 11))
        self.lbl_hw.pack(side="right", padx=6)

        self._build_left()
        self._build_center()
        self._build_right()

    # ---- left: add / list loads ----
    def _build_left(self):
        left = tk.Frame(self, bg=BG)
        left.grid(row=1, column=0, sticky="nsew", padx=(12, 6), pady=12)
        left.rowconfigure(1, weight=1)
        left.columnconfigure(0, weight=1)

        # catalog card
        c1 = self._card(left, "ADD A HOUSEHOLD LOAD")
        c1.grid(row=0, column=0, sticky="ew")
        self.catalog_values = []
        for n, w, g in CATALOG:
            self.catalog_values.append(f"{n}  \u2022  {fmt_power(w)}  \u2022  {group_label(g)}")
        self.cb_catalog = ttk.Combobox(c1, values=self.catalog_values,
                                       state="readonly", font=(FONT, 12))
        self.cb_catalog.current(3)
        self.cb_catalog.pack(fill="x", padx=14, pady=(4, 6))
        self._button(c1, "\uff0b  Add to transformer", self.add_from_catalog,
                     "#16a34a").pack(fill="x", padx=14, pady=(0, 10))

        # list card
        c3 = self._card(left, "LOADS ON THIS TRANSFORMER")
        c3.grid(row=1, column=0, sticky="nsew", pady=(10, 0))
        c3.rowconfigure(1, weight=1)
        c3.columnconfigure(0, weight=1)
        # place title in grid-friendly way
        for w_ in c3.pack_slaves():
            w_.pack_forget()
        tk.Label(c3, text="LOADS ON THIS TRANSFORMER", bg=CARD, fg=MUTED,
                 font=(FONT, 11, "bold")).grid(row=0, column=0, columnspan=2,
                                                sticky="w", padx=14, pady=(10, 2))
        cols = ("name", "power", "grp", "status")
        self.tree = ttk.Treeview(c3, columns=cols, show="headings",
                                 selectmode="extended", height=8)
        for cid, txt, wd, anc in (("name", "Load", 120, "w"), ("power", "Power", 62, "e"),
                                  ("grp", "Group", 60, "center"),
                                  ("status", "Status", 52, "center")):
            self.tree.heading(cid, text=txt)
            self.tree.column(cid, width=wd, anchor=anc, stretch=(cid == "name"))
        for g, info in LED_INFO.items():
            self.tree.tag_configure(f"g{g}", foreground=mix(info["hex"], "#ffffff", 0.25))
        self.tree.tag_configure("g0", foreground=TEXT)
        self.tree.tag_configure("shed", foreground="#64748b")
        sb = ttk.Scrollbar(c3, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.grid(row=1, column=0, sticky="nsew", padx=(14, 0), pady=4)
        sb.grid(row=1, column=1, sticky="ns", padx=(0, 10), pady=4)
        self.tree.bind("<Delete>", lambda e: self.remove_selected())
        bf = tk.Frame(c3, bg=CARD)
        bf.grid(row=2, column=0, columnspan=2, sticky="ew", padx=14, pady=(4, 12))
        self._button(bf, "\u2212  Remove selected", self.remove_selected,
                     "#dc2626", size=12, pady=6).pack(side="left", expand=True, fill="x")
        self._button(bf, "Clear all", self.clear_all, "#475569",
                     size=12, pady=6).pack(side="left", padx=(8, 0))

    # ---- center: gauges + controls ----
    def _build_center(self):
        mid = tk.Frame(self, bg=BG)
        mid.grid(row=1, column=1, sticky="nsew", padx=6, pady=12)
        mid.columnconfigure(0, weight=1)
        mid.rowconfigure(0, weight=1)
        mid.rowconfigure(1, weight=1)

        # --- load card ---
        lc = self._card(mid, "TRANSFORMER LOAD")
        lc.grid(row=0, column=0, sticky="nsew", pady=(0, 10))
        top = tk.Frame(lc, bg=CARD)
        top.pack(fill="x", padx=14)
        self.lbl_load = tk.Label(top, text="0 kW", bg=CARD, fg=TEXT,
                                 font=(FONT, 40, "bold"))
        self.lbl_load.pack(side="left")
        rt = tk.Frame(top, bg=CARD)
        rt.pack(side="right")
        self.lbl_load_chip = tk.Label(rt, text="NORMAL", bg=GOOD, fg="#04210f",
                                      font=(FONT, 15, "bold"), padx=14, pady=4)
        self.lbl_load_chip.pack(anchor="e")
        self.lbl_load_sub = tk.Label(rt, text="", bg=CARD, fg=MUTED, font=(FONT, 13))
        self.lbl_load_sub.pack(anchor="e", pady=(4, 0))
        self.load_canvas = tk.Canvas(lc, height=112, bg=CARD, highlightthickness=0)
        self.load_canvas.pack(fill="both", expand=True, padx=14, pady=(2, 12))

        # --- temperature card ---
        tc = self._card(mid, "WINDING HOT-SPOT TEMPERATURE")
        tc.grid(row=1, column=0, sticky="nsew", pady=(0, 10))
        top = tk.Frame(tc, bg=CARD)
        top.pack(fill="x", padx=14)
        self.lbl_temp = tk.Label(top, text="0 \u00b0C", bg=CARD, fg=TEXT,
                                 font=(FONT, 40, "bold"))
        self.lbl_temp.pack(side="left")
        self.lbl_tempF = tk.Label(top, text="", bg=CARD, fg=MUTED, font=(FONT, 20))
        self.lbl_tempF.pack(side="left", padx=(12, 0), pady=(16, 0))
        rt = tk.Frame(top, bg=CARD)
        rt.pack(side="right")
        self.lbl_temp_chip = tk.Label(rt, text="NORMAL", bg=GOOD, fg="#04210f",
                                      font=(FONT, 15, "bold"), padx=14, pady=4)
        self.lbl_temp_chip.pack(anchor="e")
        self.lbl_aging = tk.Label(rt, text="", bg=CARD, fg=MUTED, font=(FONT, 13))
        self.lbl_aging.pack(anchor="e", pady=(4, 0))
        self.temp_canvas = tk.Canvas(tc, height=120, bg=CARD, highlightthickness=0)
        self.temp_canvas.pack(fill="both", expand=True, padx=14, pady=(2, 12))

        # --- controls card ---
        cc = self._card(mid, "SIMULATION CONTROLS")
        cc.grid(row=2, column=0, sticky="ew")
        mid.rowconfigure(2, weight=0)

        self.amb_var = tk.DoubleVar(value=AMBIENT_DEFAULT_C)
        self.speed_var = tk.DoubleVar(value=SPEED_DEFAULT)
        r1 = tk.Frame(cc, bg=CARD)
        r1.pack(fill="x", padx=14, pady=(4, 2))
        self.lbl_amb = tk.Label(r1, text="", bg=CARD2, fg=ORANGE,
                                font=(FONT, 14, "bold"), padx=12, pady=6)
        self.lbl_amb.pack(side="left", expand=True, fill="x", padx=(0, 6))
        self.lbl_speed = tk.Label(r1, text="", bg=CARD2, fg=ACCENT,
                                  font=(FONT, 14, "bold"), padx=12, pady=6)
        self.lbl_speed.pack(side="left", expand=True, fill="x")

        r3 = tk.Frame(cc, bg=CARD)
        r3.pack(fill="x", padx=14, pady=(8, 4))
        self.btn_start = self._button(r3, "\u25b6  START", self.toggle_run, "#16a34a", size=14)
        self.btn_start.pack(side="left", expand=True, fill="x")
        self._button(r3, "\u26a1 Heat Wave Demo", self.start_demo, "#ea580c",
                     size=14).pack(side="left", expand=True, fill="x", padx=8)
        self._button(r3, "\u21ba Reset", self.reset, "#475569", size=14).pack(
            side="left", expand=True, fill="x")

        r4 = tk.Frame(cc, bg=CARD)
        r4.pack(fill="x", padx=14, pady=(2, 12))
        self._button(r4, "Restore shed loads", self.manual_restore, "#0369a1",
                     size=12, pady=6).pack(side="left")
        self.auto_restore = tk.BooleanVar(value=False)
        tk.Checkbutton(r4, text="Auto-restore after cooling", variable=self.auto_restore,
                       bg=CARD, fg=TEXT, selectcolor=CARD2, activebackground=CARD,
                       activeforeground=TEXT, font=(FONT, 12), cursor="hand2"
                       ).pack(side="left", padx=14)


    # ---- right: LEDs, caption, log ----
    def _build_right(self):
        right = tk.Frame(self, bg=BG)
        right.grid(row=1, column=2, sticky="nsew", padx=(6, 12), pady=12)
        right.columnconfigure(0, weight=1)
        right.rowconfigure(2, weight=1)

        # LED card
        lc = self._card(right, "ENTROPY LEDs  (simulated; mirrored to ESP32 if connected)")
        lc.grid(row=0, column=0, sticky="ew")
        row = tk.Frame(lc, bg=CARD)
        row.pack(fill="x", padx=8, pady=(2, 12))
        self.led_canvas, self.led_lbl_state, self.led_lbl_info = {}, {}, {}
        for i, g in enumerate((1, 2, 3)):
            info = LED_INFO[g]
            col = tk.Frame(row, bg=CARD)
            col.grid(row=0, column=i, sticky="nsew", padx=4)
            row.columnconfigure(i, weight=1, uniform="led")
            cv = tk.Canvas(col, width=96, height=96, bg=CARD, highlightthickness=0)
            cv.pack()
            self.led_canvas[g] = cv
            tk.Label(col, text=info["name"], bg=CARD, fg=info["hex"],
                     font=(FONT, 14, "bold")).pack()
            tk.Label(col, text=f"{info['color']} \u2022 GPIO{info['gpio']}", bg=CARD,
                     fg=TEXT, font=(FONT, 10, "bold")).pack()
            st = tk.Label(col, text="ON", bg=CARD, fg=info["hex"], font=(FONT, 14, "bold"))
            st.pack(pady=(2, 0))
            self.led_lbl_state[g] = st
            inf = tk.Label(col, text="", bg=CARD, fg=MUTED, font=(FONT, 10),
                           justify="center")
            inf.pack()
            self.led_lbl_info[g] = inf

        # caption banner
        self.banner = tk.Frame(right, bg=CARD, highlightbackground=ACCENT,
                               highlightthickness=3)
        self.banner.grid(row=1, column=0, sticky="ew", pady=10)
        self.lbl_head = tk.Label(self.banner, text="", bg=CARD, fg=ACCENT,
                                 font=(FONT, 16, "bold"), justify="left", anchor="w",
                                 wraplength=360)
        self.lbl_head.pack(fill="x", padx=14, pady=(10, 2))
        self.lbl_body = tk.Label(self.banner, text="", bg=CARD, fg=TEXT,
                                 font=(FONT, 13), justify="left", anchor="nw",
                                 wraplength=300, height=7)
        self.lbl_body.pack(fill="x", padx=14, pady=(0, 12))
        self.banner.bind("<Configure>", lambda e: (
            self.lbl_body.config(wraplength=max(200, e.width - 40)),
            self.lbl_head.config(wraplength=max(200, e.width - 40))))

        # log
        lg = self._card(right, "EVENT LOG")
        lg.grid(row=2, column=0, sticky="nsew")
        self.log = tk.Text(lg, height=6, width=10, bg=CARD2, fg=TEXT, font=(MONO, 11),
                           relief="flat", wrap="word", state="disabled",
                           padx=8, pady=6)
        self.log.pack(fill="both", expand=True, padx=14, pady=(2, 12))
        for lvl, colr in LEVEL_COLORS.items():
            self.log.tag_configure(lvl, foreground=colr)

    # ------------------------------------------------------------------
    # Captions & log
    # ------------------------------------------------------------------
    def say(self, headline, body, level="info", log=True):
        color = LEVEL_COLORS[level]
        self.banner.config(highlightbackground=color)
        self.lbl_head.config(text=headline, fg=color)
        self.lbl_body.config(text=body)
        if log:
            self.log.config(state="normal")
            self.log.insert("end", f"[{clock_text(self.sim_minutes)}] {headline}\n", level)
            self.log.see("end")
            self.log.config(state="disabled")

    def _status_text(self):
        m = self.model
        kw = m.target_w() / 1000
        return f"{kw:.1f} kW ({m.pct(m.target_w()):.0f}% of rating)"

    # ------------------------------------------------------------------
    # User actions
    # ------------------------------------------------------------------
    def add_from_catalog(self):
        idx = self.cb_catalog.current()
        if idx < 0:
            return
        name, watts, group = CATALOG[idx]
        self._add_load(name, watts, group)

    def _add_load(self, name, watts, group):
        m = self.model
        m.add_load(name, watts, group)
        self.refresh_list()
        self._after_load_change(f"LOAD ADDED: {name}", f"+{fmt_power(watts)}", group, added=True)

    def remove_selected(self):
        sel = self.tree.selection()
        if not sel:
            return
        for iid in sel:
            ld = self.model.remove_load(int(iid))
            if ld:
                self._after_load_change(f"LOAD REMOVED: {ld.name}", f"-{fmt_power(ld.watts)}",
                                        ld.group, added=False)
        self.refresh_list()

    def clear_all(self):
        if not self.model.loads:
            return
        self.model.loads.clear()
        self.refresh_list()
        self.say("ALL LOADS REMOVED",
                 "With no current flowing, only the small core (no-load) losses remain, "
                 "so the transformer cools toward the outdoor air temperature.", "good")

    def _after_load_change(self, headline, delta, group, added):
        m = self.model
        total = self._status_text()
        pct = m.pct(m.target_w())
        if added:
            body = (f"{delta}. Total demand is heading to {total}. More current in the "
                    f"windings means more I\u00b2R heating, so the transformer will warm up.")
            if m.is_shed(group):
                body += (f" This load belongs to Load {group}, which is currently shed, "
                         f"so it stays unpowered until that group is restored.")
            level = "warn" if pct > 100 else "info"
        else:
            body = (f"{delta}. Total demand is heading to {total}. Less current means less "
                    f"I\u00b2R heating, so the transformer can cool down.")
            level = "good"
        self.say(headline, body, level)

    def refresh_list(self):
        self.tree.delete(*self.tree.get_children())
        for ld in self.model.loads:
            shed = self.model.is_shed(ld.group)
            tag = "shed" if shed else f"g{ld.group}"
            self.tree.insert("", "end", iid=str(ld.uid), tags=(tag,),
                             values=(ld.name, fmt_power(ld.watts), group_label(ld.group),
                                     "SHED" if shed else "ON"))

    def toggle_run(self):
        if not self.running:
            first = not self.started
            self.running = True
            self.started = True
            self.btn_start.config(text="\u23f8  PAUSE", bg="#d97706")
            self.btn_start.bind("<Leave>", lambda e: self.btn_start.config(bg="#d97706"))
            if first:
                self.say("SIMULATION STARTED",
                         "A 10 kVA pole-mount transformer is serving a block of homes on a "
                         "hot Texas afternoon. All three LEDs are ON: Load 1 (GPIO26), "
                         "Load 2 (GPIO27) and Load 3 (GPIO32) are all being served. Add loads "
                         "or raise the outdoor temperature and watch the hot-spot climb. "
                         "At 110 / 120 / 130 \u00b0C the controller sheds Load 1 / 2 / 3.", "info")
            else:
                self.say("SIMULATION RESUMED", "Thermal model running again.", "info")
        else:
            self.running = False
            self.btn_start.config(text="\u25b6  RESUME", bg="#16a34a")
            self.btn_start.bind("<Leave>", lambda e: self.btn_start.config(bg="#16a34a"))
            self.say("SIMULATION PAUSED", "Time is frozen. Press RESUME to continue.", "info")

    def reset(self, first=False):
        self.model.reset()
        self._hw_send("all on")
        self.running = False
        self.started = False
        self.demo_queue = []
        self.amb_target = None
        self.sim_minutes = SIM_START_MINUTES
        self.amb_var.set(AMBIENT_DEFAULT_C)
        self.speed_var.set(SPEED_DEFAULT)
        self.led_level = {1: 1.0, 2: 1.0, 3: 1.0}
        self.flag_warm = self.flag_over = self.flag_cooling = self.flag_normal = False
        self.disp_temp = self.model.hotspot
        self.peak_temp = self.model.hotspot
        self.btn_start.config(text="\u25b6  START", bg="#16a34a")
        self.btn_start.bind("<Leave>", lambda e: self.btn_start.config(bg="#16a34a"))
        self.refresh_list()
        self._update_amb_label()
        self._update_speed_label()
        self.log.config(state="normal")
        self.log.delete("1.0", "end")
        self.log.config(state="disabled")
        self.say("READY",
                 "Press START (or try the Heat Wave Demo). Add household loads on the left: "
                 "every appliance is wired to a shedding group - Load 1 (Green, GPIO26), "
                 "Load 2 (Yellow, GPIO27) or Load 3 (Red, GPIO32). When the transformer "
                 "gets too hot, the groups are switched off one at a time to protect the "
                 "winding insulation.", "info", log=not first)

    def manual_restore(self):
        m = self.model
        stages = m.restore_all(time.perf_counter())
        if not stages:
            self.say("NOTHING TO RESTORE", "All three loads are already ON.", "info")
            return
        for g in stages:
            self._hw_send(f"{g} on")
        self.refresh_list()
        names = ", ".join(f"Load {g}" for g in sorted(stages))
        self.flag_cooling = self.flag_normal = False
        self.say(f"LOADS RESTORED: {names}",
                 "Shed loads are reconnecting (LEDs ON). If the heat wave is still severe the "
                 "temperature will climb again and the controller will re-shed in order. "
                 "Real utilities stagger restoration to avoid this exact bounce.", "warn")

    def start_demo(self):
        self.reset()
        self.demo_queue = list(DEMO_STEPS)
        self.demo_t = 0.0
        self.toggle_run()
        self.say("HEAT WAVE DEMO",
                 "Scripted scenario: the outdoor temperature climbs and neighbors turn on more "
                 "appliances. Watch the hot-spot temperature, the load bar and the three LEDs.",
                 "warn")

    def _update_amb_label(self):
        a = self.amb_var.get()
        self.lbl_amb.config(text=f"\u2600 Outdoor: {a:.0f}\u00b0C / {c_to_f(a):.0f}\u00b0F")

    def _update_speed_label(self):
        s = int(self.speed_var.get())
        self.lbl_speed.config(text=f"\u23f1 Speed: 1 sec = {s} min")

    # ------------------------------------------------------------------
    # Optional ESP32 hardware mirror
    # ------------------------------------------------------------------
    def _hw_toggle(self, auto=False):
        if self.hw.ser is not None:
            if not auto:
                self._hw_disconnect()
            return
        try:
            self.hw.connect(COM_PORT)
        except Exception as err:
            self.hw.ser = None
            self.btn_hw.config(text="Connect")
            self.lbl_hw.config(text=f"{COM_PORT} not connected - simulation only",
                               fg="#f87171")
            if not auto:
                messagebox.showerror("ESP32 Connection Error",
                                     f"Could not connect to {COM_PORT}.\n\nClose Thonny or any "
                                     f"other serial program and check the port.\n\n{err}")
            return
        self.btn_hw.config(text="Disconnect")
        self.lbl_hw.config(text=f"Opening {COM_PORT}...", fg=WARN)
        self.after(2000, self._hw_ready)   # ESP32 may reset when the port opens

    def _hw_ready(self):
        if self.hw.ser is None:
            return
        self.hw.finish()
        self.lbl_hw.config(text=f"ESP32 connected on {COM_PORT} - LEDs mirrored", fg=GOOD)
        for g in (1, 2, 3):
            self.hw.send(f"{g} {'off' if self.model.shed[g] else 'on'}")
        self.say("ESP32 CONNECTED",
                 "The real LEDs now follow the simulation: when a stage sheds, the matching "
                 "command (e.g. '1 off' for Green) is sent to the ESP32.", "good")

    def _hw_send(self, cmd):
        if self.hw.ser is not None and self.hw.ready and not self.hw.send(cmd):
            self.hw.close(all_off=False)
            self.btn_hw.config(text="Connect")
            self.lbl_hw.config(text="Serial link lost", fg="#f87171")

    def _hw_disconnect(self):
        self.hw.close()
        self.btn_hw.config(text="Connect")
        self.lbl_hw.config(text=f"ESP32 disconnected - simulation only", fg=MUTED)

    def close_app(self):
        self.hw.close()
        self.destroy()

    # ------------------------------------------------------------------
    # Main loop
    # ------------------------------------------------------------------
    def _tick(self):
        now = time.perf_counter()
        dt = min(now - self._last, 0.1)
        self._last = now
        m = self.model

        # ambient drift (demo)
        if self.amb_target is not None:
            cur = self.amb_var.get()
            diff = self.amb_target - cur
            step = 1.0 * dt
            if abs(diff) <= step:
                self.amb_var.set(self.amb_target)
                self.amb_target = None
            else:
                self.amb_var.set(cur + math.copysign(step, diff))
            self._update_amb_label()
        m.ambient = self.amb_var.get()

        m.step_loads(dt)
        if self.running:
            dt_min = dt * self.speed_var.get()
            m.step_thermal(dt_min)
            self.sim_minutes += dt_min
            self._run_demo(dt)
            self._protection(now)
            self._trend_captions()
        elif not self.started:
            m.settle()   # live preview before START

        # smooth displayed temperature and LEDs
        self.disp_temp += (m.hotspot - self.disp_temp) * min(1.0, dt * 10)
        for g in (1, 2, 3):
            target = 0.0 if m.shed[g] else 1.0
            self.led_level[g] += max(-dt * 3.5, min(dt * 3.5, target - self.led_level[g]))

        self._redraw()
        self.after(TICK_MS, self._tick)

    def _run_demo(self, dt):
        if not self.demo_queue:
            return
        self.demo_t += dt
        while self.demo_queue and self.demo_queue[0][0] <= self.demo_t:
            _, kind, arg = self.demo_queue.pop(0)
            if kind == "amb":
                self.amb_target = float(arg)
                self.say(f"HEAT WAVE: OUTDOOR TEMP RISING TO {arg:.0f} \u00b0C ({c_to_f(arg):.0f} \u00b0F)",
                         "Hot air carries away less heat, so the transformer starts "
                         "every thermal calculation from a higher baseline.", "warn")
            elif kind == "add":
                for n, w, g in CATALOG:
                    if n == arg:
                        self._add_load(n, w, g)
                        break
        if not self.demo_queue:
            self.demo_t = 0.0

    # ------------------------------------------------------------------
    # Protection events and trend captions
    # ------------------------------------------------------------------
    def _protection(self, now):
        m = self.model
        ev = m.check_shedding(now)
        if ev is None and self.auto_restore.get():
            ev = m.check_restore(now)
        if ev is None:
            return
        kind, g, kw = ev
        info = LED_INFO[g]
        self._hw_send(f"{g} {'off' if kind == 'shed' else 'on'}")
        self.refresh_list()
        if kind == "shed":
            self.flag_cooling = False
            self.flag_normal = False
            aging = fmt_aging(aging_factor(m.hotspot))
            body = (f"Hot-spot reached {m.hotspot:.0f} \u00b0C (limit {STAGE_TEMPS[g]:.0f} \u00b0C). "
                    f"The controller drives GPIO{info['gpio']} LOW and the {info['color'].lower()} "
                    f"LED goes OFF, disconnecting {kw:.1f} kW of {info['desc']}. "
                    f"Less current means less I\u00b2R heat, protecting the insulation "
                    f"(aging is currently {aging} normal).")
            if g == 3:
                body += " Only essential loads remain."
            elif m.target_w() > 0 and m.pct(m.target_w()) > 100:
                body += f" Still {m.pct(m.target_w()):.0f}% of rating, so heat may keep rising."
            self.say(f"STAGE {g}: LOAD {g} SHED \u2013 {info['color']} LED OFF", body,
                     "danger" if g >= 2 else "warn")
        else:
            self.flag_cooling = self.flag_normal = False
            self.say(f"LOAD {g} RESTORED \u2013 {info['color']} LED ON",
                     f"The transformer cooled to {m.hotspot:.0f} \u00b0C, and the controller "
                     f"predicts it can carry {kw:.1f} kW more without tripping again, "
                     f"so GPIO{info['gpio']} goes HIGH.", "good")

    def _trend_captions(self):
        m = self.model
        T = m.hotspot
        pct = m.pct(m.actual_w())
        any_shed = any(m.shed.values())
        self.peak_temp = max(self.peak_temp, T) if not self.flag_cooling else self.peak_temp
        if not any_shed:
            self.peak_temp = max(self.peak_temp, T)

        # overload
        if pct > 100 and not self.flag_over:
            self.flag_over = True
            self.say("TRANSFORMER OVERLOADED",
                     f"Demand is {pct:.0f}% of the {RATED_KVA:.0f} kVA rating. Oil and windings "
                     "heat up gradually (thermal inertia), so there is a short window "
                     "before insulation damage begins. Watch the temperature climb.", "warn")
        elif pct < 95:
            self.flag_over = False

        # rising
        if T >= 95 and m.hotspot > m.prev_hotspot and not self.flag_warm:
            self.flag_warm = True
            self.say("TEMPERATURE RISING",
                     f"Hot-spot is {T:.0f} \u00b0C ({c_to_f(T):.0f} \u00b0F) and climbing. "
                     f"Winding heat is being made faster than the {m.ambient:.0f} \u00b0C air can "
                     f"remove it. At {STAGE_TEMPS[1]:.0f} \u00b0C the controller starts shedding "
                     "load to avoid fast insulation aging.", "warn")
        elif T < 88:
            self.flag_warm = False

        # cooling after shedding
        if (any_shed and not self.flag_cooling and T < self.peak_temp - 1.5
                and m.hotspot < m.prev_hotspot):
            self.flag_cooling = True
            self.say("COOLING DOWN \u2013 RETURNING TOWARD NORMAL",
                     f"Load is now {pct:.0f}% of rating and the hot-spot has dropped to {T:.0f} \u00b0C "
                     f"(peak {self.peak_temp:.0f} \u00b0C). Less current means less heat, so "
                     "the oil and windings cool toward a safe operating level.", "good")
        if any_shed and self.flag_cooling and not self.flag_normal \
                and T < STAGE_TEMPS[1] - RESTORE_MARGIN_C and pct <= 100:
            self.flag_normal = True
            tail = ("Auto-restore will reconnect loads one at a time when it is safe."
                    if self.auto_restore.get() else
                    "Shed loads stay off until you press 'Restore shed loads' "
                    "(or enable Auto-restore).")
            self.say("BACK TO SAFE OPERATING TEMPERATURE",
                     f"Hot-spot is {T:.0f} \u00b0C and load is {pct:.0f}% of rating. "
                     "The transformer was protected without an outage for essential loads. "
                     + tail, "good")
        if T > STAGE_TEMPS[1] - 5:
            self.peak_temp = max(self.peak_temp, T)
        if not any_shed:
            self.flag_cooling = self.flag_normal = False
            self.peak_temp = max(self.peak_temp, T)

    # ------------------------------------------------------------------
    # Drawing
    # ------------------------------------------------------------------
    def _redraw(self):
        m = self.model
        actual_w = m.actual_w()
        pct = m.pct(actual_w)
        T = self.disp_temp

        self.lbl_clock.config(text=f"\u23f0 {clock_text(self.sim_minutes)}")
        mode = "RUNNING" if self.running else ("PAUSED" if self.started else "READY")
        self.lbl_mode.config(text=mode, fg=GOOD if self.running else MUTED)

        # load labels
        self.lbl_load.config(text=f"{actual_w / 1000:.1f} kW")
        self.lbl_load_sub.config(
            text=f"{pct:.0f}% of {RATED_KW:.1f} kW rating ({RATED_KVA:.0f} kVA)")
        if pct < 80:
            chip, cbg, cfg = "NORMAL", GOOD, "#04210f"
        elif pct <= 100:
            chip, cbg, cfg = "HIGH", "#facc15", "#3b2f00"
        else:
            chip, cbg, cfg = "OVERLOAD", DANGER, "white"
        self.lbl_load_chip.config(text=chip, bg=cbg, fg=cfg)
        self.lbl_load.config(fg=cbg if pct > 80 else TEXT)

        # temperature labels
        self.lbl_temp.config(text=f"{T:.1f} \u00b0C")
        self.lbl_tempF.config(text=f"({c_to_f(T):.0f} \u00b0F)")
        if T < 100:
            tchip, tbg, tfg = "NORMAL", GOOD, "#04210f"
        elif T < STAGE_TEMPS[1] - 10:
            tchip, tbg, tfg = "WARM", "#facc15", "#3b2f00"
        elif T < 120:
            tchip, tbg, tfg = "HOT", ORANGE, "#2b1200"
        elif T < 130:
            tchip, tbg, tfg = "DANGER", "#f97316", "white"
        else:
            tchip, tbg, tfg = "CRITICAL", DANGER, "white"
        self.lbl_temp_chip.config(text=tchip, bg=tbg, fg=tfg)
        self.lbl_temp.config(fg=tbg if T >= 100 else TEXT)
        self.lbl_aging.config(text=f"Insulation aging: {fmt_aging(aging_factor(T))} normal")

        self._draw_load_bar(pct)
        self._draw_temp_gauge(T)
        for g in (1, 2, 3):
            self._draw_led(g)

    def _draw_load_bar(self, pct):
        c = self.load_canvas
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if w < 50:
            return
        x0, x1 = 6, w - 6
        y0, y1 = 22, h - 30

        def X(p):
            return x0 + (x1 - x0) * min(p, BAR_MAX_PCT) / BAR_MAX_PCT

        zones = [(0, 80, "#14532d", "#22c55e"), (80, 100, "#713f12", "#facc15"),
                 (100, BAR_MAX_PCT, "#7f1d1d", "#ef4444")]
        for a, b, dim, bright in zones:
            c.create_rectangle(X(a), y0, X(b), y1, fill=dim, outline="")
            if pct > a:
                c.create_rectangle(X(a), y0, X(min(pct, b)), y1, fill=bright, outline="")
        # glossy highlight
        c.create_rectangle(x0, y0, X(min(pct, BAR_MAX_PCT)), y0 + (y1 - y0) // 3,
                           fill="", outline="")
        c.create_rectangle(x0, y0, x1, y1, outline=BORDER, width=2)
        # 100 % marker
        c.create_line(X(100), y0 - 10, X(100), y1 + 4, fill="white", width=3, dash=(4, 3))
        c.create_text(X(100), y0 - 12, text=f"100% = {RATED_KW:.1f} kW rating",
                      fill="white", font=(FONT, 10, "bold"), anchor="s" if y0 > 14 else "n")
        for p in range(0, int(BAR_MAX_PCT) + 1, 50):
            c.create_text(X(p), y1 + 14, text=f"{p}%", fill=MUTED, font=(FONT, 10),
                          anchor="w" if p == 0 else ("e" if p == BAR_MAX_PCT else "center"))

    def _draw_temp_gauge(self, T):
        c = self.temp_canvas
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if w < 50:
            return
        x0, x1 = 6, w - 6
        y0, y1 = 26, h - 38

        def X(t):
            t = max(T_MIN, min(T_MAX, t))
            return x0 + (x1 - x0) * (t - T_MIN) / (T_MAX - T_MIN)

        zones = [(T_MIN, 100, "#14532d", GOOD), (100, 110, "#713f12", "#facc15"),
                 (110, 120, "#7c2d12", ORANGE), (120, 130, "#7c2d12", "#f97316"),
                 (130, T_MAX, "#7f1d1d", DANGER)]
        for a, b, dim, bright in zones:
            c.create_rectangle(X(a), y0, X(b), y1, fill=dim, outline="")
            if T > a:
                c.create_rectangle(X(a), y0, X(min(T, b)), y1, fill=bright, outline="")
        c.create_rectangle(x0, y0, x1, y1, outline=BORDER, width=2)
        # needle
        nx = X(T)
        c.create_polygon(nx - 8, y0 - 12, nx + 8, y0 - 12, nx, y0 - 1, fill="white", outline="")
        # stage markers
        for g, thr in STAGE_TEMPS.items():
            info = LED_INFO[g]
            shed = self.model.shed[g]
            col = info["hex"] if not shed else "#64748b"
            c.create_line(X(thr), y0 - 2, X(thr), y1 + 6, fill=col, width=3)
            c.create_text(X(thr), y1 + 8, text=f"L{g}", fill=col, font=(FONT, 11, "bold"),
                          anchor="n")
            c.create_text(X(thr), y1 + 22, text=f"{thr:.0f}\u00b0", fill=col,
                          font=(FONT, 10), anchor="n")
        for t in (50, 70, 90):
            c.create_text(X(t), y1 + 14, text=f"{t}\u00b0", fill=MUTED, font=(FONT, 10))

    def _draw_led(self, g):
        c = self.led_canvas[g]
        c.delete("all")
        info = LED_INFO[g]
        lv = self.led_level[g]
        cx = cy = 48
        bg = CARD
        # glow rings
        for r, f in ((46, 0.10), (41, 0.18), (36, 0.30)):
            c.create_oval(cx - r, cy - r, cx + r, cy + r,
                          fill=mix(bg, info["hex"], f * lv), outline="")
        off = mix("#1f2937", info["hex"], 0.12)
        face = mix(off, info["hex"], lv)
        c.create_oval(cx - 29, cy - 29, cx + 29, cy + 29, fill=face,
                      outline=mix("#475569", info["hex"], lv), width=3)
        c.create_oval(cx - 18, cy - 23, cx - 3, cy - 11,
                      fill=mix(face, "#ffffff", 0.55 * lv + 0.05), outline="")
        m = self.model
        shed = m.shed[g]
        st = self.led_lbl_state[g]
        if shed:
            st.config(text="OFF \u2013 SHED", fg="#94a3b8")
            kw = m.group_installed_w(g) / 1000
            self.led_lbl_info[g].config(text=f"{kw:.1f} kW disconnected")
        else:
            st.config(text="ON", fg=info["hex"])
            kw = m.group_actual_w(g) / 1000
            self.led_lbl_info[g].config(
                text=f"{kw:.1f} kW served\nsheds at {STAGE_TEMPS[g]:.0f} \u00b0C")


def main():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
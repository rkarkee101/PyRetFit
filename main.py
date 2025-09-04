# -*- coding: utf-8 -*-
"""
Created on Thu Sep  4 10:06:31 2025

@author: rijan
"""

# -*- coding: utf-8 -*-
"""
School Retrofit Energy Model (Hourly, Retrofit-Focused) - Templates + Many Zones

What’s included (high level):
- Templates -> replicate many zones via `group()` / `clone_zone()` (Classroom, Office, Library, Kitchen, Gym, Cafeteria, Lab)
- Per-zone schedules keyed by schedule group (Classroom, Office, Library, Kitchen, Gym…)
- Orientation-aware glazing (N/E/S/W) + simple solar model (uses Meteostat sun_fraction + GHI proxy)
- Mechanical ventilation (ASHRAE 62.1 style L/s-person) with optional ERV (sensible/latent)
- HVAC fuels: gas boiler/furnace (AFUE), electric resistance, heat pump (COP)
- Optional economizer (free cooling) + demand-controlled ventilation (DCV)
- Fans: baseline (CV) vs retrofit (VFD cube law)
- PV + Battery (rule-based charging: use PV surplus, discharge on TOU peak / shave demand)
- Optional Time-of-Use (TOU) & monthly Demand Charges (toggleable; default off)
- Optional thermal mass (first-order, off by default)
- Enhanced outputs: EUI (kBtu/ft² & kWh/m²), CO₂, savings/payback, peak demand, plots, hourly CSV

Dependencies:
  pip install meteostat pandas numpy matplotlib seaborn pytz
"""


from dataclasses import dataclass, asdict
from datetime import datetime
from typing import Dict, Tuple, List, Optional
import math
import re
import numpy as np
import pandas as pd
import pytz
import seaborn as sns
import matplotlib.pyplot as plt
from meteostat import Point, Hourly

# =============================================================================
# 1) USER INPUTS (edit freely)
# =============================================================================

# ---- Location ----
LATITUDE   = 34.0522
LONGITUDE  = -118.2437
ELEV_M     = 71
LOCAL_TZ   = "America/Los_Angeles"

# ---- Simulation toggles ----
ENABLE_THERMAL_MASS  = False           # optional temperature lag (simplified)
ENABLE_TOU_RATES     = False           # Time-of-Use (default False)
ENABLE_DEMAND_CHARGE = False           # Monthly demand charge (default False)
ENABLE_PV            = False           # PV default off
ENABLE_BATTERY       = False           # Battery default off

# ---- School calendar (weekends + holidays + per-group events) ----
CLOSE_WEEKENDS = True

# Base building month-by-month hours (Mon–Fri non-holiday). Each group can override.
SCHEDULE = {
    1:  {'start_hour': 8, 'end_hour': 15, 'holidays': "1-5"},
    2:  {'start_hour': 8, 'end_hour': 15, 'holidays': ""},
    3:  {'start_hour': 8, 'end_hour': 15, 'holidays': ""},
    4:  {'start_hour': 8, 'end_hour': 15, 'holidays': ""},
    5:  {'start_hour': 8, 'end_hour': 15, 'holidays': ""},
    6:  {'start_hour': 8, 'end_hour': 15, 'holidays': ""},  # keep open if summer school
    7:  {'start_hour': 8, 'end_hour': 15, 'holidays': "1-7"},
    8:  {'start_hour': 8, 'end_hour': 15, 'holidays': ""},
    9:  {'start_hour': 8, 'end_hour': 15, 'holidays': ""},
    10: {'start_hour': 8, 'end_hour': 15, 'holidays': ""},
    11: {'start_hour': 8, 'end_hour': 15, 'holidays': "25-29"},
    12: {'start_hour': 8, 'end_hour': 15, 'holidays': "24-31"},
}

# Group schedule overrides (Mon–Fri). Keys must match Zone.schedule_key.
# Adjust these to your district’s real hours.
ZONE_OVERRIDES = {
    "Classroom": {"start_hour": 8, "end_hour": 15},
    "Office":    {"start_hour": 7, "end_hour": 17},
    "Library":   {"start_hour": 8, "end_hour": 16},
    "Kitchen":   {"start_hour": 6, "end_hour": 15},
    "Gym":       {"start_hour": 8, "end_hour": 15},
    "Cafeteria": {"start_hour": 8, "end_hour": 15},
    "Lab":       {"start_hour": 8, "end_hour": 15},
}

# Group events (optional): list of (month, day, start_hour, end_hour, schedule_key)
# e.g., weekly evening gym events could be generated programmatically; left empty by default.
EVENTS: List[Tuple[int,int,int,int,str]] = [
    # (2, 7, 19, 21, "Gym"),
]

# ---- Setpoints (°C) ----
HEAT_SET_OCC   = 21.0
COOL_SET_OCC   = 24.5
HEAT_SET_UNOCC = 15.5
COOL_SET_UNOCC = 29.5
DEADBAND = 0.5

# ---- Humidity target (latent) ----
INDOOR_RH_TARGET_OCC   = 0.50
INDOOR_RH_TARGET_UNOCC = 0.60

# ---- Minimal loads & exterior lighting ----
UNOCC_EQUIP_W_PER_M2 = 0.5
EXTERIOR_PARKING_LIGHT_KW = 5.0
NIGHT_SUN_FRAC_THRESH = 0.05

# ---- Lighting controls ----
DAYLIGHT_DIM_FACTOR = 0.5
OCC_SENSOR_FACTOR   = 0.9
SHADING_REDUCTION   = 0.35    # used when shading active

# ---- Fans & base HVAC efficiencies ----
BASE_FAN_W_PER_M2 = 0.5
# Baseline system type (common K-12: gas heat + DX cooling)
BASE_HEAT_FUEL = "gas"        # "gas" | "electric" | "heat_pump"
BASE_HEAT_EFF  = 0.80         # AFUE for gas, COP for electric/HP
BASE_COOL_COP  = 3.0

# ---- Ventilation/ERV ----
VENT_LPS_PER_PERSON = 7.5     # L/s-person (ASHRAE 62.1-ish for classrooms)
ERV_SENS_EFF = 0.65           # optional sensible effectiveness
ERV_LAT_EFF  = 0.50           # optional latent effectiveness
ENABLE_ERV   = False

# ---- Controls ----
UNOCCUPIED_HVAC_MODE = "off"  # "off" or "setback"
ENABLE_ECONOMIZER    = False
ENABLE_DCV           = False  # demand-controlled ventilation

# ---- Envelope defaults ----
U_WALL   = 0.50
U_ROOF   = 0.30
U_WINDOW = 2.80
# Window SHGCs
SHGC_BASE = 0.55
SHGC_RENO = 0.30

# ---- PV & Battery ----
PV_CAPACITY_KW = 100.0
PV_PR          = 0.80      # PV performance ratio
BATTERY_KWH    = 200.0
BATTERY_KW     = 100.0
BATTERY_RTE    = 0.90      # round-trip
BATTERY_KEEP_RESERVE = 0.10  # 10% SoC floor

# ---- Utility Rates (toggleable) ----
ELECTRIC_FLAT_USD_PER_KWH = 0.12
GAS_USD_PER_THERM         = 0.80  # ≈ 29.3 kWh per therm
ELEC_EMISSIONS_KG_PER_KWH = 0.45  # region-dependent
GAS_EMISSIONS_KG_PER_KWH  = 0.19
TOU_PERIODS = [
    # Example:
    # {"name":"Peak", "months":[6,7,8,9], "weekdays":[0,1,2,3,4], "start":16, "end":21, "rate":0.28},
    # {"name":"Off",  "months":[1,2,3,4,5,10,11,12], "weekdays":[0,1,2,3,4,5,6], "start":0, "end":24, "rate":0.12}
]
DEMAND_CHARGE_USD_PER_KW = 18.0  # if enabled; billed monthly on max hourly kW

# ---- Costs / CAPEX for measures ----
CAPEX = {
    "HVAC Upgrade": 200_000,
    "Lighting Upgrade": 50_000,
    "Envelope Upgrade": 150_000,
    "Infiltration Reduction": 25_000,
    "PV+Battery": 380_000,
    "All Combined": 200_000+50_000+150_000+25_000
}

# ---- Stochastic diversity (optional) ----
ENABLE_STOCHASTIC    = False
OCC_DIVERSITY_MEAN   = 0.9
OCC_DIVERSITY_SIGMA  = 0.05
EQUIP_USE_MEAN       = 0.6
EQUIP_USE_SIGMA      = 0.1

# =============================================================================
# 2) WEATHER (Meteostat) & SOLAR GEOMETRY
# =============================================================================

def last_three_full_years() -> Tuple[int, int]:
    now = datetime.utcnow()
    end_year = now.year - 1
    start_year = end_year - 2
    return start_year, end_year

def fetch_hourly_weather(lat: float, lon: float, elev_m: float) -> pd.DataFrame:
    sy, ey = last_three_full_years()
    start = datetime(sy, 1, 1)
    end   = datetime(ey, 12, 31, 23, 59)
    loc = Point(lat, lon, elev_m)
    df = Hourly(loc, start, end).fetch()
    if 'temp' not in df.columns:
        raise RuntimeError("Meteostat: missing 'temp' (°C). Try nearby station.")
    for col in ['tsun', 'cldc', 'rhum', 'dwpt', 'wspd']:
        if col not in df.columns:
            df[col] = pd.NA
    if df.index.tz is None:
        df = df.tz_localize('UTC')
    else:
        df = df.tz_convert('UTC')
    return df

def build_typical_year(df_utc: pd.DataFrame) -> pd.DataFrame:
    """Average the same (month, day, hour) across last 3 full years (UTC)."""
    REF_YEAR = 2021
    hours_utc = pd.date_range(f"{REF_YEAR}-01-01 00:00", f"{REF_YEAR}-12-31 23:00", freq="h", tz="UTC")
    out = pd.DataFrame(index=hours_utc,
                       columns=['temp_C','sun_fraction','rh_frac','dewpoint_C','wspd_mps'], dtype=float)

    def solar_daylight_flag(ts_utc: pd.Timestamp) -> float:
        day = ts_utc.timetuple().tm_yday
        decl = 23.45 * math.pi/180.0 * math.sin(2*math.pi*(284 + day)/365.0)
        solar_time = (ts_utc.hour + ts_utc.minute/60.0) + LONGITUDE/15.0
        ha = math.radians(15.0 * (solar_time - 12.0))
        latr = math.radians(LATITUDE)
        sin_alt = math.sin(latr)*math.sin(decl) + math.cos(latr)*math.cos(decl)*math.cos(ha)
        alt = math.asin(max(-1.0, min(1.0, sin_alt)))
        return 1.0 if (alt > math.radians(5.0)) else 0.0

    for ts in hours_utc:
        m, d, h = ts.month, ts.day, ts.hour
        match = df_utc[(df_utc.index.month==m)&(df_utc.index.day==d)&(df_utc.index.hour==h)]
        if match.empty:
            prev = ts - pd.Timedelta(hours=1)
            out.loc[ts] = out.loc[prev] if prev in out.index else [22.0, 0.0, np.nan, np.nan, 2.0]
            continue
        tempC = pd.to_numeric(match['temp'], errors='coerce')
        out.loc[ts,'temp_C'] = float(np.nanmean(tempC))
        tsun = pd.to_numeric(match.get('tsun', pd.Series([pd.NA]*len(match))), errors='coerce')
        tsun_frac = tsun.fillna(0.0)/60.0
        cldc = pd.to_numeric(match.get('cldc', pd.Series([pd.NA]*len(match))), errors='coerce')
        inv_cloud = (1.0 - cldc).clip(lower=0.0, upper=1.0).replace({np.inf: np.nan})
        dayflag = solar_daylight_flag(ts)
        vals, wts = [], []
        if not tsun_frac.isna().all():
            vals.append(float(np.nanmean(tsun_frac))); wts.append(0.7)
        if not inv_cloud.isna().all():
            vals.append(float(np.nanmean(inv_cloud))); wts.append(0.2)
        vals.append(dayflag); wts.append(0.1)
        out.loc[ts, 'sun_fraction'] = max(0.0, min(1.0, float(np.average(vals, weights=wts))))
        rh = pd.to_numeric(match.get('rhum', pd.Series([pd.NA]*len(match))), errors='coerce')
        dp = pd.to_numeric(match.get('dwpt', pd.Series([pd.NA]*len(match))), errors='coerce')
        ws = pd.to_numeric(match.get('wspd', pd.Series([pd.NA]*len(match))), errors='coerce')
        out.loc[ts,'rh_frac'] = float(np.nanmean(rh))/100.0 if not rh.isna().all() else np.nan
        out.loc[ts,'dewpoint_C'] = float(np.nanmean(dp)) if not dp.isna().all() else np.nan
        out.loc[ts,'wspd_mps'] = float(np.nanmean(ws))*0.27778 if not ws.isna().all() else 2.0
    return out

def approx_GHI_Wm2(ts_utc: pd.Timestamp, sun_fraction: float) -> float:
    day = ts_utc.timetuple().tm_yday
    decl = 23.45 * math.pi/180.0 * math.sin(2*math.pi*(284 + day)/365.0)
    solar_time = (ts_utc.hour + ts_utc.minute/60.0) + LONGITUDE/15.0
    ha = math.radians(15.0 * (solar_time - 12.0))
    latr = math.radians(LATITUDE)
    sin_alt = math.sin(latr)*math.sin(decl) + math.cos(latr)*math.cos(decl)*math.cos(ha)
    alt = max(0.0, math.asin(max(-1.0, min(1.0, sin_alt))))
    return 1000.0 * math.sin(alt) * sun_fraction

def solar_on_verticals(GHI: float, ts_utc: pd.Timestamp) -> Dict[str, float]:
    if GHI <= 0: return {"N":0.0,"E":0.0,"S":0.0,"W":0.0}
    day = ts_utc.timetuple().tm_yday
    decl = 23.45 * math.pi/180.0 * math.sin(2*math.pi*(284 + day)/365.0)
    solar_time = (ts_utc.hour + ts_utc.minute/60.0) + LONGITUDE/15.0
    ha = math.radians(15.0 * (solar_time - 12.0))
    latr = math.radians(LATITUDE)
    sin_alt = math.sin(latr)*math.sin(decl) + math.cos(latr)*math.cos(decl)*math.cos(ha)
    alt = max(0.0, math.asin(max(-1.0, min(1.0, sin_alt))))
    if alt <= 0: return {"N":0.0,"E":0.0,"S":0.0,"W":0.0}
    # crude azimuth: 0 south, +west
    sin_az = math.cos(decl)*math.sin(ha)/max(1e-6, math.cos(alt))
    cos_az = (math.sin(decl)-math.sin(alt)*math.sin(latr)) / (max(1e-6, math.cos(alt)*math.cos(latr)))
    az = math.atan2(sin_az, cos_az)
    deg = (math.degrees(az)) % 360.0  # 0 south, 90 west, 180 north, 270 east

    def lobewt(center):
        diff = min((deg-center)%360, (center-deg)%360)
        return max(0.0, math.cos(math.radians(diff)))**1.5

    weights = {"S":lobewt(0), "W":lobewt(90), "N":lobewt(180), "E":lobewt(270)}
    s = sum(weights.values()) or 1.0
    for k in weights: weights[k] /= s
    diffuse = 0.30*GHI/4.0
    return {k: weights.get(k,0)*0.70*GHI + diffuse for k in ["N","E","S","W"]}

# =============================================================================
# 3) SCHEDULES / HOLIDAYS / OCCUPANCY
# =============================================================================

def days_in_month(year: int, month: int) -> int:
    if month==12: return 31
    return (datetime(year, month+1, 1) - datetime(year, month, 1)).days

def parse_holiday_string(holidays: str, year: int, month: int) -> set:
    out=set()
    if not holidays: return out
    tokens = [t.strip() for t in re.split(r'[,\s]+', str(holidays)) if t.strip()]
    dim = days_in_month(year, month)
    for tok in tokens:
        if '-' in tok:
            a,b = tok.split('-',1)
            try:
                a = max(1,min(dim,int(a))); b=max(1,min(dim,int(b)))
                lo,hi = (a,b) if a<=b else (b,a)
                out.update(range(lo,hi+1))
            except: pass
        else:
            try:
                d=int(tok)
                if 1<=d<=dim: out.add(d)
            except: pass
    return out

def is_weekend(ts_local: pd.Timestamp)->bool:
    return ts_local.weekday()>=5  # 5=Sat,6=Sun

def base_occupied_local(ts_local: pd.Timestamp, schedule: Dict[int,Dict])->bool:
    m=ts_local.month; d=ts_local.day; h=ts_local.hour
    sch=schedule[m]
    holi=parse_holiday_string(str(sch.get('holidays',"")), ts_local.year, m)
    if d in holi: return False
    if CLOSE_WEEKENDS and is_weekend(ts_local): return False
    return sch['start_hour']<=h<sch['end_hour']

def zone_occupied_local(ts_local: pd.Timestamp, schedule_key: str)->bool:
    # base building (month holidays, weekends, base hours)
    occ = base_occupied_local(ts_local, SCHEDULE)
    # group override hours (Mon–Fri)
    if schedule_key and not (CLOSE_WEEKENDS and is_weekend(ts_local)):
        if schedule_key in ZONE_OVERRIDES and base_occupied_local(ts_local, SCHEDULE):
            s = ZONE_OVERRIDES[schedule_key]
            occ = (s['start_hour'] <= ts_local.hour < s['end_hour'])
        else:
            occ = False
    # group events (hard override ON)
    for (m,d,hs,he,key) in EVENTS:
        if schedule_key==key and ts_local.month==m and ts_local.day==d and hs<=ts_local.hour<he:
            return True
    return occ

def is_night(ts_local: pd.Timestamp, sun_fraction: float)->bool:
    return (sun_fraction < NIGHT_SUN_FRAC_THRESH) or (ts_local.hour<=5) or (ts_local.hour>=20)

# =============================================================================
# 4) ZONES / SCENARIOS / RATES
# =============================================================================

@dataclass
class Zone:
    name: str
    schedule_key: str
    area_m2: float
    volume_m3: float
    # Envelope (baseline)
    U_wall: float
    U_roof: float
    U_window: float
    # Windows by orientation
    A_win_N: float
    A_win_E: float
    A_win_S: float
    A_win_W: float
    SHGC: float = SHGC_BASE
    # Infiltration base (ACH)
    infiltration_ach: float = 1.0
    # Ventilation design
    vent_lps_per_person: float = VENT_LPS_PER_PERSON
    # Internal gains
    occupants_design: int = 30
    equip_w_per_m2: float = 6.0
    LPD_w_per_m2: float = 10.0
    # HVAC zone flags (optional overrides)
    hvac_heat_fuel: Optional[str] = None
    hvac_heat_eff: Optional[float] = None
    hvac_cool_COP: Optional[float] = None
    # Shading
    shading_existing: bool = False
    shading_new: bool = True
    # Thermal mass (optional)
    C_th_J_per_K: float = 0.0

def clone_zone(base: Zone, name: str, **overrides) -> Zone:
    data = asdict(base)
    data.update(overrides)
    data["name"] = name
    if not data.get("schedule_key"):
        data["schedule_key"] = base.schedule_key or name.split("_")[0]
    return Zone(**data)

def group(base: Zone, count: int, name_fmt: str, **overrides) -> List[Zone]:
    return [clone_zone(base, name_fmt.format(n=i+1), **overrides) for i in range(count)]

def default_zones() -> List[Zone]:
    """
    Define templates once, then replicate many zones with small overrides.
    Add new space types by:
      1) creating a template Zone(..., schedule_key="YourType", ...),
      2) using group(template, N, "Name_{n}", overrides...)
    """
    # --- Templates (type exemplars) ---
    classroom_tpl = Zone(
        name="Classroom_Tpl", schedule_key="Classroom",
        area_m2=100.0, volume_m3=300.0,
        U_wall=U_WALL, U_roof=U_ROOF, U_window=U_WINDOW,
        A_win_N=6.0, A_win_E=6.0, A_win_S=12.0, A_win_W=6.0, SHGC=SHGC_BASE,
        infiltration_ach=0.8,
        occupants_design=30, equip_w_per_m2=5.0, LPD_w_per_m2=10.7,
        shading_existing=False, shading_new=True, C_th_J_per_K=2.0e7
    )
    office_tpl = Zone(
        name="Office_Tpl", schedule_key="Office",
        area_m2=60.0, volume_m3=180.0,
        U_wall=0.45, U_roof=0.28, U_window=2.4,
        A_win_N=2.0, A_win_E=3.0, A_win_S=4.0, A_win_W=3.0, SHGC=0.5,
        infiltration_ach=0.6,
        occupants_design=6, equip_w_per_m2=10.0, LPD_w_per_m2=8.0,
        shading_existing=True, shading_new=True, C_th_J_per_K=1.0e7
    )
    library_tpl = Zone(
        name="Library_Tpl", schedule_key="Library",
        area_m2=250.0, volume_m3=750.0,
        U_wall=0.50, U_roof=0.30, U_window=2.6,
        A_win_N=10.0, A_win_E=15.0, A_win_S=20.0, A_win_W=10.0, SHGC=0.5,
        infiltration_ach=0.7,
        occupants_design=40, equip_w_per_m2=3.0, LPD_w_per_m2=8.0,
        shading_existing=True, shading_new=True, C_th_J_per_K=2.5e7
    )
    kitchen_tpl = Zone(
        name="Kitchen_Tpl", schedule_key="Kitchen",
        area_m2=200.0, volume_m3=600.0,
        U_wall=0.55, U_roof=0.35, U_window=2.8,
        A_win_N=5.0, A_win_E=5.0, A_win_S=5.0, A_win_W=5.0, SHGC=0.45,
        infiltration_ach=1.6,   # higher due to hoods/leakage to corridors
        occupants_design=10, equip_w_per_m2=25.0, LPD_w_per_m2=12.0,
        shading_existing=False, shading_new=True, C_th_J_per_K=2.0e7
    )
    gym = Zone(
        name="Gym_1", schedule_key="Gym",
        area_m2=800, volume_m3=3600,
        U_wall=0.55, U_roof=0.35, U_window=3.0,
        A_win_N=30, A_win_E=50, A_win_S=70, A_win_W=40, SHGC=0.60,
        infiltration_ach=1.2, occupants_design=120, equip_w_per_m2=2.0, LPD_w_per_m2=6.0,
        shading_existing=False, shading_new=True, C_th_J_per_K=7.0e7
    )
    cafeteria = Zone(
        name="Cafeteria_1", schedule_key="Cafeteria",  # separate group to allow unique hours
        area_m2=600, volume_m3=1800,
        U_wall=0.55, U_roof=0.35, U_window=2.8,
        A_win_N=30, A_win_E=40, A_win_S=60, A_win_W=30, SHGC=0.55,
        infiltration_ach=1.3, occupants_design=300, equip_w_per_m2=15.0, LPD_w_per_m2=12.0,
        shading_existing=False, shading_new=True, C_th_J_per_K=5.0e7
    )
    lab_comp = Zone(
        name="Lab_Computer_1", schedule_key="Lab",
        area_m2=120, volume_m3=360,
        U_wall=0.45, U_roof=0.28, U_window=2.4,
        A_win_N=4, A_win_E=4, A_win_S=6, A_win_W=4, SHGC=0.5,
        infiltration_ach=1.0, occupants_design=35, equip_w_per_m2=18.0, LPD_w_per_m2=12.0,
        shading_existing=True, shading_new=True, C_th_J_per_K=3.0e7
    )

    # --- Build many from templates (edit counts here) ---
    zones: List[Zone] = []
    # 5 standard perimeter classrooms
    zones += group(classroom_tpl, 5, name_fmt="Classroom_A_{n}")
    # 3 interior classrooms (no windows, higher ACH, more students)
    zones += group(classroom_tpl, 3, name_fmt="Classroom_Interior_{n}",
                   A_win_N=0.0, A_win_E=0.0, A_win_S=0.0, A_win_W=0.0,
                   infiltration_ach=1.2, occupants_design=35)
    # 2 admin office suites, second slightly larger
    zones += group(office_tpl, 1, name_fmt="Office_Suite_A_{n}")
    zones += group(office_tpl, 1, name_fmt="Office_Suite_B_{n}",
                   area_m2=100.0, volume_m3=300.0, occupants_design=10)

    # Library (1) and Kitchen (1)
    zones += [ clone_zone(library_tpl, "Library_1") ]
    zones += [ clone_zone(kitchen_tpl, "Kitchen_1") ]

    # Unique spaces
    zones += [ gym, cafeteria, lab_comp ]

    return zones

@dataclass
class ScenarioParams:
    name: str
    heat_fuel: str = BASE_HEAT_FUEL              # "gas"|"electric"|"heat_pump"
    heat_eff: float = BASE_HEAT_EFF              # AFUE or COP
    cool_COP: float = BASE_COOL_COP
    LPD_factor: float = 1.0
    occ_sensor: bool = False
    daylight: bool = False
    U_wall_factor: float = 1.0
    U_roof_factor: float = 1.0
    U_window_factor: float = 1.0
    SHGC_new: Optional[float] = None
    ACH_factor: float = 1.0
    fan_w_per_m2: float = BASE_FAN_W_PER_M2
    use_new_shading: bool = False
    economizer: bool = False
    DCV: bool = False
    ERV: bool = False
    VFD: bool = False
    enable_PV: bool = False
    enable_battery: bool = False

class UtilityBilling:
    def __init__(self, tz: str):
        self.tz = pytz.timezone(tz)

    def elec_rate(self, ts_local: pd.Timestamp)->float:
        if not ENABLE_TOU_RATES or not TOU_PERIODS:
            return ELECTRIC_FLAT_USD_PER_KWH
        wd = ts_local.weekday()
        m  = ts_local.month
        h  = ts_local.hour
        for p in TOU_PERIODS:
            if m in p["months"] and wd in p["weekdays"] and p["start"]<=h<p["end"]:
                return p["rate"]
        return ELECTRIC_FLAT_USD_PER_KWH

    def demand_charge(self, peak_kw: float)->float:
        if not ENABLE_DEMAND_CHARGE: return 0.0
        return DEMAND_CHARGE_USD_PER_KW * max(0.0, peak_kw)

# =============================================================================
# 5) CORE THERMODYNAMIC HELPERS
# =============================================================================

def svp_Pa(T_C: float)->float:
    return 610.94 * math.exp((17.625*T_C)/(T_C+243.04))

def humidity_ratio_from_T_RH(T_C: float, RH: float, P_Pa: float=101325.0)->float:
    RHc = max(0.0,min(1.0,RH))
    Ps = svp_Pa(T_C); Pv = RHc*Ps
    return 0.62198*Pv/max(P_Pa-Pv,1.0)

# =============================================================================
# 6) SIMULATION
# =============================================================================

def simulate(typ: pd.DataFrame, zones: List[Zone], scen: ScenarioParams)->Dict:
    tz_local = pytz.timezone(LOCAL_TZ)
    out_month = {m: {"Heating_elec":0,"Heating_gas":0,"Cooling":0,"Lighting":0,"Equipment":0,"Fans":0,
                     "PV":0,"Battery_chg":0,"Battery_dis":0} for m in range(1,13)}
    building = {"Heating_elec":0.0,"Heating_gas":0.0,"Cooling":0.0,"Lighting":0.0,"Equipment":0.0,"Fans":0.0,
                "PV":0.0,"Battery_chg":0.0,"Battery_dis":0.0}
    hourly_rows=[]
    # Battery state
    soc_kWh = BATTERY_KWH * (0.0 if not (ENABLE_BATTERY or scen.enable_battery) else max(0.0, BATTERY_KEEP_RESERVE))
    eta_leg = math.sqrt(BATTERY_RTE)  # charge & discharge leg
    util = UtilityBilling(LOCAL_TZ)
    # Precompute per-zone adjusted envelope
    zparams=[]
    for z in zones:
        zparams.append({
            "name": z.name, "key": z.schedule_key, "area": z.area_m2,
            "U_wall": z.U_wall*scen.U_wall_factor, "U_roof": z.U_roof*scen.U_roof_factor,
            "U_win": z.U_window*scen.U_window_factor,
            "A_N": z.A_win_N, "A_E": z.A_win_E, "A_S": z.A_win_S, "A_W": z.A_win_W,
            "SHGC": (scen.SHGC_new if (scen.SHGC_new is not None and scen.use_new_shading) else z.SHGC),
            "ACH": z.infiltration_ach*scen.ACH_factor,
            "occ_design": z.occupants_design, "EPD": z.equip_w_per_m2,
            "LPD": z.LPD_w_per_m2*scen.LPD_factor,
            "shading": (z.shading_new if scen.use_new_shading else z.shading_existing),
            "vent_lps": z.vent_lps_per_person,
            "Cth": z.C_th_J_per_K
        })

    # Peak demand tracking per calendar month (local)
    monthly_peak_kw = {m:0.0 for m in range(1,13)}

    for ts_utc, row in typ.iterrows():
        ts_local = ts_utc.tz_convert(tz_local)
        m_local = ts_local.month
        To = float(row['temp_C'])
        sun_frac = float(row['sun_fraction'])
        rh_frac  = row['rh_frac'] if not pd.isna(row['rh_frac']) else np.nan
        Tdp      = row['dewpoint_C'] if not pd.isna(row['dewpoint_C']) else np.nan
        wspd     = float(row['wspd_mps'])
        # Outdoor humidity ratio
        if not np.isnan(rh_frac):
            w_out = humidity_ratio_from_T_RH(To, rh_frac)
        elif not np.isnan(Tdp):
            w_out = humidity_ratio_from_T_RH(Tdp, 1.0)
        else:
            w_out = np.nan

        # Occupancy per zone
        occ_any=False
        zone_occ={}
        for z in zones:
            key = z.schedule_key or z.name
            oo = zone_occupied_local(ts_local, key)
            zone_occ[z.name]=oo
            occ_any = occ_any or oo

        # Setpoints & indoor humidity target
        T_heat = HEAT_SET_OCC if occ_any else HEAT_SET_UNOCC
        T_cool = COOL_SET_OCC if occ_any else COOL_SET_UNOCC
        RH_in_target = INDOOR_RH_TARGET_OCC if occ_any else INDOOR_RH_TARGET_UNOCC
        w_in_target  = humidity_ratio_from_T_RH(T_cool if occ_any else T_heat, RH_in_target)

        # Night flag
        night = is_night(ts_local, sun_frac)

        # Solar
        GHI = approx_GHI_Wm2(ts_utc, sun_frac)
        Gvert = solar_on_verticals(GHI, ts_utc)

        # Hour totals
        heat_elec = cool_elec = light_elec = equip_elec = fan_elec = 0.0
        heat_gas  = 0.0
        PV_kW = 0.0
        batt_chg = batt_dis = 0.0

        for z, zp in zip(zones, zparams):
            occ = zone_occ[z.name]
            # Diversity & stochasticity
            occ_div = (np.random.normal(OCC_DIVERSITY_MEAN, OCC_DIVERSITY_SIGMA) if ENABLE_STOCHASTIC else 1.0)
            equip_use = max(0.0, np.random.normal(EQUIP_USE_MEAN, EQUIP_USE_SIGMA)) if ENABLE_STOCHASTIC else 0.6
            occ_count = zp["occ_design"] * (1.0 if occ else 0.0) * (occ_div if scen.DCV else 1.0)
            # Occupant sensible/latent
            people_W = 75.0 * occ_count
            latent_people_kgps = (30.0 * occ_count) / 2.5e6

            # Lighting (with controls)
            LPD = zp["LPD"]
            light_W = LPD * zp["area"] * (1.0 if occ else 0.0)
            if scen.occ_sensor and occ: light_W *= 0.9
            if scen.daylight and occ and sun_frac>0.2: light_W *= 0.5

            # Equipment
            equip_W = zp["EPD"] * zp["area"] * (1.0 if occ else 0.0) * equip_use

            # Exterior lights
            ext_light_kW = (EXTERIOR_PARKING_LIGHT_KW if (not occ_any and night) else 0.0)

            # Solar gains
            shade_factor = SHADING_REDUCTION if zp["shading"] else 1.0
            Qsolar = zp["SHGC"] * shade_factor * (
                zp["A_N"]*Gvert["N"] + zp["A_E"]*Gvert["E"] + zp["A_S"]*Gvert["S"] + zp["A_W"]*Gvert["W"]
            )

            # Envelope UA
            UA = (zp["U_wall"] * (0.8*zp["area"])) + (zp["U_roof"]*zp["area"]) + (zp["U_win"]*(zp["A_N"]+zp["A_E"]+zp["A_S"]+zp["A_W"]))
            # Infiltration flow (ACH varies with wind)
            ach = zp["ACH"] * (1.0 + wspd/10.0)
            m3ps_inf = (ach/3600.0) * z.volume_m3
            # Ventilation (mechanical)
            if occ:
                if scen.DCV:
                    m3ps_vent = (zp["vent_lps"] * occ_count)/1000.0
                else:
                    m3ps_vent = (zp["vent_lps"] * zp["occ_design"])/1000.0
            else:
                m3ps_vent = 0.0
            m3ps_out = m3ps_inf + m3ps_vent

            rho_air = 1.2; cp_air = 1005.0
            m_dot = m3ps_out * rho_air  # kg/s

            # Indoor (steady at setpoint)
            Tin = T_heat if To<T_heat else (T_cool if To>T_cool else To)

            # Sensible envelope + ventilation (positive => cooling; negative => heating)
            Q_env = UA * (To - Tin)
            Q_vent = m_dot * cp_air * (To - Tin)
            Q_internal = people_W + light_W + 0.9*equip_W + Qsolar
            Q_sensible_net = Q_env + Q_vent + Q_internal

            # Latent (kg/s) -> W
            latent_cooling_W = 0.0
            if not np.isnan(w_out):
                w_out_eff = w_out
                if scen.ERV and ENABLE_ERV and m3ps_vent>0:
                    w_out_eff = w_in_target + (1.0-ERV_LAT_EFF)*(w_out - w_in_target)
                dw = max(0.0, w_out_eff - w_in_target)
                latent_cooling_W += (m_dot * dw * 2.5e6)
            latent_cooling_W += latent_people_kgps * 2.5e6

            # Economizer: remove sensible cooling when cool outside
            if scen.economizer and Q_sensible_net>0 and To<18.0:
                Q_sensible_net = 0.0

            # Loads
            cool_W = max(0.0, Q_sensible_net) + (latent_cooling_W if Q_sensible_net>=0 else 0.0)
            heat_W = max(0.0, -Q_sensible_net)

            # Energy (kWh)
            if scen.heat_fuel=="gas":
                heat_gas += (heat_W/max(scen.heat_eff,0.1))/1000.0
            elif scen.heat_fuel=="electric":
                heat_elec += (heat_W/1000.0)
            else:  # heat pump
                heat_elec += (heat_W/max(scen.heat_eff,0.1))/1000.0
            cool_elec += (cool_W/max(scen.cool_COP,0.1))/1000.0
            light_elec += (light_W/1000.0) + ext_light_kW
            equip_elec += (equip_W/1000.0)

            # Fans
            if scen.VFD:
                design_people = zp["occ_design"]
                vent_frac = (m3ps_vent / ((zp["vent_lps"]*design_people)/1000.0+1e-9))
                load_frac = min(1.0, max(heat_W, cool_W)/ (100.0*zp["area"] + 1e-6))
                frac = max(vent_frac, load_frac)
                fan_elec += (scen.fan_w_per_m2*zp["area"]/1000.0) * (frac**3)
            else:
                if occ or heat_W>0 or cool_W>0:
                    fan_elec += (scen.fan_w_per_m2*zp["area"]/1000.0)

        # PV production (kW)
        if ENABLE_PV or scen.enable_PV:
            PV_kW = PV_CAPACITY_KW * PV_PR * sun_frac

        # Net grid before battery
        base_elec_kW = heat_elec + cool_elec + light_elec + equip_elec + fan_elec
        net_after_pv_kW = max(0.0, base_elec_kW - PV_kW)

        # Battery dispatch (simple)
        if ENABLE_BATTERY or scen.enable_battery:
            rate_now = util.elec_rate(ts_local)
            is_peak = ENABLE_TOU_RATES and (rate_now > ELECTRIC_FLAT_USD_PER_KWH*1.5)
            # Charge with PV surplus
            if PV_kW > base_elec_kW:
                surplus = PV_kW - base_elec_kW
                can_charge = min(BATTERY_KW, surplus)
                room = BATTERY_KWH - soc_kWh
                energy_in = min(can_charge, room)
                soc_kWh += energy_in * eta_leg
                batt_chg += energy_in
                net_after_pv_kW = 0.0
            # Discharge on peak or shave demand
            if (is_peak or (ENABLE_DEMAND_CHARGE and net_after_pv_kW>0.0)) and net_after_pv_kW>0.0:
                avail = max(0.0, soc_kWh - BATTERY_KWH*BATTERY_KEEP_RESERVE)
                power = min(BATTERY_KW, net_after_pv_kW, avail)
                energy_out = power * eta_leg
                soc_kWh -= power
                batt_dis += energy_out
                net_after_pv_kW = max(0.0, net_after_pv_kW - energy_out)

        # Update demand peak
        # (track AFTER battery/PV because billing sees the reduced grid draw)
        # Use local month
        # (we’ll read monthly peaks later for demand charges)
        if net_after_pv_kW > 0:
            monthly_peak_kw[m_local] = max(monthly_peak_kw[m_local], net_after_pv_kW)

        # Accumulate building totals
        building["Heating_elec"] += heat_elec
        building["Heating_gas"]  += heat_gas
        building["Cooling"]      += cool_elec
        building["Lighting"]     += light_elec
        building["Equipment"]    += equip_elec
        building["Fans"]         += fan_elec
        building["PV"]           += PV_kW
        building["Battery_chg"]  += batt_chg
        building["Battery_dis"]  += batt_dis

        out_month[m_local]["Heating_elec"] += heat_elec
        out_month[m_local]["Heating_gas"]  += heat_gas
        out_month[m_local]["Cooling"]      += cool_elec
        out_month[m_local]["Lighting"]     += light_elec
        out_month[m_local]["Equipment"]    += equip_elec
        out_month[m_local]["Fans"]         += fan_elec
        out_month[m_local]["PV"]           += PV_kW
        out_month[m_local]["Battery_chg"]  += batt_chg
        out_month[m_local]["Battery_dis"]  += batt_dis

        hourly_rows.append({
            "ts_utc": ts_utc, "ts_local": ts_local,
            "elec_load_kW_before_PV": base_elec_kW,
            "PV_kW": PV_kW,
            "net_grid_kW": net_after_pv_kW,
            "heat_elec_kW": heat_elec, "heat_gas_kWh": heat_gas,
            "cool_elec_kW": cool_elec, "light_kW": light_elec,
            "equip_kW": equip_elec, "fan_kW": fan_elec
        })

    # Billing
    hourly_df = pd.DataFrame(hourly_rows)
    hourly_df["month"] = hourly_df["ts_local"].dt.month
    util_loc = UtilityBilling(LOCAL_TZ)
    hourly_df["rate_usd_per_kWh"] = hourly_df["ts_local"].apply(util_loc.elec_rate)
    elec_kWh = hourly_df["net_grid_kW"].sum()
    if ENABLE_TOU_RATES:
        elec_cost = (hourly_df["net_grid_kW"] * hourly_df["rate_usd_per_kWh"]).sum()
    else:
        elec_cost = elec_kWh * ELECTRIC_FLAT_USD_PER_KWH
    demand_cost = 0.0
    if ENABLE_DEMAND_CHARGE:
        for m in range(1,13):
            demand_cost += util_loc.demand_charge(monthly_peak_kw[m])
    gas_kWh = building["Heating_gas"]
    gas_therm = gas_kWh/29.3
    gas_cost = gas_therm * GAS_USD_PER_THERM
    billing = {
        "elec_kWh": elec_kWh,
        "elec_cost": elec_cost,
        "demand_cost": demand_cost,
        "gas_kWh": gas_kWh,
        "gas_cost": gas_cost,
        "total_cost": elec_cost + demand_cost + gas_cost,
        "monthly_peak_kw": monthly_peak_kw
    }

    mon_df = pd.DataFrame(out_month).T
    mon_df["Total_elec_kWh"] = mon_df[["Heating_elec","Cooling","Lighting","Equipment","Fans"]].sum(axis=1)
    return {"building": building, "building_monthly": mon_df, "hourly": hourly_df, "billing": billing}

# =============================================================================
# 7) SCENARIOS
# =============================================================================

def scenario_definitions():
    return [
        ScenarioParams(
            name="Baseline",
            heat_fuel=BASE_HEAT_FUEL, heat_eff=BASE_HEAT_EFF, cool_COP=BASE_COOL_COP,
            LPD_factor=1.0, occ_sensor=False, daylight=False,
            U_wall_factor=1.0, U_roof_factor=1.0, U_window_factor=1.0, SHGC_new=None,
            ACH_factor=1.0, fan_w_per_m2=BASE_FAN_W_PER_M2,
            use_new_shading=False, economizer=False, DCV=False, ERV=False, VFD=False,
            enable_PV=False, enable_battery=False
        ),
        ScenarioParams(
            name="Lighting Upgrade",
            heat_fuel=BASE_HEAT_FUEL, heat_eff=BASE_HEAT_EFF, cool_COP=BASE_COOL_COP,
            LPD_factor=0.5, occ_sensor=True, daylight=True
        ),
        ScenarioParams(
            name="HVAC Upgrade",
            heat_fuel="heat_pump", heat_eff=3.2, cool_COP=4.0,
            economizer=ENABLE_ECONOMIZER or True, DCV=ENABLE_DCV or True, ERV=ENABLE_ERV,
            VFD=True
        ),
        ScenarioParams(
            name="Envelope Upgrade",
            U_wall_factor=0.5, U_roof_factor=0.5, U_window_factor=0.5, SHGC_new=SHGC_RENO,
            use_new_shading=True
        ),
        ScenarioParams(
            name="Infiltration Reduction",
            ACH_factor=0.5
        ),
        ScenarioParams(
            name="All Combined",
            heat_fuel="heat_pump", heat_eff=3.2, cool_COP=4.0,
            LPD_factor=0.5, occ_sensor=True, daylight=True,
            U_wall_factor=0.5, U_roof_factor=0.5, U_window_factor=0.5, SHGC_new=SHGC_RENO,
            ACH_factor=0.5, fan_w_per_m2=0.3,
            use_new_shading=True, economizer=True, DCV=True, ERV=ENABLE_ERV, VFD=True
        ),
        ScenarioParams(
            name="All + PV+Storage",
            heat_fuel="heat_pump", heat_eff=3.2, cool_COP=4.0,
            LPD_factor=0.5, occ_sensor=True, daylight=True,
            U_wall_factor=0.5, U_roof_factor=0.5, U_window_factor=0.5, SHGC_new=SHGC_RENO,
            ACH_factor=0.5, fan_w_per_m2=0.3,
            use_new_shading=True, economizer=True, DCV=True, ERV=ENABLE_ERV, VFD=True,
            enable_PV=True, enable_battery=True
        )
    ]

# =============================================================================
# 8) REPORTING / PLOTS
# =============================================================================

def kwh_to_kbtu(kwh: float)->float: return 3.412 * kwh
def m2_to_ft2(m2: float)->float: return m2 * 10.7639

def write_summary(results: Dict[str, Dict], zones: List[Zone]):
    floor_area = sum(z.area_m2 for z in zones)
    base = results["Baseline"]["building"]; base_bill = results["Baseline"]["billing"]
    base_elec = base_bill["elec_kWh"]; base_gas  = base_bill["gas_kWh"]
    base_total_kWh = base_elec + base_gas; base_cost = base_bill["total_cost"]

    lines=[]
    lines.append(f"=== School Retrofit Energy Model Summary (Local TZ: {LOCAL_TZ}) ===")
    lines.append(f"Total Floor Area: {floor_area:.0f} m²  ({m2_to_ft2(floor_area):.0f} ft²)")
    lines.append("")
    lines.append(f"Baseline: Elec={base_elec:,.0f} kWh, Gas={base_gas:,.0f} kWh, Total={base_total_kWh:,.0f} kWh, "
                 f"Cost=${base_cost:,.0f}")
    EUI_kWh_m2 = base_total_kWh/floor_area
    EUI_kBtu_ft2 = kwh_to_kbtu(base_total_kWh)/m2_to_ft2(floor_area)
    lines.append(f"  EUI: {EUI_kBtu_ft2:.1f} kBtu/ft²·yr ({EUI_kWh_m2:.0f} kWh/m²·yr)")
    base_CO2_t = (base_elec*ELEC_EMISSIONS_KG_PER_KWH + base_gas*GAS_EMISSIONS_KG_PER_KWH)/1000.0
    lines.append(f"  CO₂: {base_CO2_t:.1f} metric tons/yr")
    lines.append("")

    for name, out in results.items():
        if name=="Baseline": continue
        b = out["building"]; bill = out["billing"]
        elec=bill["elec_kWh"]; gas=bill["gas_kWh"]; tot=elec+gas; cost=bill["total_cost"]
        CO2_t = (elec*ELEC_EMISSIONS_KG_PER_KWH + gas*GAS_EMISSIONS_KG_PER_KWH)/1000.0
        save_kWh = base_total_kWh - tot
        save_pct = save_kWh/base_total_kWh*100.0 if base_total_kWh>0 else 0
        save_cost = base_cost - cost
        capex = 0.0
        if "Lighting" in name: capex += CAPEX["Lighting Upgrade"]
        if "HVAC" in name: capex += CAPEX["HVAC Upgrade"]
        if "Envelope" in name: capex += CAPEX["Envelope Upgrade"]
        if "Infiltration" in name: capex += CAPEX["Infiltration Reduction"]
        if "All Combined" in name:
            capex = CAPEX["All Combined"]
        if "PV+Storage" in name or "PV" in name:
            capex += CAPEX["PV+Battery"]
        payback = (capex/save_cost) if (save_cost>1e-9 and capex>0) else float('inf')
        lines.append(f"{name}: Elec={elec:,.0f} kWh, Gas={gas:,.0f} kWh, Total={tot:,.0f} kWh, Cost=${cost:,.0f}")
        lines.append(f"  Savings: {save_kWh:,.0f} kWh ({save_pct:.1f}%), ${save_cost:,.0f}/yr; "
                     f"Simple Payback: {'∞' if math.isinf(payback) else f'{payback:.1f} yrs'}")
        lines.append(f"  End-Use kWh: Heat_elec={b['Heating_elec']:.0f}, Heat_gas={b['Heating_gas']:.0f}, "
                     f"Cool={b['Cooling']:.0f}, Light={b['Lighting']:.0f}, Equip={b['Equipment']:.0f}, Fans={b['Fans']:.0f}")
        lines.append(f"  PV={b['PV']:.0f} kWh, Battery: chg={b['Battery_chg']:.0f} kWh, dis={b['Battery_dis']:.0f} kWh")
        lines.append(f"  CO₂={CO2_t:.1f} t/yr (Δ={base_CO2_t-CO2_t:+.1f} t/yr)")
        lines.append("")

    with open("summary.txt","w",encoding="utf-8") as f:
        f.write("\n".join(lines))

def plot_scenarios(results: Dict[str, Dict], zones: List[Zone]):
    rows=[]
    for name,out in results.items():
        b=out["building"]
        rows += [
            {"Scenario":name,"End Use":"Heating (elec)","kWh":b["Heating_elec"]},
            {"Scenario":name,"End Use":"Heating (gas)","kWh":b["Heating_gas"]},
            {"Scenario":name,"End Use":"Cooling","kWh":b["Cooling"]},
            {"Scenario":name,"End Use":"Lighting","kWh":b["Lighting"]},
            {"Scenario":name,"End Use":"Equipment","kWh":b["Equipment"]},
            {"Scenario":name,"End Use":"Fans","kWh":b["Fans"]},
        ]
    df=pd.DataFrame(rows)
    sns.set_theme(style="whitegrid")
    plt.figure(figsize=(12,6),dpi=130)
    ax=sns.barplot(data=df, x="Scenario", y="kWh", hue="End Use")
    ax.set_title("Annual Energy by End Use & Scenario")
    ax.set_xlabel(""); ax.set_ylabel("kWh")
    plt.xticks(rotation=20, ha="right")
    plt.tight_layout(); plt.savefig("energy_by_enduse_scenario.png"); plt.close()

def plot_monthly(results: Dict[str, Dict]):
    bmon = results["Baseline"]["building_monthly"].reset_index().rename(columns={"index":"Month"})
    melt = bmon.melt(id_vars="Month", value_vars=["Heating_elec","Heating_gas","Cooling","Lighting","Equipment","Fans"],
                     var_name="End Use", value_name="kWh")
    sns.set_theme(style="whitegrid")
    plt.figure(figsize=(12,5),dpi=130)
    ax=sns.barplot(data=melt, x="Month", y="kWh", hue="End Use")
    ax.set_title("Baseline Monthly End Uses"); ax.set_ylabel("kWh")
    plt.tight_layout(); plt.savefig("baseline_monthly_enduses.png"); plt.close()

def export_hourly(results: Dict[str, Dict]):
    for key in ["Baseline","All Combined","All + PV+Storage"]:
        if key in results:
            hr=results[key]["hourly"].copy()
            hr["ts_local"]=pd.to_datetime(hr["ts_local"])
            hr.to_csv(f"hourly_{key.replace(' ','_')}.csv", index=False)

# =============================================================================
# 9) MAIN
# =============================================================================

def main():
    print("Fetching hourly weather...")
    wx = fetch_hourly_weather(LATITUDE, LONGITUDE, ELEV_M)
    print("Building typical-year (8760h, UTC)...")
    typ = build_typical_year(wx)

    print("Preparing zones (templates -> many)...")
    zones = default_zones()

    print("Simulating scenarios...")
    scenarios = scenario_definitions()
    results={}
    for scen in scenarios:
        print(f"  -> {scen.name}")
        results[scen.name] = simulate(typ, zones, scen)

    print("Writing summary and plots...")
    write_summary(results, zones)
    plot_scenarios(results, zones)
    plot_monthly(results)
    export_hourly(results)
    print("Done. Files written:")
    print("  - summary.txt")
    print("  - energy_by_enduse_scenario.png")
    print("  - baseline_monthly_enduses.png")
    print("  - hourly_Baseline.csv, hourly_All_Combined.csv, hourly_All+PV+Storage.csv (if present)")

if __name__=="__main__":
    main()
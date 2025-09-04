# PyRetFit

# PyRetFit — School Retrofit Energy Model (Hourly)

A lightweight, transparent **Python** alternative for quick, retrofit‑focused energy analysis of **U.S. K‑12 school buildings**.  
It builds a typical‑year weather profile, applies **realistic school schedules**, simulates **HVAC (sensible + latent), ventilation/ERV, lighting with controls, plug loads, envelope + infiltration**, optional **economizer/DCV**, and **on‑site PV + battery**. It outputs annual/monthly results, **EUI**, **CO₂**, **costs/payback**, plots, and hourly CSVs for selected scenarios.

> This is for screening and iteration — not a full EnergyPlus/eQuest replacement. The code is designed to be readable and easy to modify.

---

## 1) Quickstart

**Install**
```bash
pip install meteostat pandas numpy matplotlib seaborn pytz
```

**Run**
```bash
python main.py
```

**Outputs**
- `summary.txt` — totals, EUI, CO₂, savings & payback per scenario
- `energy_by_enduse_scenario.png` — annual end‑use comparison by scenario
- `baseline_monthly_enduses.png` — baseline monthly end uses
- `hourly_Baseline.csv`, `hourly_All_Combined.csv`, `hourly_All+PV+Storage.csv` — hourly results

---

## 2) Where to edit things (map to the code)

Open `main.py` and search for the section headers shown below.

### A) Location, Toggles, Rates, PV/Storage  *(Section “1) USER INPUTS” near the top)*

```python
# ---- Location ----
LATITUDE   = 34.0522
LONGITUDE  = -118.2437
ELEV_M     = 71
LOCAL_TZ   = "America/Los_Angeles"

# ---- Simulation toggles ----
ENABLE_THERMAL_MASS  = False
ENABLE_TOU_RATES     = False
ENABLE_DEMAND_CHARGE = False
ENABLE_PV            = False
ENABLE_BATTERY       = False

# ---- Utility Rates (toggleable) ----
ELECTRIC_FLAT_USD_PER_KWH = 0.12
GAS_USD_PER_THERM         = 0.80
ELEC_EMISSIONS_KG_PER_KWH = 0.45
GAS_EMISSIONS_KG_PER_KWH  = 0.19
TOU_PERIODS = [ ... ]           # fill if ENABLE_TOU_RATES=True
DEMAND_CHARGE_USD_PER_KW = 18.0

# ---- PV & Battery ----
PV_CAPACITY_KW = 100.0
PV_PR          = 0.80
BATTERY_KWH    = 200.0
BATTERY_KW     = 100.0
BATTERY_RTE    = 0.90
BATTERY_KEEP_RESERVE = 0.10
```

> **Tip:** If you enable TOU, add your periods to `TOU_PERIODS` (months, weekdays, start/end hours, rate).

### B) Schedules & Holidays  *(same section)*

```python
CLOSE_WEEKENDS = True  # treat Sat/Sun as closed

# Base building month-by-month hours (Mon–Fri non-holiday).
SCHEDULE = {
    1:  {'start_hour': 8, 'end_hour': 15, 'holidays': "1-5"},
    2:  {'start_hour': 8, 'end_hour': 15, 'holidays': ""},
    ...
}

# Group schedule overrides (apply to many zones by schedule_key)
ZONE_OVERRIDES = {
    "Classroom": {"start_hour": 8, "end_hour": 15},
    "Office":    {"start_hour": 7, "end_hour": 17},
    "Library":   {"start_hour": 8, "end_hour": 16},
    "Kitchen":   {"start_hour": 6, "end_hour": 15},
    "Gym":       {"start_hour": 8, "end_hour": 15},
    "Cafeteria": {"start_hour": 8, "end_hour": 15},
    "Lab":       {"start_hour": 8, "end_hour": 15},
}

# Optional group events (month, day, start_hour, end_hour, schedule_key)
EVENTS = [
    # (2, 7, 19, 21, "Gym"),  # sample evening event
]

# HVAC behavior when unoccupied
UNOCCUPIED_HVAC_MODE = "off"   # or "setback"
```

- **Holidays**: strings like `"1-5, 15, 22-23"` mean those days are fully closed.
- **Group overrides**: use the **schedule key** (e.g., `"Classroom"`, `"Office"`) so all zones in that group share hours.
- **Events**: force **occupied** for that group on specific dates/hours (e.g., evening games in the gym).

### C) Setpoints, Humidity Target, Controls  *(same section)*

```python
HEAT_SET_OCC   = 21.0
COOL_SET_OCC   = 24.5
HEAT_SET_UNOCC = 15.5
COOL_SET_UNOCC = 29.5
INDOOR_RH_TARGET_OCC   = 0.50
INDOOR_RH_TARGET_UNOCC = 0.60

DAYLIGHT_DIM_FACTOR = 0.5
OCC_SENSOR_FACTOR   = 0.9
SHADING_REDUCTION   = 0.35

BASE_HEAT_FUEL = "gas"       # "gas" | "electric" | "heat_pump"
BASE_HEAT_EFF  = 0.80        # AFUE (gas) or COP (electric/HP)
BASE_COOL_COP  = 3.0
BASE_FAN_W_PER_M2 = 0.5

VENT_LPS_PER_PERSON = 7.5
ENABLE_ERV = False
ENABLE_ECONOMIZER = False
ENABLE_DCV = False
```

### D) Zones: **define templates → build many**  *(Section “default_zones()”)*

You’ll find **templates** for common space types and then a block that **replicates** them:

```python
# Templates
classroom_tpl = Zone(name="Classroom_Tpl", schedule_key="Classroom", ...)
office_tpl    = Zone(name="Office_Tpl",    schedule_key="Office",    ...)
library_tpl   = Zone(name="Library_Tpl",   schedule_key="Library",   ...)
kitchen_tpl   = Zone(name="Kitchen_Tpl",   schedule_key="Kitchen",   ...)
gym = Zone(name="Gym_1", schedule_key="Gym", ...)
cafeteria = Zone(name="Cafeteria_1", schedule_key="Cafeteria", ...)
lab_comp  = Zone(name="Lab_Computer_1", schedule_key="Lab", ...)

# Replicate (edit counts here)
zones = []
zones += group(classroom_tpl, 5, "Classroom_A_{n}")
zones += group(classroom_tpl, 3, "Classroom_Interior_{n}",
               A_win_N=0, A_win_E=0, A_win_S=0, A_win_W=0,
               infiltration_ach=1.2, occupants_design=35)
zones += group(office_tpl, 1, "Office_Suite_A_{n}")
zones += group(office_tpl, 1, "Office_Suite_B_{n}", area_m2=100.0, volume_m3=300.0, occupants_design=10)
zones += [ clone_zone(library_tpl, "Library_1") ]
zones += [ clone_zone(kitchen_tpl, "Kitchen_1") ]
zones += [ gym, cafeteria, lab_comp ]
```

**To add more:**  
- More of a type: `zones += group(classroom_tpl, 12, "Classroom_B_{n}")`  
- A variant: `zones += group(classroom_tpl, 4, "Classroom_South_{n}", A_win_S=16.0, SHGC=0.45)`  
- One custom zone: `zones += [ clone_zone(office_tpl, "Front_Office", area_m2=80.0, occupants_design=8) ]`

> Make sure the `schedule_key` for your zones has an entry in `ZONE_OVERRIDES`.

---

## 3) Zone parameters (what they mean)

```python
@dataclass
class Zone:
    name: str                    # unique id for the space
    schedule_key: str            # which schedule group to use (must exist in ZONE_OVERRIDES)
    area_m2: float               # floor area [m²]
    volume_m3: float             # zone air volume [m³]
    U_wall: float                # wall U-value [W/m²·K]
    U_roof: float                # roof U-value [W/m²·K]
    U_window: float              # window U-value [W/m²·K]
    A_win_N/E/S/W: float         # window areas by orientation [m²]
    SHGC: float                  # window solar heat gain coefficient [-]
    infiltration_ach: float      # base infiltration rate [ACH]
    vent_lps_per_person: float   # design ventilation per person [L/s·person]
    occupants_design: int        # design occupants when occupied
    equip_w_per_m2: float        # plug/process density [W/m²]
    LPD_w_per_m2: float          # lighting power density [W/m²]
    shading_existing: bool       # is there existing shading (baseline)?
    shading_new: bool            # is there new shading in retrofit scenarios?
    C_th_J_per_K: float          # optional thermal capacitance (thermal mass) [J/K]
```

**Notes & typicals**  
- *Classrooms*: LPD ~ 10–11 W/m² (fluorescent) → 5–6 W/m² (LED).  
- *Offices*: LPD ~ 7–9 W/m².  
- *Labs/Kitchens*: higher **equip_w_per_m2** and often **infiltration_ach**.  
- *Interior rooms*: set window areas to 0.  
- If you enable **ERV/DCV**, ventilation energy can drop during low occupancy.

---

## 4) Scenarios (what changes)

Defined in `scenario_definitions()`:
- **Baseline** — current conditions (gas heat + DX cooling by default).
- **Lighting Upgrade** — lower LPD, add occupancy/daylight controls.
- **HVAC Upgrade** — heat pumps, higher cooling COP, VFD fans, economizer, DCV (toggles can inherit from top-level flags).
- **Envelope Upgrade** — halves U-values, lower SHGC, enables “new shading” flag.
- **Infiltration Reduction** — halves ACH.
- **All Combined** — combo of the above.
- **All + PV+Storage** — All Combined + PV and battery enabled.

You can edit any scenario’s parameters (COPs, ACH_factor, SHGC, VFD, ERV, DCV, `enable_PV`, `enable_battery`).

---

## 5) Theory & method (how loads are calculated)

### Weather & solar
- **Weather**: Hourly Meteostat for the **last 3 full years**, averaged by `(month, day, hour)` → **8760 typical year** (UTC).
- **Sun fraction**: Weighted blend of station sunshine minutes (`tsun`), inverse cloud cover (`cldc`), and a solar‑geometry daylight flag.
- **GHI proxy**: `GHI ≈ 1000·sin(altitude)·sun_fraction`. GHI is split to **N/E/S/W verticals** with a cosine‑lobe azimuth model; **30% diffuse** shared equally.

### Schedules & occupancy
- Convert each hour to **local time**; apply **SCHEDULE** (months + holidays), **CLOSE_WEEKENDS**, **ZONE_OVERRIDES** by `schedule_key`, and **EVENTS** (hard occupied).

### Envelope & airflows
- **UA** = Σ(U\*A) for walls, roof, and windows (scaled by scenario factors).  
- **Infiltration**: volume flow from ACH; scaled up with wind speed (simple linear factor).  
- **Mechanical ventilation**: `vent_lps_per_person × people`, or demand‑controlled (`DCV`) with actual occupancy; optional **ERV** reduces sensible/latent portions.

### Internal & solar gains
- **People**: 75 W sensible + ~30 W latent/person (constant when occupied).  
- **Lighting**: `LPD × area`, with **OCC_SENSOR_FACTOR** and **DAYLIGHT_DIM_FACTOR** when applicable.  
- **Plug/process**: `equip_w_per_m2 × area` (stochastic diversity optional).  
- **Solar**: `Q_solar = SHGC × shading_factor × Σ(A_orient × G_orient)`

### Sensible/latent load & HVAC
- Indoor air is maintained at setpoint (with neutral deadband).  
- **Sensible**: `Q_env + Q_vent + Q_internal` (W). If positive ⇒ **cooling**, if negative ⇒ **heating**.  
- **Latent**: `ṁ × max(w_out_eff − w_in_target, 0) × h_fg + latent_people`, where `w_out_eff` includes **ERV latent effectiveness** when active.  
- **Economizer**: if sensible cooling is needed **and** `T_out < 18°C`, the sensible part is met with OA (compressors off).  
- **Energy use**:
  - Heating (gas): `input = Q_heat / AFUE`
  - Heating (electric): `kWh = Q_heat / 1000`
  - Heating (heat pump): `kWh = Q_heat / (COP × 1000)`
  - Cooling: `kWh = (Q_cool_sens + Q_cool_lat) / (COP × 1000)`  
  - **Fans**: baseline W/m² when conditioning/occupied; with **VFD**, energy ∝ (flow fraction)³ (cube law).

### PV & Battery
- **PV**: `PV_kW = PV_CAPACITY_KW × PV_PR × sun_fraction`.  
- **Battery dispatch** (simple rules): charge on PV surplus; discharge on TOU peak or to shave demand (respect power and SoC limits; round‑trip efficiency via √RTE).

### Billing, EUI, CO₂
- **Electricity**: flat or **TOU** (per hour); optional **monthly demand charge** on the max hourly kW.  
- **Gas**: convert kWh to therms for cost.  
- **EUI**: site energy per floor area (kBtu/ft²·yr and kWh/m²·yr).  
- **CO₂**: via region‑level `kg/kWh` factors for electricity and gas.

### Limitations
- Simplified solar, airflow, thermal mass (optional), and control logics; hourly timestep; no 3D geometry/shading engine; no coil/plant modeling. Use for **relative savings** and early screening; calibrate when possible.

---

## 6) Validation & calibration (recommended)

- **Compare to utility bills**: annual and monthly error should be reasonable (±10% annual, tighter monthly is better).  
- **Check EUI sanity** against typical schools (order‑of‑magnitude).  
- **Sensitivity tests**: vary U‑values, ACH, LPD, schedules — verify expected trends.  
- **Peak check**: inspect hourly CSVs to see if peaks look reasonable for your climate and schedules.

---

## 7) Extending the model

- **CSV zone inventory**: you can add a loader to read zones from a spreadsheet (ask for example if needed).  
- **Gas vs HP baselines**: mix fuels by setting `BASE_HEAT_FUEL` and scenario heat fuels.  
- **More scenarios**: add items in `scenario_definitions()` — e.g., “ERV Only”, “DCV Only”, “VFD Fans Only”, etc.  
- **Regional emissions**: replace `ELEC_EMISSIONS_KG_PER_KWH` with your grid factor.  
- **TOU**: encode your utility’s periods in `TOU_PERIODS` and set `ENABLE_TOU_RATES=True`.

---

## 8) FAQ / Tips

- **My building runs in summer** → open June/July in `SCHEDULE` and/or adjust `ZONE_OVERRIDES` hours.  
- **Interior rooms** → set all `A_win_* = 0`.  
- **Kitchen exhaust** → higher `infiltration_ach` and/or add event hours earlier in the morning.  
- **Lighting “heating penalty”** → expected: less internal heat in winter can raise heating a bit; net savings typically remain.  
- **Battery not moving much?** → you may be at power/energy limits or not enabling TOU/demand logic; increase `BATTERY_KW/KWH` and enable `ENABLE_TOU_RATES` / `ENABLE_DEMAND_CHARGE`.

---

## 9) Minimal recipe to add zones

1) Go to `default_zones()`  
2) Use the templates and **replicate**:
```python
# 12 new classrooms
zones += group(classroom_tpl, 12, "Classroom_B_{n}")

# 4 south-facing classrooms variant
zones += group(classroom_tpl, 4, "Classroom_South_{n}", A_win_S=16.0, SHGC=0.45)

# One custom office
zones += [ clone_zone(office_tpl, "Front_Office", area_m2=80.0, occupants_design=8) ]
```
3) Confirm the `schedule_key` exists in `ZONE_OVERRIDES` and tweak group hours if needed.

---

## 10) What to edit (quick index)

- **Location & Timezone:** `LATITUDE`, `LONGITUDE`, `ELEV_M`, `LOCAL_TZ` (Section 1)  
- **Toggles:** `ENABLE_*` flags (Section 1)  
- **Rates:** `ELECTRIC_FLAT_USD_PER_KWH`, `TOU_PERIODS`, `DEMAND_CHARGE_USD_PER_KW`, `GAS_USD_PER_THERM` (Section 1)  
- **PV/Storage:** `PV_CAPACITY_KW`, `PV_PR`, `BATTERY_*` (Section 1)  
- **Schedules:** `SCHEDULE`, `ZONE_OVERRIDES`, `EVENTS`, `CLOSE_WEEKENDS`, `UNOCCUPIED_HVAC_MODE` (Section 1 & 3)  
- **Templates & Counts:** inside `default_zones()` (Section 4)  
- **Scenario tweaks:** inside `scenario_definitions()` (Section 7)

---

### License / Attribution
Use freely within your project. If you publish results, please credit **PyRetFit – School Retrofit Energy Model (Hourly)**.

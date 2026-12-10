# Hourly smart-mobility telemetry simulator

This Python 3.11+ simulator generates reproducible, illustrative IoT telemetry for the supplied schema and locations. The assigned calibration window (2026-03-08 through 2026-07-13) informed summary parameters only. Every observation is newly generated from the configured stateful process; calibration rows are never copied or resampled. The model is a hypothesis simulator, not a validated operational model.

## Run

```sh
python3 -B simulator.py --seed 42 --start 2026-07-14 --end 2026-11-18
python3 -B -m unittest -v test_simulator
```

The default timestamp phase is read from config metadata: 946 seconds after UTC midnight (00:15:46), the modal phase observed in the assigned calibration records. Override it with `--timestamp-offset-seconds`. Both date endpoints are inclusive. Repeat `--device-start DEVICE=YYYY-MM-DD` for staggered starts; specify `--config PATH` for another graph and choose a new output path because existing files are preserved. Reproducibility applies to the same Python version, settings, locations and seed.

The CSV is long format: `timestamp_utc,device,bus_stop,metric,value`. Timestamps advance hourly. Every timestamp has an `up` status. Environmental, computing/network, motion, and energy groups have separate configured reporting-state processes that are independent of that status; calibration includes metric reports at some `up=0` timestamps. Within each group, all metrics are omitted together when its reporting state is unavailable. This reproduces calibrated group-level completeness patterns, not a verified device fault topology.

## Devices

| Device | Bus stop | Location | Latitude | Longitude |
| --- | --- | --- | ---: | ---: |
| U01 | 20517 | Washington St at 8th St, Hoboken | 40.74578 | -74.02844 |
| U02 | 21794 | Summit Ave at 18th St, Union City | 40.76552 | -74.03879 |
| U03 | 30326 | Willow Ave at 13th St, Hoboken | 40.75238 | -74.03020 |
| U04 | 20506 | River St at 2nd St, Hoboken | 40.73856 | -74.02828 |
| U05 | 21701 | Bergenline Ave at 45th St, Union City | 40.77925 | -74.02377 |

These are scenario inputs; they do not establish specific deployed equipment or a mapping to a public pilot.

## Executable process graph

```mermaid
flowchart LR
    T["local season and hour"] --> TEMP["ambient temperature"] --> HUM["humidity"]
    WT["shared fleet temperature anomaly"] --> TEMP
    WH["shared fleet humidity anomaly"] --> HUM
    CLOUD["persistent cloud/shade state"] --> LIGHT["ambient light"] --> CHARGE["charge power"]
    ACT["daily activity state"] --> PIR["PIR count"]
    ACT --> LOAD["load power"] --> SOC["battery state"]
    SERVICE["vision service"] --> LOAD
    SERVICE --> COMPUTE["edge compute power"]
    ACT --> COMPUTE --> THERMAL["CPU/GPU temperature"]
    SOC --> VOLT["battery voltage"]
    CHARGE --> SOC
    NETWORK["WWAN counter-like readings"]
    UP["availability status"] --> OUT["emitted status"]
    SERVICE --> OUT
    RG["group reporting states"] --> OUT
```

Each node in [simulator_config.json](simulator_config.json) declares its type, registered `process` mechanism, operation, parents, parameters, initial state and applicable bounds. Metric nodes use `reporting_node` to declare the observation gate; the loader includes this gate in the graph order and emission checks it. `load_graph()` validates the node definitions and topologically sorts them. `records()` evaluates each registered operation in that order using its configured parents and per-node seeded random stream. The graph therefore drives the generated readings; the `test_configured_process_graph_drives_generation` test checks that changing a graph coefficient changes its output.

Operations encode two-state unit availability and grouped sensor reporting; seasonally and diurnally forced ambient temperature with shared fleet weather anomalies; persistent humidity, cloud, activity, compute and network processes; and linked power, battery-state and voltage updates. Solar calculations use New Jersey local civil time with daylight-saving changes, coordinate-specific solar noon, and seasonal solar declination/day length. Device-level site effects and separate random streams allow variation between units under shared solar forcing. These are engineering hypotheses. Coordinates parameterize solar geometry only; they are not used to assert a causal site effect.

## Calibration and parameter basis

The calibration file contains four reporting IDs (D01–D04), not the five scenario IDs (U01–U05); no identity mapping is assumed. Availability transitions resample one of four per-calibration-unit hourly profiles with replacement; their pooled probability of remaining up is about 0.988, and recovery from down is about 0.53. The timestamp phase and per-metric reporting decimal places use the modal values in the calibration export. Reporting precision is applied only when writing a row; process state retains full precision.

Selected persistence coefficients are based on pooled calibration lag-one associations (e.g., about 0.936 for ambient temperature, 0.964 for humidity, 0.893 for light, 0.977 for CPU temperature). Innovation scales for selected channels use the standard deviation of adjacent-hour differences divided by √2 as a rough summary, not a fitted residual model. Charge uses calibration-estimated positive-reading probabilities and positive medians/90th percentiles within light bins (11,654 paired rows), then generates new values from a lognormal distribution; at night the light sensor stays near its calibrated dark offset and modeled charging is nearly always zero. The top charge cap is the observed calibration maximum, an illustrative envelope rather than a device limit. Next SOC (n=11,483) and voltage (n=11,482) use pooled ordinary least-squares fits against prior states and linked power readings. Coefficients and fit residual scales are recorded in node assumptions. These are descriptive predictive fits, not proof of energy causality or device-specific physics. Group reporting-state coverage and missing-to-present transitions are estimated over all calibration timestamps, including those with `up=0`: environmental 97.89%, compute/network 98.06%, energy 95.06%, and motion 97.05%. Reporting-group coverage uses pooled means and between-device spread from the four calibration IDs. Vision-service transition profiles are resampled with replacement from those four IDs; no calibration ID is mapped to a scenario device. For shared weather, values are first summarized as per-device daily medians and then a fleet median. An OLS intercept plus annual sine/cosine terms (365.25-day period) is removed. Daily lag-one persistence is `rho_d = sum(e[t-1]*e[t]) / sum(e[t-1]^2)` and residual marginal spread is `sd_d = sqrt(mean(e^2))`. The hourly conversion is `rho_h = rho_d^(1/24)` and `innovation_sd_h = sd_d * sqrt((1-rho_h^2)/(1-rho_d^2))`, which preserves stationary variance under an AR(1) assumption. These shared terms are predictive residual processes, not weather observations. The v3 light-to-temperature coefficient was removed because its short-window observational fit was unbounded in effect and lacked transfer evidence. WWAN remains a conditional counter-like hypothesis: calibration adjacent readings were nondecreasing about 95.5% of the time, but the dictionary does not clarify cumulative versus interval semantics. Each generated counter starts from a fresh draw and receives newly generated increments, bursts and resets. Activity-to-workload mappings, seasonal waveform, and site-effect distributions remain explicit provisional assumptions because the calibration period and public sources do not identify those physical parameters. See each node's `assumption` field and `calibration_metadata` in the config.

The telemetry dictionary defines field semantics for this experiment. Calibration summaries are observational associations and do not demonstrate causation, sensor accuracy, or transferable parameters. Calibration-derived output timing and decimal formatting describe the supplied export, not a verified device protocol.

## External context and limits

[DOE Solar Radiation Basics](https://www.energy.gov/cmei/systems/solar-radiation-basics) supports the qualitative dependence of solar resource on time, season, location and weather. The equation-of-time, declination, local solar time, and approximate sunrise/sunset calculations follow [NOAA Global Monitoring Laboratory solar-position equations](https://www.gml.noaa.gov/grad/solcalc/solareqns.PDF); they estimate sun timing, not local irradiance. The astronomy calculation uses civil local time and the supplied device coordinates; the daylight-to-lux and cloud relationships remain hypotheses. A [generic Victron MPPT manual](https://www.victronenergy.com/upload/documents/Manual_SmartSolar_MPPT_100-30__100-50/29694-MPPT_solar_charger_manual-pdf-en.pdf) illustrates one controller's state- and stage-dependent charging. [BusPas product specifications](https://buspas.com/technology/technical-specifications/) support application context for optional edge compute, cellular and sensing equipment; [NJ TRANSIT's pilot announcement](https://www.njtransit.com/press-releases/nj-transit-launches-digital-bus-stop-sign-pilot) is deployment context. These sources do not establish installed hardware at the scenario locations or validate this simulator's numerical coefficients.

The tests check schema, graph execution, reproducibility, mappings, bounds and timestamp phase. They do not establish operational accuracy or causal validity. Priority follow-up is to establish WWAN counter semantics, estimate energy-system coefficients with identified battery/controller specifications, and compare predictions against an independently approved validation period.

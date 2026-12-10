"""Seeded hourly telemetry generator with a configurable node and mechanism graph."""

import argparse
import calendar
import csv
import hashlib
import json
import math
import os
import random
import tempfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from graphlib import TopologicalSorter
from pathlib import Path
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parent
UTC = timezone.utc
LOCAL_TZ = ZoneInfo("America/New_York")
DEFAULT_CONFIG = ROOT / "simulator_config.json"
DEFAULT_OUTPUT = ROOT / "data" / "generated" / "telemetry_seed_42.csv"
DEFAULT_TIMESTAMP_OFFSET_SECONDS = 946  # 15:46, measured from assigned calibration timestamps
COLUMNS = ("timestamp_utc", "device", "bus_stop", "metric", "value")
METRICS = {
    "device_temperature": "continuous",
    "device_humidity": "continuous",
    "device_lightsensor": "continuous",
    "device_pir_count": "integer",
    "device_vision_service_running": "binary",
    "edge_compute_power_watts": "continuous",
    "device_cpu_temp_celsius": "continuous",
    "device_gpu_temp_celsius": "continuous",
    "device_memory_free_gb": "continuous",
    "device_wwan_rx_gb": "continuous",
    "device_wwan_tx_gb": "continuous",
    "device_mppt_charge_power": "continuous",
    "device_mppt_load_power": "continuous",
    "device_mppt_battery_remaining_capacity": "continuous",
    "device_mppt_battery_voltage": "continuous",
    "up": "binary",
}


@dataclass(frozen=True)
class Device:
    identifier: str
    stop: str
    location: str
    latitude: float
    longitude: float


DEFAULT_DEVICES = (
    Device("U01", "20517", "Washington St at 8th St, Hoboken", 40.74578, -74.02844),
    Device("U02", "21794", "Summit Ave at 18th St, Union City", 40.76552, -74.03879),
    Device("U03", "30326", "Willow Ave at 13th St, Hoboken", 40.75238, -74.03020),
    Device("U04", "20506", "River St at 2nd St, Hoboken", 40.73856, -74.02828),
    Device("U05", "21701", "Bergenline Ave at 45th St, Union City", 40.77925, -74.02377),
)

Reading = int | float | None
Mechanism = Callable[[dict, tuple[Reading, ...], random.Random, dict], Reading]


def bernoulli(node, parents, rng, context):
    return int(rng.random() < node["probability"])


def copy_parent(node, parents, rng, context):
    value, = parents
    return value


def sample_when_available(node, parents, rng, context):
    available, = parents
    if available != 1:
        return None
    if node["type"] == "binary":
        return bernoulli(node, (), rng)
    low, high = node["range"]
    if node["type"] == "integer":
        return rng.randint(low, high)
    return rng.uniform(low, high)


def process_node(node, parents, rng, context):
    """Evaluate one configured process node; per-node state lives in context."""
    op = node["op"]
    state = context.setdefault(node["name"], node.get("initial", 0.0))
    t = context["timestamp"]
    local = context["local_time"]
    solar = context["solar"]
    p = node.get("parameters", {})
    if op == "markov_availability":
        if "profiles" in p:
            profile_key = node["name"] + "_profile"
            if profile_key not in context:
                context[profile_key] = rng.choice(p["profiles"])
            profile = context[profile_key]
            stay_up, recover = profile["stay_up"], profile["recover"]
        else:
            stay_up, recover = p["stay_up"], p["recover"]
        value = int(rng.random() < (stay_up if state else recover))
    elif op == "fleet_ar1":
        target=p.get("mean",0.0)
        value=target+p["rho"]*(state-target)+rng.gauss(0,p["innovation_sd"])
    elif op == "reporting_gate":
        previous = context.setdefault(node["name"]+"_state", int(node.get("initial", 1)))
        target = context.setdefault(node["name"]+"_target", max(.5, min(1.0, rng.gauss(p["coverage_mean"], p.get("coverage_sd", 0)))))
        failure = p["recover"]*(1-target)/max(target, 1e-6)
        current = int(rng.random() < ((1-failure) if previous else p["recover"]))
        context[node["name"]+"_state"] = current
        value = int(current == 1 and (not parents or parents[0] == 1))
    elif op == "seasonal_temperature":
        doy, hour = local.timetuple().tm_yday, local.hour + local.minute/60
        offset=context.setdefault(node["name"]+"_site",rng.gauss(0,p.get("site_sd",0)))
        target = p["mean"] + offset + p["seasonal_amplitude"] * math.sin(2*math.pi*(doy-p["seasonal_phase"])/365.25) + p["daily_amplitude"]*math.sin(2*math.pi*(hour-p["daily_phase"])/24)
        target += p.get("weather_coefficient",0)*parents[0]
        value = target + p["rho"]*(state-context.get(node["name"]+"_target", target)) + rng.gauss(0,p["innovation_sd"])
        context[node["name"]+"_target"] = target
    elif op == "ar1_target":
        offset=context.setdefault(node["name"]+"_site",rng.gauss(0,p.get("site_sd",0)))
        target = p["mean"] + offset + sum(beta*x for beta,x in zip(p.get("parent_coefficients",[]),parents))
        value = target + p["rho"]*(state-context.get(node["name"]+"_target",target)) + rng.gauss(0,p["innovation_sd"])
        context[node["name"]+"_target"] = target
    elif op == "cloud_state":
        target=p["mean"]
        value=max(p["minimum"],min(p["maximum"],state+p["reversion"]*(target-state)+rng.gauss(0,p["innovation_sd"])))
    elif op == "daily_activity":
        offset=context.setdefault(node["name"]+"_site",rng.gauss(0,p.get("site_sd",0)))
        target=max(0.02,min(0.95,p["mean"]+offset+p["amplitude"]*math.sin(2*math.pi*(local.hour+local.minute/60-p["phase"])/24)))
        value=max(0.02,min(0.95,target+p["rho"]*(state-context.get(node["name"]+"_target",target))+rng.gauss(0,p["innovation_sd"])))
        context[node["name"]+"_target"] = target
    elif op == "daylight":
        daylight=solar["daylight_fraction"]
        gain=context.setdefault(node["name"]+"_gain",rng.uniform(p["site_gain_min"],p["site_gain_max"]))
        value=max(0.0,p.get("dark_offset_lux",0)+p["lux_scale"]*gain*daylight*parents[0]+rng.gauss(0,p["noise_sd"]))
    elif op == "activity_count":
        value=max(0,int(round(p["baseline"]+p["scale"]*parents[0]+rng.gauss(0,p["innovation_sd"]))))
    elif op == "service_state":
        if "profiles" in p:
            profile_key = node["name"] + "_profile"
            if profile_key not in context:
                context[profile_key] = rng.choice(p["profiles"])
            profile = context[profile_key]
            stay_on, recover = profile["stay_on"], profile["recover"]
        else:
            stay_on, recover = p["stay_on"], p["recover"]
        value = int(rng.random() < (stay_on if state else recover))
    elif op == "activity_power":
        target=p["baseline"]+p["activity_scale"]*parents[0]+p["service_scale"]*parents[1]
        value=max(0,state+p["rho"]*(target-state)+rng.gauss(0,p["innovation_sd"]))
    elif op == "solar_charge":
        light=parents[0]
        curve=p["light_charge_curve"]
        bin_spec=next((item for item in curve if item["max_lux"] is None or light <= item["max_lux"]),curve[-1])
        if rng.random() >= bin_spec["probability_positive"]:
            value=0
        else:
            median=max(bin_spec["positive_median_w"],0.5)
            q90=max(bin_spec["positive_q90_w"],median)
            sigma=max(0.05,math.log(q90/median)/1.2816)
            value=min(p.get("observed_max_w",math.inf),math.exp(rng.gauss(math.log(median),sigma)))
    elif op == "battery_soc":
        target=max(p["minimum"],min(p["maximum"],p["intercept"]+p["previous_coefficient"]*state+p["charge_coefficient"]*parents[0]+p["load_coefficient"]*parents[1]+rng.gauss(0,p["innovation_sd"])))
        value=target
    elif op == "battery_voltage":
        value=p["intercept"]+p["previous_coefficient"]*state+p["soc_coefficient"]*parents[0]+p["charge_coefficient"]*parents[1]+p["load_coefficient"]*parents[2]+rng.gauss(0,p["innovation_sd"])
    elif op == "network_volume":
        target=p["baseline"]+p["activity_scale"]*parents[0]
        value=max(0,state+p["rho"]*(target-state)+rng.gauss(0,p["innovation_sd"]))
    elif op == "network_counter":
        if not context.get(node["name"]+"_started"):
            median=p["initial_median_gb"];q90=p["initial_q90_gb"]
            sigma=max(.05,math.log(q90/median)/1.2816)
            value=rng.lognormvariate(math.log(median),sigma)
            context[node["name"]+"_started"]=True
        elif rng.random()<p["reset_probability"]:
            median=p["reset_median_gb"];q90=p["reset_q90_gb"]
            sigma=max(.05,math.log(q90/median)/1.2816)
            value=rng.lognormvariate(math.log(median),sigma)
        else:
            median=p["increment_median_gb"];q90=p["increment_q90_gb"]
            sigma=max(.05,math.log(q90/median)/1.2816)
            increment=rng.lognormvariate(math.log(median),sigma)
            if rng.random()<p["burst_probability"]:
                median=p["burst_median_gb"];q90=p["burst_q90_gb"]
                sigma=max(.05,math.log(q90/median)/1.2816)
                increment+=rng.lognormvariate(math.log(median),sigma)
            value=state+increment
    else:
        raise ValueError(f"unknown process operation {op!r}")
    low, high = node.get("bounds", (None, None))
    if low is not None:
        value = max(low, value)
    if high is not None:
        value = min(high, value)
    if node["type"] == "integer":
        value = int(round(value))
    context[node["name"]] = value
    return value


MECHANISMS: dict[str, Mechanism] = {
    "bernoulli": bernoulli,
    "copy": copy_parent,
    "sample_when_available": sample_when_available,
    "process": process_node,
}
PROCESS_ARITY = {
    "markov_availability": 0, "fleet_ar1": 0, "seasonal_temperature": 1, "ar1_target": None,
    "cloud_state": 0, "daily_activity": 0, "daylight": 1, "activity_count": 1,
    "service_state": 0, "activity_power": 2, "solar_charge": 1,
    "battery_soc": 2, "battery_voltage": 3, "network_volume": 1, "network_counter": 0, "reporting_gate": None,
}


def validate_reading(node, value):
    name = node["name"]
    kind = node["type"]
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"{name} requires a finite numeric reading")
    if kind in ("integer", "binary") and type(value) is not int:
        raise ValueError(f"{name} requires an integer reading")
    if kind == "binary" and value not in (0, 1):
        raise ValueError(f"{name} requires a binary reading")
    low, high = node.get("bounds", (None, None))
    if (low is not None and value < low) or (high is not None and value > high):
        raise ValueError(f"{name} reading {value} is outside its configured bounds")


def load_graph(path):
    entries = json.loads(path.read_text(encoding="utf-8"))["nodes"]
    nodes = {entry["name"]: entry for entry in entries}
    if len(nodes) != len(entries):
        raise ValueError("Graph contains duplicate node names")
    parents_by_node = {}
    for metric, kind in METRICS.items():
        if metric not in nodes or nodes[metric]["type"] != kind:
            raise ValueError(f"Graph requires metric {metric} with type {kind}")
    for name, node in nodes.items():
        if node.get("scope", "device") not in ("device", "fleet"):
            raise ValueError(f"{name} has invalid scope")
        parents = tuple(node.get("parents", ()))
        graph_parents = parents + ((node["reporting_node"],) if node.get("reporting_node") and node["reporting_node"] not in parents else ())
        if any(parent not in nodes for parent in graph_parents):
            raise ValueError(f"{name} has an unknown parent")
        parents_by_node[name] = graph_parents
        kind, mechanism = node["type"], node["mechanism"]
        if kind not in ("binary", "integer", "continuous"):
            raise ValueError(f"{name} has unknown reading type {kind}")
        if mechanism not in MECHANISMS:
            raise ValueError(f"{name} has unknown mechanism {mechanism}")
        if mechanism == "bernoulli" and (kind != "binary" or parents):
            raise ValueError(f"{name} requires binary type and zero parents")
        if mechanism in ("copy", "sample_when_available") and len(parents) != 1:
            raise ValueError(f"{name} requires exactly one parent")
        if mechanism == "sample_when_available" and nodes[parents[0]]["type"] != "binary":
            raise ValueError(f"{name} requires a binary availability parent")
        if mechanism == "copy" and nodes[parents[0]]["type"] != kind:
            raise ValueError(f"{name} requires a parent with the same reading type")
        if kind == "binary" and mechanism in ("bernoulli", "sample_when_available"):
            probability = node["probability"]
            if type(probability) not in (int, float) or not 0 <= probability <= 1:
                raise ValueError(f"{name} requires a probability in [0, 1]")
        if kind != "binary" and mechanism == "sample_when_available":
            low, high = node["range"]
            validate_reading(node, low)
            validate_reading(node, high)
            if low > high:
                raise ValueError(f"{name} requires an ordered sampling range")
        if mechanism == "process" and "op" not in node:
            raise ValueError(f"{name} process mechanism requires an op")
        if mechanism == "process":
            op = node["op"]
            if op not in PROCESS_ARITY:
                raise ValueError(f"{name} has unknown process operation {op!r}")
            arity = PROCESS_ARITY[op]
            if arity is not None and len(parents) != arity:
                raise ValueError(f"{name} operation {op} requires {arity} parents")
            if op == "ar1_target" and len(parents) != len(node["parameters"].get("parent_coefficients", [])):
                raise ValueError(f"{name} parent coefficients must match its parents")
        if name in METRICS and mechanism != "process":
            raise ValueError(f"metric node {name} must use the process mechanism")
        if name in METRICS and name != "up":
            reporting_node=node.get("reporting_node")
            if reporting_node not in nodes or nodes[reporting_node]["type"] != "binary":
                raise ValueError(f"metric node {name} requires a binary reporting_node")
        if node.get("scope") == "fleet" and any(nodes[parent].get("scope", "device") != "fleet" for parent in parents):
            raise ValueError(f"fleet node {name} may only depend on other fleet nodes")
    return tuple(nodes[name] for name in TopologicalSorter(parents_by_node).static_order())


def rng_for(seed, device, node):
    key = f"{seed}:{device.identifier}:{node['name']}".encode("utf-8")
    return random.Random(hashlib.sha256(key).digest())


def solar_context(timestamp, latitude, longitude):
    """Approximate solar time and day length using NOAA's published equations."""
    local=timestamp.astimezone(LOCAL_TZ)
    doy=local.timetuple().tm_yday
    gamma=2*math.pi/(366 if calendar.isleap(local.year) else 365)*(doy-1+(local.hour-12)/24)
    eqtime=229.18*(0.000075+0.001868*math.cos(gamma)-0.032077*math.sin(gamma)-0.014615*math.cos(2*gamma)-0.040849*math.sin(2*gamma))
    decl=(0.006918-0.399912*math.cos(gamma)+0.070257*math.sin(gamma)-0.006758*math.cos(2*gamma)+0.000907*math.sin(2*gamma)-0.002697*math.cos(3*gamma)+0.00148*math.sin(3*gamma))
    lat=math.radians(latitude)
    cos_hour=(math.cos(math.radians(90.833))/(math.cos(lat)*math.cos(decl)))-math.tan(lat)*math.tan(decl)
    cos_hour=max(-1.0,min(1.0,cos_hour))
    day_length=2*math.degrees(math.acos(cos_hour))/15
    utc_offset=local.utcoffset().total_seconds()/3600
    local_minutes=local.hour*60+local.minute+local.second/60
    solar_minutes=(local_minutes+eqtime+4*longitude-60*utc_offset)%1440
    solar_hour=solar_minutes/60
    sunrise=12-day_length/2
    phase=solar_hour-sunrise
    daylight_fraction=max(0.0,math.sin(math.pi*phase/day_length)) if 0<=phase<=day_length else 0.0
    return {"local_time":local,"solar_hour":solar_hour,"day_length_hours":day_length,"daylight_fraction":daylight_fraction}


def load_devices(locations_file=None):
    """Load an optional per-run location assignment; otherwise use the defaults."""
    if locations_file is None:
        return DEFAULT_DEVICES
    devices = []
    with open(locations_file, newline="", encoding="utf-8-sig") as source:
        reader = csv.DictReader(source)
        required = {"device", "latitude", "longitude"}
        if not required.issubset(reader.fieldnames or ()):
            raise ValueError("locations file requires device, latitude, and longitude columns")
        for row in reader:
            devices.append(Device(
                row["device"], row.get("bus_stop", ""), row.get("stop_name", ""),
                float(row["latitude"]), float(row["longitude"]),
            ))
    if len(devices) != 5 or len({d.identifier for d in devices}) != 5:
        raise ValueError("locations file must contain exactly five uniquely named devices")
    return tuple(devices)


def records(graph, seed, start, end, device_starts, devices=DEFAULT_DEVICES,
            timestamp_offset_seconds=DEFAULT_TIMESTAMP_OFFSET_SECONDS) -> Iterator[tuple]:
    evaluators = {d.identifier: {node["name"]: (node, MECHANISMS[node["mechanism"]], rng_for(seed, d, node)) for node in graph} for d in devices}
    states = {d.identifier: {} for d in devices}
    fleet_device=Device("FLEET","","shared local weather",40.75,-74.03)
    fleet_evaluators={node["name"]:(node,MECHANISMS[node["mechanism"]],rng_for(seed,fleet_device,node)) for node in graph if node.get("scope")=="fleet"}
    fleet_state={}
    offset = timedelta(seconds=timestamp_offset_seconds)
    timestamp = datetime.combine(start, time.min, UTC) + offset
    last_hour = datetime.combine(end, time(23), UTC) + offset
    while timestamp <= last_hour:
        formatted = timestamp.isoformat(timespec="seconds").replace("+00:00", "Z")
        fleet_context=fleet_state
        fleet_context["timestamp"]=timestamp
        fleet_solar=solar_context(timestamp,fleet_device.latitude,fleet_device.longitude)
        fleet_context["local_time"]=fleet_solar["local_time"]
        fleet_context["solar"]=fleet_solar
        fleet_values={}
        for node in graph:
            if node.get("scope")!="fleet":
                continue
            parents=tuple(fleet_values[parent] for parent in node.get("parents",()))
            value=fleet_evaluators[node["name"]][1](node,parents,fleet_evaluators[node["name"]][2],fleet_context)
            fleet_values[node["name"]]=value
        for device in devices:
            if timestamp.date() < device_starts.get(device.identifier, start):
                continue
            context = states[device.identifier]
            context["timestamp"] = timestamp
            solar = solar_context(timestamp, device.latitude, device.longitude)
            context["local_time"] = solar["local_time"]
            context["solar"] = solar
            values = dict(fleet_values)
            for node in graph:
                if node.get("scope")=="fleet":
                    continue
                name = node["name"]
                parents = tuple(values[parent] for parent in node.get("parents", ()))
                value = evaluators[device.identifier][name][1](node, parents, evaluators[device.identifier][name][2], context)
                values[name] = value
            for node in graph:
                name = node["name"]
                if name not in METRICS:
                    continue
                if name != "up" and values[node["reporting_node"]] != 1:
                    continue
                value = values[name]
                digits = node.get("reporting_decimals")
                if digits is not None and type(value) is not int:
                    value = round(value, digits)
                validate_reading(node, value)
                yield formatted, device.identifier, device.stop, name, value
        if timestamp == last_hour:
            break
        timestamp += timedelta(hours=1)

def emit_csv(destination, rows):
    writer = csv.writer(destination, lineterminator="\n")
    writer.writerow(COLUMNS)
    count = 0
    for row in rows:
        writer.writerow(row)
        count += 1
    return count


def write_csv(path, rows):
    """Publish a complete new file without overwriting existing data."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", newline="", dir=path.parent
    ) as temporary:
        count = emit_csv(temporary, rows)
        temporary.flush()
        os.link(temporary.name, path)
    return count


def parse_date(raw):
    try:
        result = date.fromisoformat(raw)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a date in YYYY-MM-DD format") from None
    if result.isoformat() != raw:
        raise argparse.ArgumentTypeError("expected a date in YYYY-MM-DD format")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--start", type=parse_date, default="2026-01-01")
    parser.add_argument("--end", type=parse_date, default="2026-11-18")
    parser.add_argument("--timestamp-offset-seconds", type=int, default=None)
    parser.add_argument("--device-start", action="append", default=[], metavar="DEVICE=YYYY-MM-DD")
    parser.add_argument("--locations-file", type=Path, help="CSV assigning five unit IDs to scenario coordinates")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    if args.start > args.end:
        parser.error("--start must be on or before --end")
    try:
        devices = load_devices(args.locations_file)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    device_ids = {device.identifier for device in devices}
    starts = {}
    for entry in args.device_start:
        device, separator, day = entry.partition("=")
        if not separator or device not in device_ids or device in starts:
            parser.error(f"expected one start override per known device, got {entry!r}")
        try:
            starts[device] = parse_date(day)
        except argparse.ArgumentTypeError as error:
            parser.error(f"{device}: {error}")
        if not args.start <= starts[device] <= args.end:
            parser.error(f"{device} start must fall within the fleet date range")
    try:
        graph = load_graph(args.config)
        if args.timestamp_offset_seconds is None:
            metadata = json.loads(args.config.read_text(encoding="utf-8")).get("calibration_metadata", {})
            timestamp_offset = metadata.get("timestamp_offset_seconds", DEFAULT_TIMESTAMP_OFFSET_SECONDS)
        else:
            timestamp_offset = args.timestamp_offset_seconds
        if not 0 <= timestamp_offset < 3600:
            parser.error("--timestamp-offset-seconds must be in [0, 3600)")
        count = write_csv(args.output, records(graph, args.seed, args.start, args.end, starts, devices, timestamp_offset))
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.exit(1, f"telemetry generation failed: {error}\n")
    print(f"Wrote {count:,} readings to {args.output}")


if __name__ == "__main__":
    main()

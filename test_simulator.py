import csv
import io
import math
import unittest
from collections import defaultdict
from datetime import date, datetime, timedelta

from simulator import DEFAULT_CONFIG, emit_csv, load_devices, load_graph, records, solar_context, validate_reading


class SimulatorChecks(unittest.TestCase):
    start = date(2026, 1, 1)
    end = date(2026, 1, 2)
    starts = {"U05": end}
    stops = {"U01": "20517", "U02": "21794", "U03": "30326", "U04": "20506", "U05": "21701"}
    expected_metrics = set("""
        device_temperature device_humidity device_lightsensor device_pir_count
        device_vision_service_running edge_compute_power_watts device_cpu_temp_celsius
        device_gpu_temp_celsius device_memory_free_gb device_wwan_rx_gb device_wwan_tx_gb
        device_mppt_charge_power device_mppt_load_power device_mppt_battery_remaining_capacity
        device_mppt_battery_voltage up
    """.split())

    def setUp(self):
        self.graph = load_graph(DEFAULT_CONFIG)

    def render(self, seed, graph=None):
        buffer = io.StringIO()
        emit_csv(buffer, records(graph or self.graph, seed, self.start, self.end, self.starts))
        return buffer.getvalue()

    def test_schema_dates_and_missingness(self):
        reader = csv.DictReader(io.StringIO(self.render(42)))
        self.assertEqual(
            reader.fieldnames, ["timestamp_utc", "device", "bus_stop", "metric", "value"]
        )
        device_hours = defaultdict(dict)
        for row in reader:
            self.assertEqual(set(row), set(reader.fieldnames))
            self.assertEqual(row["bus_stop"], self.stops[row["device"]])
            timestamp = datetime.fromisoformat(row["timestamp_utc"].replace("Z", "+00:00"))
            self.assertTrue(row["timestamp_utc"].endswith("Z"))
            self.assertEqual((timestamp.minute, timestamp.second, timestamp.microsecond), (15, 46, 0))
            readings = device_hours[row["device"], timestamp]
            self.assertNotIn(row["metric"], readings)
            self.assertTrue(math.isfinite(float(row["value"])))
            readings[row["metric"]] = row["value"]
        expected_hours = {
            (device, datetime.fromisoformat("2026-01-01T00:15:46Z".replace("Z", "+00:00")) + timedelta(hours=hour))
            for device in self.stops
            for hour in range(24 if device == "U05" else 0, 48)
        }
        self.assertEqual(set(device_hours), expected_hours)
        statuses = set()
        group_dropout_seen = False
        for readings in device_hours.values():
            statuses.add(readings["up"])
            self.assertIn("up", readings)
            for group in (
                {"device_temperature", "device_humidity", "device_lightsensor"},
                {"device_mppt_charge_power", "device_mppt_load_power", "device_mppt_battery_remaining_capacity", "device_mppt_battery_voltage"},
                {"device_pir_count"},
            ):
                self.assertTrue(group.isdisjoint(readings) or group.issubset(readings))
                if group.isdisjoint(readings):
                    group_dropout_seen = True
        self.assertEqual(statuses, {"0", "1"})
        self.assertTrue(group_dropout_seen)
        self.assertTrue(any(readings["up"] == "0" and "device_vision_service_running" in readings
                            for readings in device_hours.values()))

    def test_seed_reproducibility(self):
        self.assertEqual(self.render(42), self.render(42))
        self.assertNotEqual(self.render(42), self.render(43))

    def test_configured_process_graph_drives_generation(self):
        from copy import deepcopy

        nodes = deepcopy(self.graph)
        node_map = {node["name"]: node for node in nodes}
        self.assertEqual(node_map["up"]["op"], "markov_availability")
        self.assertEqual(node_map["device_mppt_charge_power"]["parents"], ["device_lightsensor"])
        self.assertEqual(node_map["device_mppt_charge_power"]["reporting_node"], "energy_reporting")
        original = list(records(nodes, 42, self.start, self.end, self.starts))
        for bin_spec in node_map["device_mppt_charge_power"]["parameters"]["light_charge_curve"]:
            bin_spec["positive_median_w"] *= 2
            bin_spec["positive_q90_w"] *= 2
        changed = list(records(nodes, 42, self.start, self.end, self.starts))
        original_charge = [r[4] for r in original if r[3] == "device_mppt_charge_power"]
        changed_charge = [r[4] for r in changed if r[3] == "device_mppt_charge_power"]
        self.assertNotEqual(original_charge, changed_charge)

    def test_local_solar_day_length_is_seasonal(self):
        summer = solar_context(datetime.fromisoformat("2026-06-21T16:00:00+00:00"), 40.75, -74.03)
        winter = solar_context(datetime.fromisoformat("2026-11-18T16:00:00+00:00"), 40.75, -74.03)
        self.assertEqual(summer["local_time"].hour, 12)
        self.assertGreater(summer["day_length_hours"], winter["day_length_hours"])
        self.assertGreater(summer["daylight_fraction"], 0)
        self.assertGreater(winter["daylight_fraction"], 0)

    def test_network_counter_is_persistent_with_resets(self):
        rows = records(self.graph, 42, date(2026, 1, 1), date(2026, 2, 1), {})
        by_device_metric = defaultdict(list)
        for _, device, _, metric, value in rows:
            if metric in {"device_wwan_rx_gb", "device_wwan_tx_gb"}:
                by_device_metric[device, metric].append(value)
        for series in by_device_metric.values():
            decreases = sum(current < previous for previous, current in zip(series, series[1:]))
            self.assertGreater(decreases, 0)
            self.assertLess(decreases / (len(series) - 1), 0.08)
            self.assertTrue(all(value > 0 for value in series))

    def test_physical_bounds_and_types(self):
        limits = {
            "device_humidity": (0, 100),
            "device_lightsensor": (0, math.inf),
            "device_pir_count": (0, math.inf),
            "device_vision_service_running": (0, 1),
            "edge_compute_power_watts": (0, math.inf),
            "device_cpu_temp_celsius": (-273.15, math.inf),
            "device_gpu_temp_celsius": (-273.15, math.inf),
            "device_memory_free_gb": (0, math.inf),
            "device_wwan_rx_gb": (0, math.inf),
            "device_wwan_tx_gb": (0, math.inf),
            "device_mppt_charge_power": (0, math.inf),
            "device_mppt_load_power": (0, math.inf),
            "device_mppt_battery_remaining_capacity": (0, 100),
            "device_mppt_battery_voltage": (0, math.inf),
            "up": (0, 1),
        }
        for _, _, _, metric, value in records(self.graph, 42, self.start, self.end, self.starts):
            low, high = limits.get(metric, (-math.inf, math.inf))
            self.assertLessEqual(low, value)
            self.assertLessEqual(value, high)
            if metric in {"up", "device_vision_service_running", "device_pir_count"}:
                self.assertIs(type(value), int)

    def test_reading_validation_rejects_invalid_values(self):
        nodes = {node["name"]: node for node in self.graph}
        for metric, value in (
            ("device_humidity", 101),
            ("device_pir_count", 1.5),
            ("device_cpu_temp_celsius", -274),
            ("device_wwan_rx_gb", -0.01),
            ("device_temperature", math.nan),
            ("up", 2),
        ):
            with self.subTest(metric=metric, value=value), self.assertRaises(ValueError):
                validate_reading(nodes[metric], value)

    def test_location_file_overrides_coordinates_and_stop_mapping(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "locations.csv"
            path.write_text(
                "device,bus_stop,stop_name,latitude,longitude\n"
                + "".join(f"U{i:02d},S{i},Stop {i},40.{i},-74.{i}\n" for i in range(1, 6)),
                encoding="utf-8",
            )
            devices = load_devices(path)
        self.assertEqual(len(devices), 5)
        self.assertEqual(devices[0].stop, "S1")
        self.assertEqual(devices[0].latitude, 40.1)
        self.assertEqual(devices[4].longitude, -74.5)


if __name__ == "__main__":
    unittest.main()

# Smart-Mobility Telemetry Data Dictionary

This dictionary defines the operational meaning of each field for this
experiment.

## Record structure

The dataset is in long format: each row contains one metric observation for one
unit at one timestamp.

| Field | Definition |
| --- | --- |
| `timestamp_utc` | Timestamp of the observation in UTC. |
| `device` | Identifier for one monitored IoT unit. |
| `bus_stop` | Identifier for the transit stop associated with the unit. |
| `metric` | Name of the observed metric. |
| `value` | Numeric value of that metric, interpreted using the definitions below. |

## Metrics

| Metric | Type | Experiment definition | Unit / encoding |
| --- | --- | --- | --- |
| `up` | Binary state | Whether the unit is reporting and available. | `1` = available; `0` = unavailable. |
| `device_vision_service_running` | Binary state | Whether the computer-vision service is running. | `1` = running; `0` = stopped. |
| `device_temperature` | Continuous measurement | Ambient temperature near the unit. | Degrees Celsius (°C). |
| `device_humidity` | Continuous measurement | Relative humidity near the unit. | Percent relative humidity (% RH). |
| `device_lightsensor` | Continuous measurement | Ambient light measured by the unit's light sensor. | Lux (lx). |
| `device_pir_count` | Count | Number of motion events reported by the PIR sensor for the observation interval. | Events per observation interval. |
| `edge_compute_power_watts` | Continuous measurement | Electrical power used by the edge-computing subsystem. | Watts (W). |
| `device_cpu_temp_celsius` | Continuous measurement | CPU temperature. | Degrees Celsius (°C). |
| `device_gpu_temp_celsius` | Continuous measurement | GPU temperature. | Degrees Celsius (°C). |
| `device_memory_free_gb` | Continuous measurement | Free memory available to the device. | Gigabytes (GB). |
| `device_wwan_rx_gb` | Data volume | Mobile-network data received by the unit. | Gigabytes (GB). |
| `device_wwan_tx_gb` | Data volume | Mobile-network data sent by the unit. | Gigabytes (GB). |
| `device_mppt_charge_power` | Continuous measurement | Electrical power delivered through the MPPT charging path to the battery. | Watts (W). |
| `device_mppt_load_power` | Continuous measurement | Electrical power drawn by loads connected to the MPPT load path. | Watts (W). |
| `device_mppt_battery_remaining_capacity` | Battery state estimate | Estimated fraction of battery charge remaining. | Percent (%); used as an SOC proxy in this experiment. |
| `device_mppt_battery_voltage` | Continuous measurement | Battery terminal voltage reported by the MPPT system. | Volts (V). |

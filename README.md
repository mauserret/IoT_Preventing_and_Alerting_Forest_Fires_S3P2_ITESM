# Forest Fire Early-Warning Node (IoT)

Coursework project for the IoT class at Tecnológico de Monterrey (ITESM). An ESP32 reads temperature, humidity, smoke, air quality and CO in a forest, a Raspberry Pi stores and evaluates the data, and a Telegram bot alerts when fire risk is high.

- Sensing: AM2302 (DHT22) + MQ-2 (smoke) + MQ-135 (CO2/VOC) + MQ-7 (CO) on an ESP32.
- Edge processing (Hardware): An ESP32 drives a physical logic gate (74HC08/74HC32) for a zero-latency, offline failsafe alarm (LED + buzzer).
- Edge processing (Software): A Raspberry Pi receives readings over MQTT, scores fire risk using an ML model + Local Climate Score, and buffers everything in SQLite.
- Cloud storage: Unsynced readings are uploaded every 30 s to Azure DocumentDB (Cosmos DB for MongoDB vCore).
- Alerts: A separate service sends Telegram messages on ALERTA / CRITICO, plus "back to normal" and "no data" notices.
- No reflashing for tuning: Thresholds, levels, alert rules and sync settings live in `config.json` and apply without a restart.

---

## Contents

1. Architecture
2. Hardware
3. Repository layout
4. How risk is calculated
5. Configuration reference
6. Security notes
7. Known limitations and roadmap

---

## Architecture

Design points:

- Physical Failsafe (Edge Computing). The ESP32 evaluates basic thresholds locally (Temp > 35°C, Gas > 1500) and drives a hardware logic gate. If Wi-Fi drops or the Pi crashes, the physical LED/Buzzer will still sound instantly.
- Store-and-forward. Every reading is written to SQLite first. A thread uploads batches to Azure. If Azure is unreachable, readings wait in SQLite. Synced rows older than 7 days are deleted.
- The alerter only reads `buffer.db`, so a Telegram or alerter problem can never stop data capture.

### MQTT topics and payload

| Topic | Direction | Purpose |
|---|---|---|
| `forest/<device>/readings` | ESP32 → Pi | Readings. The collector subscribes to `forest/+/readings`. |
| `forest/esp32-01/config` | Pi → ESP32 | Retained message with the publish interval in seconds (5 to 3600). |

{"device":"esp32-01","temperature":22.6,"humidity":74.0,"mq2":203,"mq135":277,"mq7":923,"warm":1}

- `temperature` and `humidity` are `null` when the DHT read fails.
- Gas values are raw ADC counts (0 to 4095), not ppm.
- `warm` is `0` during the first 20 minutes after the ESP32 boots. Gas readings are ignored while it is 0.

## Hardware

| Part | Notes |
|---|---|
| ESP32 Dev Module | Drives both the MQTT payload and the physical logic gate. |
| AM2302 (DHT22) | Temperature and humidity. Built-in pull-up. |
| MQ-2, MQ-135, MQ-7 | 5 V heaters. Voltage dividers required for ESP32 ADC. |
| 74HC08 (AND) & 74HC32 (OR) | Physical logic chips for the edge failsafe alarm. |
| Raspberry Pi 4 | Raspberry Pi OS (Debian 13, Python 3.13). |
| Power | Proper 5 V 3 A supply for the Pi. |

### ESP32 pin map

| Sensor / Module | Module pin | ESP32 pin |
|---|---|---|
| AM2302 | + / out / - | 3V3 / D4 (GPIO4) / GND |
| MQ-2 | VCC, GND, AO | VIN (5 V), GND, D34 |
| MQ-135 | VCC, GND, AO | VIN (5 V), GND, D35 |
| MQ-7 | VCC, GND, AO | VIN (5 V), GND, D32 |
| 74HC08 / 74HC32 | IN 1..6 | GPIO 13, 12, 14, 27, 26, 25 |

---

## Repository layout

| File | Purpose |
|---|---|
| `esp32_forest_node.ino` | ESP32 sketch: sampling, MQTT, Blynk, and driving the 74HC logic gates. |
| `secrets.example.h` | Template for `secrets.h` (Wi-Fi, Blynk, Pi IP). |
| `collector.py` | MQTT → risk → SQLite buffer → Azure sync. |
| `risk.py` | Combines the calibrated ML model, Zapopan climate score, physical rule, and gas rules. |
| `gasrise.py` | Pure-Python rise-over-baseline gas detector. |
| `config.py` / `config.json` | Settings loader (hot reload) and the settings file. |
| `alerter.py` | Telegram alert service. `python3 alerter.py --test` sends a test message. |
| `baseline.py` | Clean-air statistics from the buffer. |
| `view_db.py` | Prints the document count and the 3 newest documents in Azure. |
| `EntrenamientoModelo.py` | Trains the Random Forest on the Algerian Forest Fires Dataset. |
| `test_local_risk.py` | Offline test script for the Zapopan climate score and risk logic. |
| `test_gasrise.py` | Offline tests for the rise detector. |
| `collector.service`, `alerter.service` | systemd units. |
| `requirements.txt` | Python packages for the Pi and local dev. |

## How risk is calculated

`risk.py` evaluates in this order:

1. Environmental risk (Context Layer)
   - Physical rule: temperature ≥ 35 °C and humidity ≤ 25 % gives risk 0.85.
   - ML model: A Random Forest trained on the Algerian Forest Fires Dataset (binary target: fire / no fire). Achieved ROC-AUC 1.00 (vs Dummy baseline 0.50) using 5-fold cross-validation.
   - Prior Correction: The ML probability is mathematically shifted (`calibrate_ml`) from Algeria's base rate (`p_train=0.564`) to Zapopan's local base rate (`p_local=0.02`) to avoid false positives.
   - Zapopan Local Score: A deterministic formula (`t_score * h_score`) that evaluates local heat and drought (20°C→0.0, 40°C→1.0; 80% RH→0.0, 10% RH→1.0).
   - Decision: `prob = max(prob_ml, prob_local)`. The system is conservative.
2. Rise-over-baseline gas rule (`gasrise.py`). Each sensor is compared with its own median of the last 60 minutes. A reading is "over" when it is above `ratio × baseline` AND more than `min_delta` counts above it.
3. Absolute safety net (`gas_thresholds`). Very high counts (e.g., MQ-2 > 1500) alert immediately.

Any gas alert or physical rule sets `risk = 1.0` (CRITICO). Otherwise, the environmental risk is used.

| Level | Risk Range | Action |
|---|---|---|
| **CRITICO** | ≥ 0.85 | Alerta inmediata. Telegram se dispara. LED/Buzzer (hardware) se encienden. |
| **PRECAUCION** | ≥ 0.30 | Condiciones de riesgo moderado. Monitoreo continuo. |
| **NORMAL** | < 0.30 | Sin riesgo aparente. |
| *SIN_DATOS* | *N/A* | *Fallo del DHT22 o del modelo. Se registra en Azure, pero no se muestra en la web.* |

---

## Configuration reference

All settings live in `config.json`. The collector, `risk.py` and the alerter re-read the file whenever it changes, with no restart.

| Key | Default | Meaning |
|---|---|---|
| gas_thresholds.mq2 / mq135 / mq7 | 1500 / 1500 / 1500 | Absolute safety net (raw ADC counts) |
| rise.enabled | `true` | Turns the rise rule on or off |
| rise.ratio.mq2 / mq135 / mq7 | 1.5 | Reading must exceed baseline × ratio |
| levels.critico / alerta / precaucion | 0.85 / 0.65 / 0.30 | Risk cut-offs |
| physical_rule.temp_min / rh_max / risk | 35.0 / 25.0 / 0.85 | Heat and dryness rule |
| model.path | `modelo_rf_fuerte.pkl` | Random Forest file (relative path) |
| model.defaults.* | FFMC 85, DMC 50, DC 300, ISI 5 | Inputs the ESP32 cannot measure |

---

## Security notes

- Never commit secrets. `collector.env` (Azure and Telegram), `secrets.h` (Wi-Fi and Blynk), the buffer database and the `.pkl` model files must all be listed in `.gitignore`.
- Mosquitto currently allows anonymous clients, so anyone on the network can read readings. Add a username and password before any real deployment.

---

## Known limitations and roadmap

- ML Model Limitations: The Algerian dataset separates fires perfectly, but the ESP32 only measures 2 of the 8 required features (Temp, RH). The ML remains a context layer; critical alarms rely on the physical logic gate and gas sensors.
- Hardware Redundancy: The physical logic gate (74HC08/32) ensures alarms trigger even if the Wi-Fi drops or the Pi crashes.
- Future Work: Train a local model with data collected directly from the Bosque de la Primavera to eliminate domain shift completely. Integrate solar panels for energy autonomy.
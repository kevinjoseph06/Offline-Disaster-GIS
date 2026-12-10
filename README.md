# Offline-Disaster-GIS

**Offline Geospatial Framework for Disaster Response in Connectivity-Constrained Environments**  
Default Pilot Region: **Wayanad District, Kerala, India** (configurable for multi-region validation such as Colombo, Sri Lanka or The Nilgiris, Tamil Nadu).

## Architecture & Modules
1. **Module 1 — Offline GIS (`backend/config.py`, `backend/gis.py`, `data/`)**: Region-agnostic GeoPackage & GraphML road network (`wayanad`: 15,692 nodes, 35,929 edges) rendered offline via local Leaflet (`frontend/static/vendor/leaflet`) and locally rendered PNG tiles (`data/maps/tiles/`).
2. **Module 2 — Local Decision Support (`backend/db.py`, `frontend/`)**: SQLite-backed shelters, critical resources (hospitals, depots, fire stations, helipads), and hazard reports accessible over local Wi-Fi without Internet.
3. **Module 3 — Hazard-Aware Routing (`backend/routing.py`)**: Side-by-side comparison of:
   - **Approach A**: Conventional binary blocked/unblocked shortest-path routing.
   - **Approach B**: Confidence-weighted, time-decaying hazard routing ($I = c \cdot e^{-\lambda \Delta t}$) with conservative safety floors for high-consequence hazards.
4. **Module 4 — LoRa Communication (`backend/lora_codec.py`, `backend/lora_serial.py`, `hardware/lora_node/`)**: Sequence-numbered compact ASCII packet codec (`<64 bytes`), duplicate-packet suppression (`(node_id, seq)` + payload hash), built-in telemetry simulator, and optional ESP32+LoRa USB Serial gateway listener.
5. **Module 5 — Multi-Region & Hardware Evaluation (`backend/evaluation.py`, `scripts/`, `docs/`, `deploy/`)**: Cross-region O3 comparative benchmark, resource/storage measurement, multi-node LoRa logger, and Raspberry Pi systemd + Wi-Fi AP deployment.

## Pre-Disaster Data Preparation (Layer 1)
1. **Generate offline basemap PNG tiles locally from the GeoPackage (zero Internet required):**
   ```powershell
   .venv\Scripts\python.exe scripts\download_tiles.py --mode local --region wayanad --min-zoom 10 --max-zoom 13
   ```
   *(Optional online XYZ fetch mode: `python scripts/download_tiles.py --mode xyz --region wayanad --min-zoom 10 --max-zoom 13`)*
2. **Download a second validation region dataset while online (e.g. Colombo, Sri Lanka or The Nilgiris, Tamil Nadu):**
   ```powershell
   .venv\Scripts\python.exe scripts\download_region.py --region colombo
   ```
   Once downloaded into `data/colombo/`, select it from the header dropdown or start with `REGION=colombo`.

## Quick Start (Offline / Local Wi-Fi)
```powershell
.venv\Scripts\python.exe -m uvicorn backend.main:app --host 0.0.0.0 --port 8000
```
Open `http://127.0.0.1:8000` on the laptop, or open the printed `http://<LAN-IP>:8000` URL from any tablet/phone on the same Wi-Fi hotspot.

## Raspberry Pi Edge Deployment & Evaluation
- See [`deploy/README.md`](deploy/README.md) for systemd service (`deploy/disaster-gis.service`), Wi-Fi Access Point setup (`disaster.local`), and installer (`deploy/install_pi.sh`).
- Measure storage & CPU/RAM: `python scripts/measure_resource_usage.py --duration 15 --out docs/resource_sample.json`
- Log two-node LoRa tests: `python scripts/multinode_test_log.py --out docs/lora_field_log.csv`
- Evaluation templates: [`docs/hardware_evaluation.md`](docs/hardware_evaluation.md) and [`docs/multinode_test_results.md`](docs/multinode_test_results.md).

## Run Tests
```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

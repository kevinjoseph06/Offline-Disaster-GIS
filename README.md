# Offline-Disaster-GIS

**Offline Geospatial Framework for Disaster Response in Connectivity-Constrained Environments**  
Pilot Region: **Wayanad District, Kerala, India**

## Architecture & Modules
1. **Module 1 — Offline GIS (`backend/gis.py`, `data/`)**: Local GeoPackage & GraphML road network (15,692 nodes, 35,929 road segments) rendered offline via local Leaflet (`frontend/static/vendor/leaflet`).
2. **Module 2 — Local Decision Support (`backend/db.py`, `frontend/`)**: SQLite-backed shelters, critical resources (hospitals, depots, fire stations, helipads), and hazard reports accessible over local Wi-Fi without Internet.
3. **Module 3 — Hazard-Aware Routing (`backend/routing.py`)**: Side-by-side comparison of:
   - **Approach A**: Conventional binary blocked/unblocked shortest-path routing.
   - **Approach B**: Confidence-weighted, time-decaying hazard routing ($I = c \cdot e^{-\lambda \Delta t}$) with conservative safety floors for high-consequence hazards.
4. **Module 4 — LoRa Communication (`backend/lora_codec.py`, `backend/lora_serial.py`, `hardware/lora_node/`)**: Compact ASCII packet codec (`<64 bytes`), built-in telemetry simulator, and optional ESP32+LoRa USB Serial gateway listener.
5. **Module 5 — Evaluation (`backend/evaluation.py`, `tests/`)**: Multi-scenario O3 comparative benchmark and automated test suite.

## Quick Start (Offline / Local Wi-Fi)
```powershell
.venv\Scripts\python.exe -m uvicorn backend.main:app --host 0.0.0.0 --port 8000
```
Open `http://127.0.0.1:8000` on the laptop, or open the printed `http://<LAN-IP>:8000` URL from any tablet/phone on the same Wi-Fi hotspot.

## Run Tests
```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

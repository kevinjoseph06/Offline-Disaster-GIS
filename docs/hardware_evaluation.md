# Hardware & Cost Quantitative Evaluation

> **Note**: Fill in the `Measured` columns only with actual physical hardware/invoice measurements during Phase 11–14 testing.

## 1. Bill of Materials (BOM)

| Component | Model / Spec | Qty | Unit Cost (INR) | Total Cost (INR) |
|---|---|---:|---:|---:|
| Edge SBC | Raspberry Pi 4 Model B (4 GB) *(or Pi 5)* | 1 | _TBD_ | _TBD_ |
| Storage | 32 GB Class-10 microSD Card | 1 | _TBD_ | _TBD_ |
| Power Supply | 5V 3A USB-C Adapter / Power Bank | 1 | _TBD_ | _TBD_ |
| Field MCU + LoRa | ESP32 + SX1278 / SX1276 LoRa Module | 2 | _TBD_ | _TBD_ |
| Antennas | 433 / 865 MHz SMA Whip Antenna | 2 | _TBD_ | _TBD_ |
| **Total Prototype BOM** | | | | **_TBD_** |

## 2. Edge Compute & Storage Metrics

| Metric | Measurement Method | Measured Value |
|---|---|---|
| Dataset Storage Footprint (`data/` + `frontend/`) | `scripts/measure_resource_usage.py` | _Run script & record MB_ |
| Offline Tile Cache Size (`data/maps/tiles/`) | `scripts/measure_resource_usage.py` | _Run script & record MB_ |
| Idle Server RAM (RSS) | `psutil` / `htop` on Pi | _TBD MB_ |
| Peak RAM During Route Calculation | `psutil` / `htop` on Pi | _TBD MB_ |
| Cold Boot to `/health` Ready Time | `systemd-analyze` | _TBD sec_ |
| Power Draw (Idle / Active) | USB Power Meter | _TBD W_ |

## 3. LoRa Telemetry Latency & Delivery Summary

| Metric | Target / Budget | Measured Value |
|---|---|---|
| Compact Packet Size | < 64 bytes | `42–55 bytes` (verified by codec) |
| Backend Decode + DB Sync p50 / p95 | < 50 ms | _Verified in `tests/`_ |
| End-to-End Field -> GIS Sync Latency | < 2.0 s | _Measure via `scripts/multinode_test_log.py`_ |
| Line-of-Sight (LOS) Max Range | — | _TBD m_ |
| Non-Line-of-Sight (NLOS) Range | — | _TBD m_ |

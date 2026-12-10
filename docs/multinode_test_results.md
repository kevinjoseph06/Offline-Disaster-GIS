# Multi-Node LoRa Hardware Field Test Log

## Test Setup
- **Gateway**: ESP32 + LoRa (`hardware/lora_node/gateway_rx.ino`) connected via USB Serial to edge computer running `backend.main:app`.
- **Field Node 1**: Flashed with `NODE_ID = "LORA-01"` (`hardware/lora_node/field_node_tx.ino`).
- **Field Node 2**: Flashed with `NODE_ID = "LORA-02"` (`hardware/lora_node/field_node_tx.ino`).
- **Logger**: `python scripts/multinode_test_log.py --url http://127.0.0.1:8000 --out docs/lora_field_log.csv`

## Range & Packet Delivery Rate (PDR) Trials

| Trial # | Distance (m) | Environment (LOS / NLOS) | Packets Sent (N) | Packets Received | Duplicates Ignored | PDR (%) | Avg RSSI (dBm) | Avg SNR (dB) |
|---:|---:|---|---:|---:|---:|---:|---:|---:|
| 1 | 50 | LOS (Open Ground) | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ |
| 2 | 250 | NLOS (Buildings / Trees) | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ |
| 3 | 500 | NLOS (Hill / Foliage) | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ |
| 4 | 1000+ | Mixed Terrain | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ |

## Concurrent Multi-Node & Failover Test
- **Concurrent operation**: Both `LORA-01` and `LORA-02` transmitting concurrently -> verify both appear in `/api/lora/feed` and `lora_field_log.csv`.
- **Single-node failure**: Power off `LORA-01` mid-test -> confirm `LORA-02` continues delivering packets independently with zero server interruption.
- **Observed Result**: _Record actual observations and timestamps here._

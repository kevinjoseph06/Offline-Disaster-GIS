# ESP32 + LoRa Hardware Bridge

## Sketches
- `field_node_tx.ino`: Field node transmitter sending compact `<64-byte` hazard and shelter packets.
- `gateway_rx.ino`: Laptop-connected USB Serial gateway forwarding packets as `PKT:<payload>|RSSI:<rssi>|SNR:<snr>`.

## Compact Packet Protocol
- **Hazard**: `H|<node_id>|<lat>,<lon>|<type>|<sev>|<conf>|<blocked>[|<note>]`
  - Types: `LS` (landslide), `FL` (flood), `BC` (bridge_collapse), `FT` (fallen_tree), `RD` (road_damage), `DB` (debris)
  - Severity: `C` (critical), `H` (high), `M` (medium), `L` (low)
- **Clear Hazard**: `C|<node_id>|<hazard_id>`
- **Shelter Update**: `S|<node_id>|<shelter_id>|<occ>/<cap>|<O|N|F|X>|<F><W><M>`
- **Resource Update**: `R|<node_id>|<resource_id>|<O|L|U>|<summary>`

## Connecting to the Backend
Install `pyserial` in `.venv` (`pip install pyserial`), plug in the gateway ESP32 via USB, and connect from the **LoRa** tab in the dashboard (or `POST /api/lora/serial/connect`).

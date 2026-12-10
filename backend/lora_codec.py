"""
Compact LoRa packet codec and ingestion pipeline.

Designed for low-bandwidth LoRa SF10-SF12 payloads (< 64 bytes typical):

1. Hazard report:
   H|<node_id>|<lat>,<lon>|<type_code>|<sev_code>|<conf>|<blocked>[|<note>]
   Example (45 bytes):
   H|N01|11.5818,76.1066|LS|C|0.90|1|Mudslide

   Type codes: LS=landslide, FL=flood, BC=bridge_collapse, FT=fallen_tree, RD=road_damage, DB=debris
   Severity codes: C=critical, H=high, M=medium, L=low

2. Clear hazard:
   C|<node_id>|<hazard_id>

3. Shelter status update:
   S|<node_id>|<shelter_id>|<occ>/<cap>|<status_code>|<food><water><med>
   Example (33 bytes):
   S|N02|SH-MEP-02|245/280|N|LAL
   Status codes: O=open, N=near_full, F=full, X=closed
   Supply codes (single char): A=adequate, L=low, C=critical

4. Resource status update:
   R|<node_id>|<resource_id>|<status_code>|<summary>
   Status codes: O=operational, L=limited, U=unavailable
"""

from __future__ import annotations

import time
import uuid
from typing import Any, Callable, Dict

from . import db

HAZARD_CODE_TO_NAME = {
    "LS": "landslide",
    "FL": "flood",
    "BC": "bridge_collapse",
    "FT": "fallen_tree",
    "RD": "road_damage",
    "DB": "debris",
}
HAZARD_NAME_TO_CODE = {v: k for k, v in HAZARD_CODE_TO_NAME.items()}

SEV_CODE_TO_NAME = {
    "C": "critical",
    "H": "high",
    "M": "medium",
    "L": "low",
}
SEV_NAME_TO_CODE = {v: k for k, v in SEV_CODE_TO_NAME.items()}

SHELTER_STATUS_CODE = {
    "O": "open",
    "N": "near_full",
    "F": "full",
    "X": "closed",
}

SUPPLY_CODE = {
    "A": "adequate",
    "L": "low",
    "C": "critical",
}

RESOURCE_STATUS_CODE = {
    "O": "operational",
    "L": "limited",
    "U": "unavailable",
}


def encode_hazard_packet(
    node_id: str,
    lat: float,
    lon: float,
    hazard_type: str = "landslide",
    severity: str = "high",
    confidence: float = 0.85,
    is_blocked: bool = True,
    note: str = "",
) -> str:
    tcode = HAZARD_NAME_TO_CODE.get(hazard_type.lower(), hazard_type[:2].upper())
    scode = SEV_NAME_TO_CODE.get(severity.lower(), severity[:1].upper())
    blk = "1" if is_blocked else "0"
    base = f"H|{node_id}|{lat:.4f},{lon:.4f}|{tcode}|{scode}|{confidence:.2f}|{blk}"
    if note:
        clean_note = note.replace("|", " ").strip()[:24]
        return f"{base}|{clean_note}"
    return base


def parse_compact_packet(raw_payload: str) -> Dict[str, Any]:
    """Parse a compact LoRa ASCII packet into a structured action dictionary."""
    raw = raw_payload.strip()
    if not raw:
        raise ValueError("Empty LoRa payload.")

    parts = [p.strip() for p in raw.split("|")]
    msg_type = parts[0].upper()

    if msg_type == "H":
        if len(parts) < 7:
            raise ValueError("Hazard packet requires at least 7 fields: H|node|lat,lon|type|sev|conf|blocked")
        node_id = parts[1]
        lat_str, lon_str = parts[2].split(",")
        lat, lon = float(lat_str), float(lon_str)
        htype = HAZARD_CODE_TO_NAME.get(parts[3].upper(), parts[3].lower())
        severity = SEV_CODE_TO_NAME.get(parts[4].upper(), parts[4].lower())
        confidence = max(0.0, min(1.0, float(parts[5])))
        is_blocked = parts[6] in {"1", "true", "True", "Y", "y"}
        note = parts[7] if len(parts) > 7 else f"Reported via LoRa node {node_id}"
        return {
            "message_type": "HAZARD",
            "node_id": node_id,
            "lat": lat,
            "lon": lon,
            "hazard_type": htype,
            "severity": severity,
            "confidence": confidence,
            "is_blocked": is_blocked,
            "notes": note,
        }

    if msg_type == "C":
        if len(parts) < 3:
            raise ValueError("Clear packet requires 3 fields: C|node|hazard_id")
        return {
            "message_type": "CLEAR",
            "node_id": parts[1],
            "hazard_id": parts[2],
        }

    if msg_type == "S":
        if len(parts) < 5:
            raise ValueError("Shelter packet requires 5+ fields: S|node|shelter_id|occ/cap|status[|FWM]")
        occ_str, cap_str = parts[3].split("/")
        supplies = parts[5].upper() if len(parts) > 5 and len(parts[5]) >= 3 else "AAA"
        return {
            "message_type": "SHELTER",
            "node_id": parts[1],
            "shelter_id": parts[2],
            "occupancy": int(occ_str),
            "capacity": int(cap_str),
            "status": SHELTER_STATUS_CODE.get(parts[4].upper(), parts[4].lower()),
            "supplies_food": SUPPLY_CODE.get(supplies[0], "adequate"),
            "supplies_water": SUPPLY_CODE.get(supplies[1], "adequate"),
            "supplies_medical": SUPPLY_CODE.get(supplies[2], "adequate"),
        }

    if msg_type == "R":
        if len(parts) < 4:
            raise ValueError("Resource packet requires 4+ fields: R|node|resource_id|status[|summary]")
        return {
            "message_type": "RESOURCE",
            "node_id": parts[1],
            "resource_id": parts[2],
            "status": RESOURCE_STATUS_CODE.get(parts[3].upper(), parts[3].lower()),
            "inventory_summary": parts[4] if len(parts) > 4 else None,
        }

    raise ValueError(f"Unsupported LoRa packet prefix '{msg_type}'. Expected H, C, S, or R.")


def ingest_packet(
    raw_payload: str,
    edge_snapper: Callable[[float, float], Dict[str, Any]],
    rssi: int = -86,
    snr: float = 7.2,
    latency_ms: float = 145.0,
) -> Dict[str, Any]:
    """
    Decode a compact LoRa packet, apply its state change to SQLite, and log telemetry.
    """
    t0 = time.perf_counter()
    parsed = parse_compact_packet(raw_payload)
    msg_type = parsed["message_type"]
    applied_entity: Any = None
    delivery_status = "applied"

    if msg_type == "HAZARD":
        snapped = edge_snapper(parsed["lat"], parsed["lon"])
        applied_entity = db.upsert_hazard(
            {
                "u": snapped["u"],
                "v": snapped["v"],
                "key": snapped["key"],
                "road_name": snapped["road_name"],
                "lat": snapped["lat"],
                "lon": snapped["lon"],
                "hazard_type": parsed["hazard_type"],
                "severity": parsed["severity"],
                "confidence": parsed["confidence"],
                "is_blocked": parsed["is_blocked"],
                "source": "lora",
                "node_id": parsed["node_id"],
                "notes": parsed["notes"],
            }
        )
    elif msg_type == "CLEAR":
        applied_entity = db.clear_hazard(parsed["hazard_id"])
        if not applied_entity:
            delivery_status = "target_not_found"
    elif msg_type == "SHELTER":
        applied_entity = db.update_shelter(
            parsed["shelter_id"],
            {
                "occupancy": parsed["occupancy"],
                "capacity": parsed["capacity"],
                "status": parsed["status"],
                "supplies_food": parsed["supplies_food"],
                "supplies_water": parsed["supplies_water"],
                "supplies_medical": parsed["supplies_medical"],
                "source": f"lora:{parsed['node_id']}",
            },
        )
        if not applied_entity:
            delivery_status = "target_not_found"
    elif msg_type == "RESOURCE":
        updates: Dict[str, Any] = {"status": parsed["status"]}
        if parsed.get("inventory_summary"):
            updates["inventory_summary"] = parsed["inventory_summary"]
        applied_entity = db.update_resource(parsed["resource_id"], updates)
        if not applied_entity:
            delivery_status = "target_not_found"

    proc_ms = (time.perf_counter() - t0) * 1000.0
    total_latency = round(float(latency_ms) + proc_ms, 2)

    packet_log = db.log_field_update(
        {
            "packet_id": f"LORA-{uuid.uuid4().hex[:6].upper()}",
            "source_node": parsed["node_id"],
            "rssi": rssi,
            "snr": snr,
            "message_type": msg_type,
            "raw_payload": raw_payload.strip(),
            "payload_bytes": len(raw_payload.strip().encode("utf-8")),
            "parsed_json": parsed,
            "delivery_status": delivery_status,
            "latency_ms": total_latency,
        }
    )

    return {
        "ok": True,
        "packet": packet_log,
        "parsed": parsed,
        "applied_entity": applied_entity,
    }

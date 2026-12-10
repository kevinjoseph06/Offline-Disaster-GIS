"""
Compact LoRa packet codec and ingestion pipeline with sequence-based duplicate detection.

Designed for low-bandwidth LoRa SF10-SF12 payloads (< 64 bytes typical):

1. Hazard report (sequence-numbered or legacy):
   H|<node_id>|<seq>|<lat>,<lon>|<type_code>|<sev_code>|<conf>|<blocked>[|<note>]
   Example (49 bytes):
   H|N01|103|11.5822,76.1049|LS|C|0.90|1|Mudslide

   Legacy format (without <seq>) is also accepted and deduplicated via payload hash.
   Type codes: LS=landslide, FL=flood, BC=bridge_collapse, FT=fallen_tree, RD=road_damage, DB=debris
   Severity codes: C=critical, H=high, M=medium, L=low

2. Clear hazard:
   C|<node_id>[|<seq>]|<hazard_id>

3. Shelter status update:
   S|<node_id>[|<seq>]|<shelter_id>|<occ>/<cap>|<status_code>|<food><water><med>
   Status codes: O=open, N=near_full, F=full, X=closed
   Supply codes (single char): A=adequate, L=low, C=critical

4. Resource status update:
   R|<node_id>[|<seq>]|<resource_id>|<status_code>|<summary>
   Status codes: O=operational, L=limited, U=unavailable
"""

from __future__ import annotations

import hashlib
import time
import uuid
from typing import Any, Callable, Dict, Optional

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


def _is_int_token(token: str) -> bool:
    return token.isdigit()


def encode_hazard_packet(
    node_id: str,
    lat: float,
    lon: float,
    hazard_type: str = "landslide",
    severity: str = "high",
    confidence: float = 0.85,
    is_blocked: bool = True,
    note: str = "",
    seq: Optional[int] = None,
) -> str:
    tcode = HAZARD_NAME_TO_CODE.get(hazard_type.lower(), hazard_type[:2].upper())
    scode = SEV_NAME_TO_CODE.get(severity.lower(), severity[:1].upper())
    blk = "1" if is_blocked else "0"
    if seq is not None:
        base = f"H|{node_id}|{int(seq)}|{lat:.4f},{lon:.4f}|{tcode}|{scode}|{confidence:.2f}|{blk}"
    else:
        base = f"H|{node_id}|{lat:.4f},{lon:.4f}|{tcode}|{scode}|{confidence:.2f}|{blk}"
    if note:
        clean_note = note.replace("|", " ").strip()[:20]
        return f"{base}|{clean_note}"
    return base


def _compute_dedup_key(node_id: str, msg_type: str, seq: Optional[int], raw_payload: str) -> str:
    if seq is not None:
        return f"{node_id}:SEQ:{seq}"
    digest = hashlib.sha256(raw_payload.strip().encode("utf-8")).hexdigest()[:12]
    return f"{node_id}:{msg_type}:{digest}"


def parse_compact_packet(raw_payload: str) -> Dict[str, Any]:
    """Parse a compact LoRa ASCII packet into a structured action dictionary."""
    raw = raw_payload.strip()
    if not raw:
        raise ValueError("Empty LoRa payload.")

    parts = [p.strip() for p in raw.split("|")]
    msg_type = parts[0].upper()

    if msg_type == "H":
        if len(parts) < 7:
            raise ValueError(
                "Hazard packet requires at least 7 fields: H|node|[seq|]lat,lon|type|sev|conf|blocked"
            )
        node_id = parts[1]
        seq: Optional[int] = None
        offset = 0
        if "," not in parts[2] and _is_int_token(parts[2]):
            seq = int(parts[2])
            offset = 1
        if len(parts) < 7 + offset:
            raise ValueError("Sequence-numbered hazard packet requires 8+ fields.")
        lat_str, lon_str = parts[2 + offset].split(",")
        lat, lon = float(lat_str), float(lon_str)
        htype = HAZARD_CODE_TO_NAME.get(parts[3 + offset].upper(), parts[3 + offset].lower())
        severity = SEV_CODE_TO_NAME.get(parts[4 + offset].upper(), parts[4 + offset].lower())
        confidence = max(0.0, min(1.0, float(parts[5 + offset])))
        is_blocked = parts[6 + offset] in {"1", "true", "True", "Y", "y"}
        note = parts[7 + offset] if len(parts) > 7 + offset else f"Reported via LoRa node {node_id}"
        return {
            "message_type": "HAZARD",
            "node_id": node_id,
            "seq": seq,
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
            raise ValueError("Clear packet requires 3+ fields: C|node|[seq|]hazard_id")
        seq = int(parts[2]) if len(parts) >= 4 and _is_int_token(parts[2]) else None
        offset = 1 if seq is not None else 0
        return {
            "message_type": "CLEAR",
            "node_id": parts[1],
            "seq": seq,
            "hazard_id": parts[2 + offset],
        }

    if msg_type == "S":
        if len(parts) < 5:
            raise ValueError("Shelter packet requires 5+ fields: S|node|[seq|]shelter_id|occ/cap|status[|FWM]")
        seq = int(parts[2]) if len(parts) >= 6 and _is_int_token(parts[2]) else None
        offset = 1 if seq is not None else 0
        occ_str, cap_str = parts[3 + offset].split("/")
        supplies = (
            parts[5 + offset].upper()
            if len(parts) > 5 + offset and len(parts[5 + offset]) >= 3
            else "AAA"
        )
        return {
            "message_type": "SHELTER",
            "node_id": parts[1],
            "seq": seq,
            "shelter_id": parts[2 + offset],
            "occupancy": int(occ_str),
            "capacity": int(cap_str),
            "status": SHELTER_STATUS_CODE.get(parts[4 + offset].upper(), parts[4 + offset].lower()),
            "supplies_food": SUPPLY_CODE.get(supplies[0], "adequate"),
            "supplies_water": SUPPLY_CODE.get(supplies[1], "adequate"),
            "supplies_medical": SUPPLY_CODE.get(supplies[2], "adequate"),
        }

    if msg_type == "R":
        if len(parts) < 4:
            raise ValueError("Resource packet requires 4+ fields: R|node|[seq|]resource_id|status[|summary]")
        seq = int(parts[2]) if len(parts) >= 5 and _is_int_token(parts[2]) else None
        offset = 1 if seq is not None else 0
        return {
            "message_type": "RESOURCE",
            "node_id": parts[1],
            "seq": seq,
            "resource_id": parts[2 + offset],
            "status": RESOURCE_STATUS_CODE.get(parts[3 + offset].upper(), parts[3 + offset].lower()),
            "inventory_summary": parts[4 + offset] if len(parts) > 4 + offset else None,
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
    Decode a compact LoRa packet, deduplicate by (node_id, seq) or content hash,
    apply its state change to SQLite if new, and log telemetry.
    """
    t0 = time.perf_counter()
    parsed = parse_compact_packet(raw_payload)
    msg_type = parsed["message_type"]
    node_id = parsed["node_id"]
    seq = parsed.get("seq")
    dedup_key = _compute_dedup_key(node_id, msg_type, seq, raw_payload)

    is_dup = db.is_duplicate_packet(dedup_key)
    if not is_dup and seq is not None:
        last_seq = db.get_last_seq_for_node(node_id)
        if last_seq is not None and seq <= last_seq:
            is_dup = True

    applied_entity: Any = None
    delivery_status = "duplicate_ignored" if is_dup else "applied"

    if not is_dup:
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
                    "node_id": node_id,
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
                    "source": f"lora:{node_id}",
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
            "source_node": node_id,
            "seq": seq,
            "dedup_key": dedup_key,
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
        "duplicate": is_dup,
        "packet": packet_log,
        "parsed": parsed,
        "applied_entity": applied_entity,
    }

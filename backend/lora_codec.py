"""
Compact LoRa packet codec and ingestion pipeline with boot-epoch & sequence-reset aware deduplication.

Designed for low-bandwidth LoRa SF10-SF12 payloads (< 64 bytes typical):

1. Hazard report (supports optional `<seq>` or `<boot_epoch>:<seq>`):
   H|<node_id>|<epoch>:<seq>|<lat>,<lon>|<type_code>|<sev_code>|<conf>|<blocked>[|<note>]
   Example (51 bytes):
   H|LORA-01|2:1|11.5822,76.1049|LS|C|0.92|1|Mudslide

   Also accepts plain integer `<seq>` (e.g. `H|SIM-01|1|...`) and legacy seq-less format.
   Type codes: LS=landslide, FL=flood, BC=bridge_collapse, FT=fallen_tree, RD=road_damage, DB=debris
   Severity codes: C=critical, H=high, M=medium, L=low

2. Clear hazard:
   C|<node_id>[|<epoch>:<seq> or <seq>]|<hazard_id>

3. Shelter status update:
   S|<node_id>[|<epoch>:<seq> or <seq>]|<shelter_id>|<occ>/<cap>|<status_code>|<food><water><med>
   Status codes: O=open, N=near_full, F=full, X=closed
   Supply codes (single char): A=adequate, L=low, C=critical

4. Resource status update:
   R|<node_id>[|<epoch>:<seq> or <seq>]|<resource_id>|<status_code>|<summary>
   Status codes: O=operational, L=limited, U=unavailable
"""

from __future__ import annotations

import hashlib
import time
import uuid
from typing import Any, Callable, Dict, Optional, Tuple

from . import db

# If a plain seq drops by at least this much below the last applied seq, treat as node reboot.
SEQ_RESET_DROP_THRESHOLD = 5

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


def _parse_seq_token(token: str) -> Optional[Tuple[Optional[int], int]]:
    """Parse '<seq>' or '<boot_epoch>:<seq>' into (boot_epoch, seq), or None if not a seq token."""
    if token.isdigit():
        return None, int(token)
    if ":" in token:
        epoch_s, seq_s = token.split(":", 1)
        if epoch_s.isdigit() and seq_s.isdigit():
            return int(epoch_s), int(seq_s)
    return None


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
    boot_epoch: Optional[int] = None,
) -> str:
    tcode = HAZARD_NAME_TO_CODE.get(hazard_type.lower(), hazard_type[:2].upper())
    scode = SEV_NAME_TO_CODE.get(severity.lower(), severity[:1].upper())
    blk = "1" if is_blocked else "0"
    if seq is not None and boot_epoch is not None:
        seq_part = f"|{int(boot_epoch)}:{int(seq)}"
    elif seq is not None:
        seq_part = f"|{int(seq)}"
    else:
        seq_part = ""
    base = f"H|{node_id}{seq_part}|{lat:.4f},{lon:.4f}|{tcode}|{scode}|{confidence:.2f}|{blk}"
    if note:
        clean_note = note.replace("|", " ").strip()[:20]
        return f"{base}|{clean_note}"
    return base


def _compute_dedup_key(
    node_id: str,
    msg_type: str,
    boot_epoch: Optional[int],
    seq: Optional[int],
    raw_payload: str,
) -> str:
    digest = hashlib.sha256(raw_payload.strip().encode("utf-8")).hexdigest()[:12]
    if boot_epoch is not None and seq is not None:
        return f"{node_id}:E{boot_epoch}:S{seq}"
    if seq is not None:
        return f"{node_id}:SEQ:{seq}:{digest}"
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
                "Hazard packet requires at least 7 fields: H|node|[epoch:seq|]lat,lon|type|sev|conf|blocked"
            )
        node_id = parts[1]
        boot_epoch: Optional[int] = None
        seq: Optional[int] = None
        offset = 0
        if "," not in parts[2]:
            parsed_seq = _parse_seq_token(parts[2])
            if parsed_seq is not None:
                boot_epoch, seq = parsed_seq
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
            "boot_epoch": boot_epoch,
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
            raise ValueError("Clear packet requires 3+ fields: C|node|[epoch:seq|]hazard_id")
        parsed_seq = _parse_seq_token(parts[2]) if len(parts) >= 4 else None
        boot_epoch, seq = parsed_seq if parsed_seq is not None else (None, None)
        offset = 1 if parsed_seq is not None else 0
        return {
            "message_type": "CLEAR",
            "node_id": parts[1],
            "boot_epoch": boot_epoch,
            "seq": seq,
            "hazard_id": parts[2 + offset],
        }

    if msg_type == "S":
        if len(parts) < 5:
            raise ValueError("Shelter packet requires 5+ fields: S|node|[epoch:seq|]shelter_id|occ/cap|status[|FWM]")
        parsed_seq = _parse_seq_token(parts[2]) if len(parts) >= 6 else None
        boot_epoch, seq = parsed_seq if parsed_seq is not None else (None, None)
        offset = 1 if parsed_seq is not None else 0
        occ_str, cap_str = parts[3 + offset].split("/")
        supplies = (
            parts[5 + offset].upper()
            if len(parts) > 5 + offset and len(parts[5 + offset]) >= 3
            else "AAA"
        )
        return {
            "message_type": "SHELTER",
            "node_id": parts[1],
            "boot_epoch": boot_epoch,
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
            raise ValueError("Resource packet requires 4+ fields: R|node|[epoch:seq|]resource_id|status[|summary]")
        parsed_seq = _parse_seq_token(parts[2]) if len(parts) >= 5 else None
        boot_epoch, seq = parsed_seq if parsed_seq is not None else (None, None)
        offset = 1 if parsed_seq is not None else 0
        return {
            "message_type": "RESOURCE",
            "node_id": parts[1],
            "boot_epoch": boot_epoch,
            "seq": seq,
            "resource_id": parts[2 + offset],
            "status": RESOURCE_STATUS_CODE.get(parts[3 + offset].upper(), parts[3 + offset].lower()),
            "inventory_summary": parts[4 + offset] if len(parts) > 4 + offset else None,
        }

    raise ValueError(f"Unsupported LoRa packet prefix '{msg_type}'. Expected H, C, S, or R.")


def _evaluate_duplicate_or_reboot(
    node_id: str,
    boot_epoch: Optional[int],
    seq: Optional[int],
    dedup_key: str,
) -> tuple[bool, bool]:
    """
    Determine (is_duplicate, reboot_detected) for an incoming packet.

    Handles:
    1. Explicit boot_epoch (<epoch>:<seq>): higher epoch resets sequence tracking.
    2. Plain seq without boot_epoch: if seq drops far below the most recently applied
       seq (>= SEQ_RESET_DROP_THRESHOLD), accept as a node reboot / sequence reset.
    3. Recent identical payload / seq replay within window: rejected as duplicate.
    """
    last_pkt = db.get_last_applied_packet_for_node(node_id)

    if seq is not None and last_pkt is not None:
        last_seq = int(last_pkt["seq"])
        last_epoch = last_pkt.get("boot_epoch")

        if boot_epoch is not None and last_epoch is not None:
            if boot_epoch > int(last_epoch):
                return False, True
            if boot_epoch < int(last_epoch):
                return True, False
            if seq <= last_seq:
                return True, False
            return False, False

        # Plain integer seq (or transition to/from boot_epoch)
        if seq <= last_seq:
            if (last_seq - seq) >= SEQ_RESET_DROP_THRESHOLD:
                return False, True
            return True, False

    if db.is_duplicate_packet(dedup_key):
        return True, False

    return False, False


def ingest_packet(
    raw_payload: str,
    edge_snapper: Callable[[float, float], Dict[str, Any]],
    rssi: int = -86,
    snr: float = 7.2,
    latency_ms: float = 145.0,
) -> Dict[str, Any]:
    """
    Decode a compact LoRa packet, deduplicate while handling node reboots/seq resets,
    apply its state change to SQLite if new, and log telemetry.
    """
    t0 = time.perf_counter()
    parsed = parse_compact_packet(raw_payload)
    msg_type = parsed["message_type"]
    node_id = parsed["node_id"]
    boot_epoch = parsed.get("boot_epoch")
    seq = parsed.get("seq")
    dedup_key = _compute_dedup_key(node_id, msg_type, boot_epoch, seq, raw_payload)

    is_dup, reboot_detected = _evaluate_duplicate_or_reboot(
        node_id=node_id,
        boot_epoch=boot_epoch,
        seq=seq,
        dedup_key=dedup_key,
    )

    applied_entity: Any = None
    delivery_status = "duplicate_ignored" if is_dup else ("applied_reboot_reset" if reboot_detected else "applied")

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
            "boot_epoch": boot_epoch,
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
        "reboot_detected": reboot_detected,
        "packet": packet_log,
        "parsed": parsed,
        "applied_entity": applied_entity,
    }

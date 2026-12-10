"""
Local SQLite spatial and operational database for Offline Disaster GIS.

Stores dynamic disaster state:
- Road hazards (with confidence, timestamps, severity, blockage state, source)
- Relief shelters (capacity, occupancy, supplies)
- Critical resources (hospitals, relief depots, fire stations, helipads)
- LoRa / field-update telemetry logs
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import RegionProfile, get_region_profile

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "disaster_gis.db"


def utc_now_iso(offset_hours: float = 0.0) -> str:
    """Return an ISO-8601 UTC timestamp string, optionally shifted by offset_hours."""
    dt = datetime.now(timezone.utc) + timedelta(hours=offset_hours)
    return dt.isoformat()


@contextmanager
def get_conn():
    """Yield a SQLite connection configured with row_factory=sqlite3.Row."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db(seed_defaults: bool = True, region_id: Optional[str] = None) -> None:
    """Create database tables if needed and seed baseline region shelters/resources."""
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS hazards (
                id TEXT PRIMARY KEY,
                u INTEGER,
                v INTEGER,
                key INTEGER DEFAULT 0,
                road_name TEXT DEFAULT 'Unnamed road',
                lat REAL NOT NULL,
                lon REAL NOT NULL,
                hazard_type TEXT NOT NULL,
                severity TEXT NOT NULL DEFAULT 'high',
                confidence REAL NOT NULL DEFAULT 0.8,
                is_blocked INTEGER NOT NULL DEFAULT 1,
                source TEXT NOT NULL DEFAULT 'ui',
                node_id TEXT DEFAULT 'LOCAL-UI',
                notes TEXT DEFAULT '',
                reported_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active'
            );

            CREATE TABLE IF NOT EXISTS shelters (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                location_name TEXT NOT NULL,
                lat REAL NOT NULL,
                lon REAL NOT NULL,
                capacity INTEGER NOT NULL DEFAULT 100,
                occupancy INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'open',
                supplies_food TEXT NOT NULL DEFAULT 'adequate',
                supplies_water TEXT NOT NULL DEFAULT 'adequate',
                supplies_medical TEXT NOT NULL DEFAULT 'adequate',
                contact TEXT DEFAULT '',
                source TEXT NOT NULL DEFAULT 'seed',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS resources (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                location_name TEXT NOT NULL,
                lat REAL NOT NULL,
                lon REAL NOT NULL,
                status TEXT NOT NULL DEFAULT 'operational',
                inventory_summary TEXT DEFAULT '',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS field_updates (
                id TEXT PRIMARY KEY,
                packet_id TEXT NOT NULL,
                source_node TEXT NOT NULL,
                boot_epoch INTEGER,
                seq INTEGER,
                dedup_key TEXT,
                rssi INTEGER DEFAULT -85,
                snr REAL DEFAULT 7.5,
                message_type TEXT NOT NULL,
                raw_payload TEXT NOT NULL,
                payload_bytes INTEGER NOT NULL,
                parsed_json TEXT NOT NULL,
                delivery_status TEXT NOT NULL DEFAULT 'received',
                latency_ms REAL DEFAULT 0.0,
                received_at TEXT NOT NULL
            );
            """
        )
        # Safe forward-migration for pre-existing databases lacking boot_epoch / seq / dedup_key
        cols = {row[1] for row in conn.execute("PRAGMA table_info(field_updates)").fetchall()}
        if "boot_epoch" not in cols:
            conn.execute("ALTER TABLE field_updates ADD COLUMN boot_epoch INTEGER")
        if "seq" not in cols:
            conn.execute("ALTER TABLE field_updates ADD COLUMN seq INTEGER")
        if "dedup_key" not in cols:
            conn.execute("ALTER TABLE field_updates ADD COLUMN dedup_key TEXT")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_field_updates_dedup ON field_updates(dedup_key, received_at)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_field_updates_node_seq ON field_updates(source_node, seq)"
        )

    if seed_defaults:
        ensure_baseline_shelters_and_resources(region_id=region_id)


def ensure_baseline_shelters_and_resources(
    region_id: Optional[str] = None,
    force_replace: bool = False,
) -> None:
    """Seed baseline shelters and resources from the active RegionProfile."""
    profile: RegionProfile = get_region_profile(region_id)
    now = utc_now_iso()
    with get_conn() as conn:
        if force_replace:
            conn.execute("DELETE FROM shelters")
            conn.execute("DELETE FROM resources")

        shelter_count = conn.execute("SELECT COUNT(*) FROM shelters").fetchone()[0]
        if shelter_count == 0:
            for item in profile.default_shelters:
                conn.execute(
                    """
                    INSERT INTO shelters (
                        id, name, location_name, lat, lon, capacity, occupancy,
                        status, supplies_food, supplies_water, supplies_medical,
                        contact, source, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'seed', ?)
                    """,
                    (
                        item["id"],
                        item["name"],
                        item["location_name"],
                        item["lat"],
                        item["lon"],
                        item["capacity"],
                        item["occupancy"],
                        item["status"],
                        item["supplies_food"],
                        item["supplies_water"],
                        item["supplies_medical"],
                        item["contact"],
                        now,
                    ),
                )

        res_count = conn.execute("SELECT COUNT(*) FROM resources").fetchone()[0]
        if res_count == 0:
            for item in profile.default_resources:
                conn.execute(
                    """
                    INSERT INTO resources (
                        id, name, category, location_name, lat, lon,
                        status, inventory_summary, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item["id"],
                        item["name"],
                        item["category"],
                        item["location_name"],
                        item["lat"],
                        item["lon"],
                        item["status"],
                        item["inventory_summary"],
                        now,
                    ),
                )


def list_hazards(include_cleared: bool = False) -> List[Dict[str, Any]]:
    """Return stored hazard reports ordered newest first."""
    with get_conn() as conn:
        if include_cleared:
            rows = conn.execute(
                "SELECT * FROM hazards ORDER BY reported_at DESC"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM hazards WHERE status = 'active' ORDER BY reported_at DESC"
            ).fetchall()
    return [dict(r) for r in rows]


def get_hazard(hazard_id: str) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM hazards WHERE id = ?", (hazard_id,)
        ).fetchone()
    return dict(row) if row else None


def upsert_hazard(data: Dict[str, Any]) -> Dict[str, Any]:
    """Insert or update a hazard record and return the saved row."""
    now = utc_now_iso()
    hazard_id = data.get("id") or f"HZ-{uuid.uuid4().hex[:8].upper()}"
    reported_at = data.get("reported_at") or now
    confidence = max(0.0, min(1.0, float(data.get("confidence", 0.8))))
    is_blocked = 1 if data.get("is_blocked", True) else 0
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO hazards (
                id, u, v, key, road_name, lat, lon, hazard_type, severity,
                confidence, is_blocked, source, node_id, notes,
                reported_at, updated_at, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                u = excluded.u,
                v = excluded.v,
                key = excluded.key,
                road_name = excluded.road_name,
                lat = excluded.lat,
                lon = excluded.lon,
                hazard_type = excluded.hazard_type,
                severity = excluded.severity,
                confidence = excluded.confidence,
                is_blocked = excluded.is_blocked,
                source = excluded.source,
                node_id = excluded.node_id,
                notes = excluded.notes,
                reported_at = excluded.reported_at,
                updated_at = excluded.updated_at,
                status = excluded.status
            """,
            (
                hazard_id,
                data.get("u"),
                data.get("v"),
                int(data.get("key", 0)),
                data.get("road_name") or "Unnamed road",
                float(data["lat"]),
                float(data["lon"]),
                data.get("hazard_type", "landslide"),
                data.get("severity", "high"),
                confidence,
                is_blocked,
                data.get("source", "ui"),
                data.get("node_id", "LOCAL-UI"),
                data.get("notes", ""),
                reported_at,
                now,
                data.get("status", "active"),
            ),
        )
    saved = get_hazard(hazard_id)
    assert saved is not None
    return saved


def clear_hazard(hazard_id: str) -> Optional[Dict[str, Any]]:
    now = utc_now_iso()
    with get_conn() as conn:
        conn.execute(
            "UPDATE hazards SET status = 'cleared', is_blocked = 0, updated_at = ? WHERE id = ?",
            (now, hazard_id),
        )
    return get_hazard(hazard_id)


def delete_hazard(hazard_id: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM hazards WHERE id = ?", (hazard_id,))
        return cur.rowcount > 0


def list_shelters() -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM shelters ORDER BY location_name, name").fetchall()
    return [dict(r) for r in rows]


def update_shelter(shelter_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    now = utc_now_iso()
    with get_conn() as conn:
        existing = conn.execute("SELECT * FROM shelters WHERE id = ?", (shelter_id,)).fetchone()
        if not existing:
            return None
        current = dict(existing)
        occupancy = int(updates.get("occupancy", current["occupancy"]))
        capacity = int(updates.get("capacity", current["capacity"]))
        status = updates.get("status")
        if not status:
            if occupancy >= capacity:
                status = "full"
            elif occupancy >= int(capacity * 0.85):
                status = "near_full"
            else:
                status = "open"
        conn.execute(
            """
            UPDATE shelters SET
                occupancy = ?,
                capacity = ?,
                status = ?,
                supplies_food = ?,
                supplies_water = ?,
                supplies_medical = ?,
                source = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                max(0, occupancy),
                max(1, capacity),
                status,
                updates.get("supplies_food", current["supplies_food"]),
                updates.get("supplies_water", current["supplies_water"]),
                updates.get("supplies_medical", current["supplies_medical"]),
                updates.get("source", current["source"]),
                now,
                shelter_id,
            ),
        )
        row = conn.execute("SELECT * FROM shelters WHERE id = ?", (shelter_id,)).fetchone()
    return dict(row) if row else None


def list_resources() -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM resources ORDER BY category, name").fetchall()
    return [dict(r) for r in rows]


def update_resource(resource_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    now = utc_now_iso()
    with get_conn() as conn:
        existing = conn.execute("SELECT * FROM resources WHERE id = ?", (resource_id,)).fetchone()
        if not existing:
            return None
        current = dict(existing)
        conn.execute(
            """
            UPDATE resources SET status = ?, inventory_summary = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                updates.get("status", current["status"]),
                updates.get("inventory_summary", current["inventory_summary"]),
                now,
                resource_id,
            ),
        )
        row = conn.execute("SELECT * FROM resources WHERE id = ?", (resource_id,)).fetchone()
    return dict(row) if row else None


def is_duplicate_packet(dedup_key: str, window_seconds: int = 300) -> bool:
    """Return True if a packet with the same dedup_key was received within window_seconds."""
    if not dedup_key:
        return False
    cutoff = (datetime.now(timezone.utc) - timedelta(seconds=window_seconds)).isoformat()
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT 1 FROM field_updates
            WHERE dedup_key = ? AND delivery_status != 'duplicate_ignored' AND received_at >= ?
            LIMIT 1
            """,
            (dedup_key, cutoff),
        ).fetchone()
    return row is not None


def get_last_applied_packet_for_node(source_node: str) -> Optional[Dict[str, Any]]:
    """Return the most recently applied (boot_epoch, seq) for source_node, or None."""
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT boot_epoch, seq, dedup_key, received_at FROM field_updates
            WHERE source_node = ? AND seq IS NOT NULL AND delivery_status != 'duplicate_ignored'
            ORDER BY rowid DESC
            LIMIT 1
            """,
            (source_node,),
        ).fetchone()
    return dict(row) if row else None


def get_last_seq_for_node(source_node: str) -> Optional[int]:
    """Return the most recent applied sequence number seen from source_node, or None."""
    last = get_last_applied_packet_for_node(source_node)
    return int(last["seq"]) if last and last["seq"] is not None else None


def log_field_update(entry: Dict[str, Any]) -> Dict[str, Any]:
    now = utc_now_iso()
    rec_id = entry.get("id") or f"PKT-{uuid.uuid4().hex[:8].upper()}"
    parsed = entry.get("parsed_json")
    if not isinstance(parsed, str):
        parsed = json.dumps(parsed or {})
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO field_updates (
                id, packet_id, source_node, boot_epoch, seq, dedup_key, rssi, snr, message_type,
                raw_payload, payload_bytes, parsed_json, delivery_status,
                latency_ms, received_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                rec_id,
                entry.get("packet_id", rec_id),
                entry.get("source_node", "SIM-01"),
                entry.get("boot_epoch"),
                entry.get("seq"),
                entry.get("dedup_key"),
                int(entry.get("rssi", -86)),
                float(entry.get("snr", 7.2)),
                entry.get("message_type", "HAZARD"),
                entry["raw_payload"],
                int(entry.get("payload_bytes", len(entry["raw_payload"].encode("utf-8")))),
                parsed,
                entry.get("delivery_status", "received"),
                float(entry.get("latency_ms", 142.0)),
                entry.get("received_at", now),
            ),
        )
        row = conn.execute("SELECT * FROM field_updates WHERE id = ?", (rec_id,)).fetchone()
    return dict(row)


def list_field_updates(limit: int = 50) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM field_updates ORDER BY received_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    result = []
    for r in rows:
        item = dict(r)
        try:
            item["parsed"] = json.loads(item["parsed_json"])
        except Exception:
            item["parsed"] = {}
        result.append(item)
    return result


def reset_all_dynamic_data(region_id: Optional[str] = None) -> None:
    """Clear hazards and telemetry logs, and restore baseline shelters/resources for region."""
    with get_conn() as conn:
        conn.execute("DELETE FROM hazards")
        conn.execute("DELETE FROM field_updates")
        conn.execute("DELETE FROM shelters")
        conn.execute("DELETE FROM resources")
    ensure_baseline_shelters_and_resources(region_id=region_id, force_replace=True)


def seed_sample_disaster_scenario(edge_snapper, region_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """
    Populate a realistic disaster scenario for the active region (e.g. Wayanad
    or auto-generated corridor hazards for other regions).
    """
    profile = get_region_profile(region_id)
    reset_all_dynamic_data(region_id=profile.id)

    if profile.demo_hazards:
        scenario_specs = [
            {
                "id": h["id"],
                "lat": h["lat"],
                "lon": h["lon"],
                "hazard_type": h["hazard_type"],
                "severity": h["severity"],
                "confidence": h["confidence"],
                "is_blocked": h["is_blocked"],
                "source": h["source"],
                "node_id": h["node_id"],
                "notes": h["notes"],
                "reported_at": utc_now_iso(offset_hours=-float(h.get("age_hours", 0.0))),
            }
            for h in profile.demo_hazards
        ]
    else:
        # Generic demo scenario derived from the region's primary corridor
        slat, slon, elat, elon, label = profile.benchmark_corridors["primary"]
        mid_lat = 0.5 * (slat + elat)
        mid_lon = 0.5 * (slon + elon)
        scenario_specs = [
            {
                "id": f"HZ-{profile.id.upper()}-01",
                "lat": mid_lat,
                "lon": mid_lon,
                "hazard_type": "flood",
                "severity": "critical",
                "confidence": 0.92,
                "is_blocked": 1,
                "source": "lora",
                "node_id": "SIM-01",
                "notes": f"Confirmed blockage along {label}",
                "reported_at": utc_now_iso(offset_hours=-0.3),
            }
        ]

    saved: List[Dict[str, Any]] = []
    for spec in scenario_specs:
        snapped = edge_snapper(spec["lat"], spec["lon"])
        spec["u"] = snapped["u"]
        spec["v"] = snapped["v"]
        spec["key"] = snapped["key"]
        spec["road_name"] = snapped["road_name"]
        spec["lat"] = snapped["lat"]
        spec["lon"] = snapped["lon"]
        saved.append(upsert_hazard(spec))

    # Also log realistic LoRa packets corresponding to the LoRa-sourced hazards
    for idx, item in enumerate(saved, start=1):
        if item["source"] == "lora":
            raw = (
                f"H|{item['node_id']}|{idx}|{item['lat']:.4f},{item['lon']:.4f}|"
                f"{item['hazard_type'][:2].upper()}|{item['severity'][0].upper()}|"
                f"{item['confidence']:.2f}|{item['is_blocked']}"
            )
            log_field_update(
                {
                    "packet_id": item["id"],
                    "source_node": item["node_id"],
                    "seq": idx,
                    "dedup_key": f"{item['node_id']}:SEQ:{idx}",
                    "rssi": -88,
                    "snr": 6.5,
                    "message_type": "HAZARD",
                    "raw_payload": raw,
                    "parsed_json": item,
                    "delivery_status": "applied",
                    "latency_ms": 165.0,
                    "received_at": item["reported_at"],
                }
            )
    return saved

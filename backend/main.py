"""
FastAPI backend for Offline Disaster GIS (Wayanad District).

Provides:
- Offline-first static frontend & Leaflet GIS data endpoints (no Internet required)
- SQLite-backed hazards, shelters, critical resources, and LoRa telemetry logs
- Side-by-side Approach A (Binary) vs Approach B (Confidence-Weighted, Time-Decaying)
  hazard-aware routing and nearest-shelter evacuation routing
- Compact LoRa packet ingestion, simulator helpers, and optional USB Serial gateway bridge
- Automated O3 comparative evaluation benchmark endpoint
"""

from __future__ import annotations

import json
import socket
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

import geopandas as gpd
from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import config, db, evaluation, lora_codec
from .lora_serial import LoRaSerialBridge
from .routing import RoutingEngine, compute_effective_influence

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
TILES_DIR = DATA_DIR / "maps" / "tiles"
FRONTEND_DIR = BASE_DIR / "frontend"
STATIC_DIR = FRONTEND_DIR / "static"

_active_region_id: str = config.DEFAULT_REGION_ID
_engine_cache: Dict[str, RoutingEngine] = {}
_serial_bridge: Optional[LoRaSerialBridge] = None


def get_routing_engine(region_id: Optional[str] = None) -> RoutingEngine:
    rid = (region_id or _active_region_id).strip().lower()
    if rid not in _engine_cache:
        profile = config.get_region_profile(rid)
        _engine_cache[rid] = RoutingEngine(region=profile)
    return _engine_cache[rid]


def get_serial_bridge() -> LoRaSerialBridge:
    global _serial_bridge
    if _serial_bridge is None:
        engine = get_routing_engine()
        _serial_bridge = LoRaSerialBridge(edge_snapper=engine.snap_edge)
    return _serial_bridge


def _detect_local_ips() -> List[str]:
    ips: List[str] = []
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
    except Exception:
        pass
    return ips


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db(seed_defaults=True, region_id=_active_region_id)
    engine = get_routing_engine()
    get_serial_bridge()
    ips = _detect_local_ips()
    print("--------------------------------------------------")
    print(f"OFFLINE DISASTER GIS — {engine.region.region_name.upper()} EDGE SERVER")
    print(f"Road graph loaded: {engine.graph.number_of_nodes()} nodes, {engine.graph.number_of_edges()} edges")
    print("Local URL : http://127.0.0.1:8000")
    for ip in ips:
        print(f"Wi-Fi URL : http://{ip}:8000")
    print("--------------------------------------------------")
    yield
    if _serial_bridge is not None:
        _serial_bridge.disconnect()


app = FastAPI(
    title="Offline Disaster GIS",
    description="Offline-first disaster response and hazard-aware geospatial decision support system for Wayanad.",
    version="2.0.0",
    lifespan=lifespan,
)

# Compress large local GeoJSON responses over Wi-Fi
app.add_middleware(GZipMiddleware, minimum_size=1024)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


# --------------------------------------------------
# PYDANTIC SCHEMAS
# --------------------------------------------------

class HazardCreate(BaseModel):
    lat: float
    lon: float
    hazard_type: str = Field(default="landslide")
    severity: str = Field(default="high")
    confidence: float = Field(default=0.85, ge=0.0, le=1.0)
    is_blocked: bool = True
    source: str = Field(default="ui")
    node_id: str = Field(default="LOCAL-UI")
    notes: str = Field(default="")
    age_hours: float = Field(default=0.0, ge=0.0, le=720.0)


class HazardUpdate(BaseModel):
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    severity: Optional[str] = None
    is_blocked: Optional[bool] = None
    status: Optional[str] = None
    notes: Optional[str] = None


class ShelterUpdate(BaseModel):
    occupancy: Optional[int] = Field(default=None, ge=0)
    capacity: Optional[int] = Field(default=None, ge=1)
    status: Optional[str] = None
    supplies_food: Optional[str] = None
    supplies_water: Optional[str] = None
    supplies_medical: Optional[str] = None


class ResourceUpdate(BaseModel):
    status: Optional[str] = None
    inventory_summary: Optional[str] = None


class RouteCompareRequest(BaseModel):
    start_lat: float
    start_lon: float
    end_lat: float
    end_lon: float
    decay_lambda: float = Field(default=0.12, ge=0.0, le=5.0)
    time_offset_hours: float = Field(default=0.0, ge=0.0, le=168.0)
    risk_alpha: float = Field(default=18.0, ge=0.0, le=100.0)


class NearestShelterRequest(BaseModel):
    start_lat: float
    start_lon: float
    decay_lambda: float = Field(default=0.12, ge=0.0, le=5.0)
    time_offset_hours: float = Field(default=0.0, ge=0.0, le=168.0)


class LoRaIngestRequest(BaseModel):
    raw_payload: str
    rssi: int = -85
    snr: float = 7.5
    latency_ms: float = 140.0


class LoRaEncodeRequest(BaseModel):
    node_id: str = "LORA-01"
    lat: float
    lon: float
    hazard_type: str = "landslide"
    severity: str = "high"
    confidence: float = Field(default=0.85, ge=0.0, le=1.0)
    is_blocked: bool = True
    note: str = ""


class SerialConnectRequest(BaseModel):
    port: str
    baud_rate: int = 115200


class RegionSwitchRequest(BaseModel):
    region_id: str


# --------------------------------------------------
# FRONTEND & SYSTEM ENDPOINTS
# --------------------------------------------------

@app.get("/", include_in_schema=False)
def home():
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "mode": "offline",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/project")
def project_info():
    engine = get_routing_engine()
    return {
        "project": "Offline Disaster GIS",
        "active_region": engine.region.id,
        "pilot_region": f"{engine.region.region_name}, {engine.region.country}",
        "status": "Operational (Offline-First)",
        "graph_nodes": engine.graph.number_of_nodes(),
        "graph_edges": engine.graph.number_of_edges(),
        "modules": [
            "Module 1: Offline GIS (GeoPackage + GraphML + Local Leaflet + Local Tiles)",
            "Module 2: Local Decision-Support App (SQLite + Shelters + Resources)",
            "Module 3: Hazard-Aware Routing (Binary vs Confidence/Time-Decaying)",
            "Module 4: LoRa Telemetry Bridge (Seq-Dedup Codec + Serial + Simulator)",
            "Module 5: Multi-Region O3 Evaluation & Hardware Benchmark Suite",
        ],
    }


@app.get("/api/system/region")
def get_active_region():
    profile = config.get_region_profile(_active_region_id)
    return {
        "active_region": profile.to_summary(),
        "regions": config.list_regions(),
    }


@app.post("/api/system/region")
def switch_active_region(payload: RegionSwitchRequest):
    global _active_region_id
    rid = payload.region_id.strip().lower()
    try:
        profile = config.get_region_profile(rid)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    if not profile.is_available():
        raise HTTPException(
            status_code=400,
            detail=(
                f"Dataset for region '{rid}' not found on disk. "
                f"Run 'python scripts/download_region.py --region {rid}' while online."
            ),
        )

    _active_region_id = rid
    engine = get_routing_engine(rid)
    db.reset_all_dynamic_data(region_id=rid)
    if _serial_bridge is not None:
        _serial_bridge._edge_snapper = engine.snap_edge

    return {
        "switched": True,
        "active_region": profile.to_summary(),
        "regions": config.list_regions(),
    }


@app.get("/api/system/network-info")
def network_info():
    ips = _detect_local_ips()
    return {
        "offline_capable": True,
        "local_urls": ["http://127.0.0.1:8000"] + [f"http://{ip}:8000" for ip in ips],
        "wifi_ips": ips,
        "tiles_cached_count": sum(1 for _ in TILES_DIR.rglob("*.png")) if TILES_DIR.exists() else 0,
    }


# --------------------------------------------------
# GIS DATA LOADING (LOCAL GEOPACKAGES)
# --------------------------------------------------

@lru_cache(maxsize=6)
def load_boundary_geojson(region_id: str) -> Dict[str, Any]:
    profile = config.get_region_profile(region_id)
    path = profile.boundary_path
    if not path.exists():
        raise FileNotFoundError(f"Boundary dataset not found for region '{region_id}'.")
    gdf = gpd.read_file(path)
    cols = [c for c in ["name", "geometry"] if c in gdf.columns]
    gdf = gdf[cols]
    return json.loads(gdf.to_json(drop_id=True))


@lru_cache(maxsize=6)
def load_roads_geojson(region_id: str) -> Dict[str, Any]:
    profile = config.get_region_profile(region_id)
    path = profile.roads_gpkg_path
    if not path.exists():
        raise FileNotFoundError(f"Roads dataset not found for region '{region_id}'.")
    gdf = gpd.read_file(path)
    cols = [c for c in ["u", "v", "key", "highway", "name", "oneway", "length", "geometry"] if c in gdf.columns]
    gdf = gdf[cols]
    return json.loads(gdf.to_json(drop_id=True))


@app.get("/api/map/boundary")
def get_boundary(region: Optional[str] = Query(default=None)):
    rid = (region or _active_region_id).strip().lower()
    return JSONResponse(content=load_boundary_geojson(rid))


@app.get("/api/map/roads")
def get_roads(region: Optional[str] = Query(default=None)):
    rid = (region or _active_region_id).strip().lower()
    return JSONResponse(content=load_roads_geojson(rid))


@app.get("/api/map/towns")
def get_towns(region: Optional[str] = Query(default=None)):
    rid = (region or _active_region_id).strip().lower()
    profile = config.get_region_profile(rid)
    return {"region_id": rid, "towns": profile.towns}


@app.get("/api/map/snap")
def snap_coordinate(lat: float = Query(...), lon: float = Query(...)):
    engine = get_routing_engine()
    return engine.snap_edge(lat, lon)


@app.get("/api/tiles/{z}/{x}/{y}.png", include_in_schema=False)
def get_local_tile(z: int, x: int, y: int):
    """Serve pre-cached local raster tiles if present on disk (never calls internet)."""
    tile_path = TILES_DIR / str(z) / str(x) / f"{y}.png"
    if tile_path.exists():
        return FileResponse(tile_path, media_type="image/png")
    return Response(status_code=204)


# --------------------------------------------------
# HAZARDS API (WITH LIVE DECAY INFLUENCE)
# --------------------------------------------------

def _enrich_hazard(h: Dict[str, Any], decay_lambda: float, time_offset_hours: float) -> Dict[str, Any]:
    metrics = compute_effective_influence(
        h,
        decay_lambda=decay_lambda,
        time_offset_hours=time_offset_hours,
    )
    return {**h, **metrics}


@app.get("/api/hazards")
def get_hazards(
    include_cleared: bool = False,
    decay_lambda: float = Query(0.12, ge=0.0, le=5.0),
    time_offset_hours: float = Query(0.0, ge=0.0, le=168.0),
):
    rows = db.list_hazards(include_cleared=include_cleared)
    enriched = [_enrich_hazard(r, decay_lambda, time_offset_hours) for r in rows]
    return {"hazards": enriched, "count": len(enriched)}


@app.post("/api/hazards")
def create_hazard(payload: HazardCreate):
    engine = get_routing_engine()
    snapped = engine.snap_edge(payload.lat, payload.lon)
    reported_at = db.utc_now_iso(offset_hours=-payload.age_hours)
    saved = db.upsert_hazard(
        {
            "u": snapped["u"],
            "v": snapped["v"],
            "key": snapped["key"],
            "road_name": snapped["road_name"],
            "lat": snapped["lat"],
            "lon": snapped["lon"],
            "hazard_type": payload.hazard_type,
            "severity": payload.severity,
            "confidence": payload.confidence,
            "is_blocked": payload.is_blocked,
            "source": payload.source,
            "node_id": payload.node_id,
            "notes": payload.notes,
            "reported_at": reported_at,
            "status": "active",
        }
    )
    return {"hazard": _enrich_hazard(saved, 0.12, 0.0)}


@app.patch("/api/hazards/{hazard_id}")
def patch_hazard(hazard_id: str, payload: HazardUpdate):
    existing = db.get_hazard(hazard_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Hazard not found.")
    updated_data = dict(existing)
    if payload.confidence is not None:
        updated_data["confidence"] = payload.confidence
    if payload.severity is not None:
        updated_data["severity"] = payload.severity
    if payload.is_blocked is not None:
        updated_data["is_blocked"] = 1 if payload.is_blocked else 0
    if payload.status is not None:
        updated_data["status"] = payload.status
    if payload.notes is not None:
        updated_data["notes"] = payload.notes
    saved = db.upsert_hazard(updated_data)
    return {"hazard": _enrich_hazard(saved, 0.12, 0.0)}


@app.post("/api/hazards/{hazard_id}/clear")
def clear_hazard_endpoint(hazard_id: str):
    cleared = db.clear_hazard(hazard_id)
    if not cleared:
        raise HTTPException(status_code=404, detail="Hazard not found.")
    return {"hazard": _enrich_hazard(cleared, 0.12, 0.0)}


@app.delete("/api/hazards/{hazard_id}")
def remove_hazard(hazard_id: str):
    if not db.delete_hazard(hazard_id):
        raise HTTPException(status_code=404, detail="Hazard not found.")
    return {"deleted": True, "id": hazard_id}


# --------------------------------------------------
# SHELTERS & RESOURCES API
# --------------------------------------------------

@app.get("/api/shelters")
def get_shelters():
    return {"shelters": db.list_shelters()}


@app.patch("/api/shelters/{shelter_id}")
def patch_shelter(shelter_id: str, payload: ShelterUpdate):
    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    updated = db.update_shelter(shelter_id, updates)
    if not updated:
        raise HTTPException(status_code=404, detail="Shelter not found.")
    return {"shelter": updated}


@app.get("/api/resources")
def get_resources():
    return {"resources": db.list_resources()}


@app.patch("/api/resources/{resource_id}")
def patch_resource(resource_id: str, payload: ResourceUpdate):
    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    updated = db.update_resource(resource_id, updates)
    if not updated:
        raise HTTPException(status_code=404, detail="Resource not found.")
    return {"resource": updated}


# --------------------------------------------------
# HAZARD-AWARE ROUTING API (APPROACH A VS APPROACH B)
# --------------------------------------------------

@app.post("/api/route/compare")
def compare_routes_endpoint(payload: RouteCompareRequest):
    engine = get_routing_engine()
    hazards = db.list_hazards(include_cleared=False)
    return engine.compare_routes(
        start_lat=payload.start_lat,
        start_lon=payload.start_lon,
        end_lat=payload.end_lat,
        end_lon=payload.end_lon,
        hazards=hazards,
        decay_lambda=payload.decay_lambda,
        time_offset_hours=payload.time_offset_hours,
        risk_alpha=payload.risk_alpha,
    )


@app.post("/api/route/nearest-shelter")
def nearest_shelter_endpoint(payload: NearestShelterRequest):
    engine = get_routing_engine()
    hazards = db.list_hazards(include_cleared=False)
    shelters = db.list_shelters()
    return engine.route_to_nearest_shelter(
        start_lat=payload.start_lat,
        start_lon=payload.start_lon,
        shelters=shelters,
        hazards=hazards,
        decay_lambda=payload.decay_lambda,
        time_offset_hours=payload.time_offset_hours,
    )


# --------------------------------------------------
# LORA TELEMETRY & SERIAL BRIDGE API
# --------------------------------------------------

@app.post("/api/lora/ingest")
def ingest_lora_packet(payload: LoRaIngestRequest):
    engine = get_routing_engine()
    try:
        return lora_codec.ingest_packet(
            raw_payload=payload.raw_payload,
            edge_snapper=engine.snap_edge,
            rssi=payload.rssi,
            snr=payload.snr,
            latency_ms=payload.latency_ms,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/lora/encode")
def encode_lora_preview(payload: LoRaEncodeRequest):
    pkt = lora_codec.encode_hazard_packet(
        node_id=payload.node_id,
        lat=payload.lat,
        lon=payload.lon,
        hazard_type=payload.hazard_type,
        severity=payload.severity,
        confidence=payload.confidence,
        is_blocked=payload.is_blocked,
        note=payload.note,
    )
    return {
        "raw_payload": pkt,
        "payload_bytes": len(pkt.encode("utf-8")),
    }


@app.get("/api/lora/feed")
def get_lora_feed(limit: int = Query(50, ge=1, le=200)):
    return {"packets": db.list_field_updates(limit=limit)}


@app.get("/api/lora/serial/status")
def serial_status():
    return get_serial_bridge().status()


@app.post("/api/lora/serial/connect")
def serial_connect(payload: SerialConnectRequest):
    try:
        return get_serial_bridge().connect(port=payload.port, baud_rate=payload.baud_rate)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/lora/serial/disconnect")
def serial_disconnect():
    return get_serial_bridge().disconnect()


# --------------------------------------------------
# DEMO SCENARIO & EVALUATION BENCHMARK API
# --------------------------------------------------

@app.post("/api/scenario/load")
def load_sample_scenario():
    engine = get_routing_engine()
    hazards = db.seed_sample_disaster_scenario(
        edge_snapper=engine.snap_edge,
        region_id=_active_region_id,
    )
    return {
        "loaded": True,
        "region_id": _active_region_id,
        "hazards_count": len(hazards),
        "hazards": [_enrich_hazard(h, 0.12, 0.0) for h in hazards],
    }


@app.post("/api/scenario/reset")
def reset_scenario():
    db.reset_all_dynamic_data(region_id=_active_region_id)
    return {"reset": True, "region_id": _active_region_id}


@app.get("/api/experiments/benchmark")
def run_benchmark(
    decay_lambda: float = Query(0.12, ge=0.0, le=5.0),
    multi_region: bool = Query(default=False),
):
    if multi_region:
        engines = [
            get_routing_engine(r["id"])
            for r in config.list_regions()
            if r["available"]
        ]
        return evaluation.run_multi_region_benchmark(engines=engines, decay_lambda=decay_lambda)

    engine = get_routing_engine()
    return evaluation.run_benchmark_suite(engine=engine, decay_lambda=decay_lambda)

"""
Automated evaluation and benchmark suite for Objective O3 & Multi-Region Validation:
Compare Approach A (Binary Blocked/Unblocked Routing) against Approach B
(Confidence-Weighted, Time-Decaying Hazard Routing with Conservative Safety Rules)
across any configured RegionProfile, plus hardware/storage evaluation profile.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from .db import utc_now_iso
from .routing import RoutingEngine


def _region_storage_mb(engine: RoutingEngine) -> float:
    total_bytes = 0
    for path in (
        engine.region.boundary_path,
        engine.region.roads_gpkg_path,
        engine.region.graphml_path,
    ):
        if Path(path).exists():
            total_bytes += Path(path).stat().st_size
    return round(total_bytes / (1024 * 1024), 2)


def get_hardware_profile(engine: RoutingEngine) -> Dict[str, Any]:
    """
    Return hardware evaluation profile & BOM template.
    Physical measurements (BOM pricing, Pi RAM/boot time, LoRa LOS/NLOS range)
    remain null until recorded from real hardware tests.
    """
    return {
        "target_edge_sbc": "Raspberry Pi 4 / 5 (or Laptop prototype)",
        "dataset_storage_mb": _region_storage_mb(engine),
        "bom_inr_measured": {
            "edge_sbc_pi": None,
            "sd_card_32gb": None,
            "esp32_lora_pair": None,
            "total_bom": None,
            "note": "Fill actual invoice values in docs/hardware_evaluation.md after purchase.",
        },
        "field_metrics_measured": {
            "pi_boot_time_sec": None,
            "lora_los_range_m": None,
            "lora_nlos_range_m": None,
            "packet_delivery_rate_pct": None,
        },
    }


def run_benchmark_suite(
    engine: RoutingEngine,
    decay_lambda: float = 0.12,
) -> Dict[str, Any]:
    """Execute 5 standardized disaster scenarios on the engine's active region."""
    corridors = engine.region.benchmark_corridors

    midpoints: Dict[str, Dict[str, Any]] = {}
    detour_bypass: Dict[str, Any] | None = None

    for key, (slat, slon, elat, elon, _) in corridors.items():
        base = engine.compare_routes(slat, slon, elat, elon, [])
        if not base["approach_b_proposed"]["found"]:
            continue
        coords = base["approach_b_proposed"]["geojson"]["geometry"]["coordinates"]
        idx = int(len(coords) * (0.67 if key == "secondary" else 0.50))
        mid = coords[min(idx, len(coords) - 1)]
        midpoints[key] = engine.snap_edge(mid[1], mid[0])

    # For SCEN-05 multi-hazard, find a detour segment along the primary detour if available
    if "primary" in midpoints:
        p_slat, p_slon, p_elat, p_elon, _ = corridors["primary"]
        detour_res = engine.compare_routes(
            p_slat,
            p_slon,
            p_elat,
            p_elon,
            [
                {
                    **midpoints["primary"],
                    "id": "TMP-PRIMARY",
                    "hazard_type": "landslide",
                    "severity": "critical",
                    "confidence": 0.95,
                    "is_blocked": 1,
                    "reported_at": utc_now_iso(offset_hours=-0.2),
                    "status": "active",
                }
            ],
        )
        if detour_res["approach_a_binary"]["found"]:
            d_coords = detour_res["approach_a_binary"]["geojson"]["geometry"]["coordinates"]
            d_pt = d_coords[int(len(d_coords) * 0.35)]
            detour_bypass = engine.snap_edge(d_pt[1], d_pt[0])

    if detour_bypass is None:
        detour_bypass = midpoints.get("secondary") or midpoints.get("primary")

    scenarios: List[Dict[str, Any]] = [
        {
            "id": "SCEN-01",
            "name": "Fresh Confirmed Landslide",
            "corridor_key": "primary",
            "description": "High-confidence (0.95) recent (0.2h) blockage on primary corridor.",
            "hazards": [
                {
                    "id": "BM-01",
                    **midpoints["primary"],
                    "hazard_type": "landslide",
                    "severity": "critical",
                    "confidence": 0.95,
                    "is_blocked": 1,
                    "reported_at": utc_now_iso(offset_hours=-0.2),
                    "status": "active",
                }
            ],
        },
        {
            "id": "SCEN-02",
            "name": "Stale Unverified Report (18h Old)",
            "corridor_key": "secondary",
            "description": "Low-confidence (0.40) flood report aged 18 hours on secondary corridor.",
            "hazards": [
                {
                    "id": "BM-02",
                    **midpoints["secondary"],
                    "hazard_type": "flood",
                    "severity": "medium",
                    "confidence": 0.40,
                    "is_blocked": 1,
                    "reported_at": utc_now_iso(offset_hours=-18.0),
                    "status": "active",
                }
            ],
        },
        {
            "id": "SCEN-03",
            "name": "Low-Confidence Rumor (c=0.25)",
            "corridor_key": "bypass",
            "description": "Unverified low-confidence (0.25, 4h old) debris report on bypass link.",
            "hazards": [
                {
                    "id": "BM-03",
                    **midpoints["bypass"],
                    "hazard_type": "debris",
                    "severity": "low",
                    "confidence": 0.25,
                    "is_blocked": 1,
                    "reported_at": utc_now_iso(offset_hours=-4.0),
                    "status": "active",
                }
            ],
        },
        {
            "id": "SCEN-04",
            "name": "High-Consequence Bridge Collapse (Safety Rule)",
            "corridor_key": "river",
            "description": "14h-old bridge collapse (c=0.85); conservative safety rule keeps road blocked.",
            "hazards": [
                {
                    "id": "BM-04",
                    **midpoints["river"],
                    "hazard_type": "bridge_collapse",
                    "severity": "critical",
                    "confidence": 0.85,
                    "is_blocked": 1,
                    "reported_at": utc_now_iso(offset_hours=-14.0),
                    "status": "active",
                }
            ],
        },
        {
            "id": "SCEN-05",
            "name": "Multi-Hazard Uncertain Corridor",
            "corridor_key": "primary",
            "description": "Fresh landslide on primary corridor + stale flood rumor on alternate link.",
            "hazards": [
                {
                    "id": "BM-05A",
                    **midpoints["primary"],
                    "hazard_type": "landslide",
                    "severity": "critical",
                    "confidence": 0.92,
                    "is_blocked": 1,
                    "reported_at": utc_now_iso(offset_hours=-0.5),
                    "status": "active",
                },
                {
                    "id": "BM-05B",
                    **detour_bypass,
                    "hazard_type": "flood",
                    "severity": "medium",
                    "confidence": 0.35,
                    "is_blocked": 1,
                    "reported_at": utc_now_iso(offset_hours=-20.0),
                    "status": "active",
                },
            ],
        },
    ]

    results: List[Dict[str, Any]] = []
    a_times: List[float] = []
    b_times: List[float] = []

    for scen in scenarios:
        slat, slon, elat, elon, corridor_label = corridors[scen["corridor_key"]]
        cmp_res = engine.compare_routes(
            start_lat=slat,
            start_lon=slon,
            end_lat=elat,
            end_lon=elon,
            hazards=scen["hazards"],
            decay_lambda=decay_lambda,
            time_offset_hours=0.0,
        )
        a = cmp_res["approach_a_binary"]
        b = cmp_res["approach_b_proposed"]

        if a["compute_time_ms"] is not None:
            a_times.append(a["compute_time_ms"])
        if b["compute_time_ms"] is not None:
            b_times.append(b["compute_time_ms"])

        results.append(
            {
                "id": scen["id"],
                "name": scen["name"],
                "corridor": corridor_label,
                "description": scen["description"],
                "unblocked_baseline_km": cmp_res["unblocked_baseline_km"],
                "binary_found": a["found"],
                "binary_distance_km": a["distance_km"],
                "binary_time_min": a["estimated_time_min"],
                "binary_compute_ms": a["compute_time_ms"],
                "proposed_found": b["found"],
                "proposed_distance_km": b["distance_km"],
                "proposed_time_min": b["estimated_time_min"],
                "proposed_compute_ms": b["compute_time_ms"],
                "proposed_hazard_exposure": b["hazard_exposure"],
                "verdict": cmp_res["comparison"]["verdict"],
                "explanation": cmp_res["comparison"]["explanation"],
            }
        )

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "region": {
            "id": engine.region.id,
            "name": engine.region.region_name,
            "country": engine.region.country,
            "nodes": engine.graph.number_of_nodes(),
            "edges": engine.graph.number_of_edges(),
        },
        "decay_lambda": decay_lambda,
        "scenario_count": len(results),
        "avg_binary_compute_ms": round(sum(a_times) / len(a_times), 2) if a_times else 0.0,
        "avg_proposed_compute_ms": round(sum(b_times) / len(b_times), 2) if b_times else 0.0,
        "hardware_profile": get_hardware_profile(engine),
        "scenarios": results,
    }


def run_multi_region_benchmark(
    engines: List[RoutingEngine],
    decay_lambda: float = 0.12,
) -> Dict[str, Any]:
    """Run O3 benchmarks across multiple loaded regions for cross-region comparative evaluation."""
    region_reports = [run_benchmark_suite(eng, decay_lambda=decay_lambda) for eng in engines]
    summary_table = [
        {
            "region_id": r["region"]["id"],
            "region_name": r["region"]["name"],
            "country": r["region"]["country"],
            "graph_nodes": r["region"]["nodes"],
            "graph_edges": r["region"]["edges"],
            "dataset_storage_mb": r["hardware_profile"]["dataset_storage_mb"],
            "avg_binary_compute_ms": r["avg_binary_compute_ms"],
            "avg_proposed_compute_ms": r["avg_proposed_compute_ms"],
        }
        for r in region_reports
    ]
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "decay_lambda": decay_lambda,
        "regions_evaluated": len(region_reports),
        "comparison_table": summary_table,
        "reports": region_reports,
    }

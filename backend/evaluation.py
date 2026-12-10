"""
Automated evaluation and benchmark suite for Objective O3:
Compare Approach A (Binary Blocked/Unblocked Routing) against Approach B
(Confidence-Weighted, Time-Decaying Hazard Routing with Conservative Safety Rules)
under fresh, stale, uncertain, and high-consequence hazard scenarios.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from .db import utc_now_iso
from .routing import WayanadRoutingEngine


def run_benchmark_suite(
    engine: WayanadRoutingEngine,
    decay_lambda: float = 0.12,
) -> Dict[str, Any]:
    """Execute 5 standardized Wayanad evaluation scenarios and aggregate metrics."""

    # Pre-compute unblocked corridors so hazards are placed directly on real path segments
    corridors = {
        "kal_mep": (11.6085, 76.0830, 11.5553, 76.1350, "Kalpetta -> Meppadi"),
        "kal_sby": (11.6085, 76.0830, 11.6634, 76.2633, "Kalpetta -> Sulthan Bathery"),
        "kal_pan": (11.6085, 76.0830, 11.7375, 76.0772, "Kalpetta -> Panamaram"),
        "vyt_mep": (11.5517, 76.0403, 11.5553, 76.1350, "Vythiri -> Meppadi"),
    }

    midpoints: Dict[str, Dict[str, Any]] = {}
    for key, (slat, slon, elat, elon, _) in corridors.items():
        base = engine.compare_routes(slat, slon, elat, elon, [])
        coords = base["approach_b_proposed"]["geojson"]["geometry"]["coordinates"]
        idx = int(len(coords) * (0.67 if key == "kal_sby" else 0.50))
        mid = coords[idx]
        midpoints[key] = engine.snap_edge(mid[1], mid[0])

    detour_bypass = engine.snap_edge(11.5885, 76.0967)

    scenarios: List[Dict[str, Any]] = [
        {
            "id": "SCEN-01",
            "name": "Fresh Confirmed Landslide",
            "corridor_key": "kal_mep",
            "description": "High-confidence (0.95) recent (0.2h) landslide on primary Kalpetta-Meppadi hill road.",
            "hazards": [
                {
                    "id": "BM-01",
                    **midpoints["kal_mep"],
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
            "corridor_key": "kal_sby",
            "description": "Low-confidence (0.40) flood report aged 18 hours on Kalpetta-Sulthan Bathery corridor.",
            "hazards": [
                {
                    "id": "BM-02",
                    **midpoints["kal_sby"],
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
            "corridor_key": "vyt_mep",
            "description": "Unverified low-confidence (0.25, 4h old) debris report on Vythiri-Meppadi link.",
            "hazards": [
                {
                    "id": "BM-03",
                    **midpoints["vyt_mep"],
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
            "corridor_key": "kal_pan",
            "description": "14h-old bridge collapse (c=0.85); conservative safety rule keeps road blocked.",
            "hazards": [
                {
                    "id": "BM-04",
                    **midpoints["kal_pan"],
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
            "corridor_key": "kal_mep",
            "description": "Fresh landslide on primary Kalpetta-Meppadi road + stale flood rumor on alternate link.",
            "hazards": [
                {
                    "id": "BM-05A",
                    **midpoints["kal_mep"],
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
        "decay_lambda": decay_lambda,
        "scenario_count": len(results),
        "avg_binary_compute_ms": round(sum(a_times) / len(a_times), 2) if a_times else 0.0,
        "avg_proposed_compute_ms": round(sum(b_times) / len(b_times), 2) if b_times else 0.0,
        "scenarios": results,
    }

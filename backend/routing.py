"""
Hazard-aware routing engine for Offline Disaster GIS (Wayanad road network).

Implements and compares two routing methodologies on the local OSMnx GraphML road graph:
1. Approach A — Conventional Binary Routing:
   Blocked roads (active hazards) are hard-excluded from the graph regardless of
   report confidence or age.
2. Approach B — Proposed Confidence-Weighted, Time-Decaying Hazard Routing:
   Computes effective hazard influence:
       I = c * exp(-lambda * delta_t)
   combined with severity weights and conservative safety floors for high-consequence
   hazards (e.g., bridge collapse, critical landslide) so old reports are never
   blindly assumed safe without verification.
"""

from __future__ import annotations

import math
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import networkx as nx
import numpy as np
import osmnx as ox

BASE_DIR = Path(__file__).resolve().parent.parent
GRAPH_PATH = BASE_DIR / "data" / "wayanad_roads.graphml"

# Wayanad reference towns (verified on the district road network)
WAYANAD_TOWNS: List[Dict[str, Any]] = [
    {"id": "kalpetta", "name": "Kalpetta", "lat": 11.6085, "lon": 76.0830, "role": "District HQ"},
    {"id": "meppadi", "name": "Meppadi", "lat": 11.5553, "lon": 76.1350, "role": "Hill Zone Hub"},
    {"id": "vythiri", "name": "Vythiri", "lat": 11.5517, "lon": 76.0403, "role": "Ghat Gateway"},
    {"id": "sulthan_bathery", "name": "Sulthan Bathery", "lat": 11.6634, "lon": 76.2633, "role": "Eastern Hub"},
    {"id": "mananthavady", "name": "Mananthavady", "lat": 11.8014, "lon": 76.0044, "role": "Northern Hub"},
    {"id": "panamaram", "name": "Panamaram", "lat": 11.7375, "lon": 76.0772, "role": "River Basin"},
    {"id": "ambalavayal", "name": "Ambalavayal", "lat": 11.6177, "lon": 76.2121, "role": "Agri Research Town"},
    {"id": "pulpally", "name": "Pulpally", "lat": 11.7924, "lon": 76.1667, "role": "Border Panchayat"},
]

SEVERITY_WEIGHTS: Dict[str, float] = {
    "critical": 1.00,
    "high": 0.80,
    "medium": 0.55,
    "low": 0.35,
}

# Conservative residual floors: high-consequence hazards never decay to 0 automatically
CONSERVATIVE_FLOOR: Dict[str, float] = {
    "critical": 0.42,
    "high": 0.22,
    "medium": 0.08,
    "low": 0.02,
}

HIGH_CONSEQUENCE_TYPES = {"bridge_collapse", "landslide"}

# Approximate emergency vehicle speeds (km/h) by OSM highway class
HIGHWAY_SPEED_KMH: Dict[str, float] = {
    "motorway": 60.0,
    "trunk": 50.0,
    "primary": 42.0,
    "secondary": 35.0,
    "tertiary": 28.0,
    "unclassified": 22.0,
    "residential": 20.0,
    "service": 15.0,
}


def _parse_iso_utc(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_effective_influence(
    hazard: Dict[str, Any],
    decay_lambda: float = 0.12,
    eval_time: Optional[datetime] = None,
    time_offset_hours: float = 0.0,
) -> Dict[str, Any]:
    """
    Compute raw exponential decay and conservative safety-adjusted hazard influence.

    Parameters
    ----------
    hazard : dict
        Hazard row with confidence, reported_at, severity, hazard_type, status.
    decay_lambda : float
        Decay rate per hour (default 0.12 -> ~5.8h half-life).
    eval_time : datetime, optional
        Reference UTC time for age calculation; defaults to current UTC time.
    time_offset_hours : float
        Optional simulation offset added to eval_time so operators can preview
        how aging reports alter routing decisions.
    """
    if hazard.get("status", "active") != "active":
        return {
            "raw_confidence": float(hazard.get("confidence", 0.0)),
            "age_hours": 0.0,
            "decayed_influence": 0.0,
            "effective_influence": 0.0,
            "safety_floor_applied": False,
            "hard_blocked_proposed": False,
            "severity_weight": 0.0,
        }

    now_utc = eval_time or datetime.now(timezone.utc)
    if time_offset_hours:
        from datetime import timedelta

        now_utc = now_utc + timedelta(hours=time_offset_hours)

    reported = _parse_iso_utc(hazard["reported_at"])
    age_hours = max(0.0, (now_utc - reported).total_seconds() / 3600.0)

    c = max(0.0, min(1.0, float(hazard.get("confidence", 0.8))))
    severity = str(hazard.get("severity", "high")).lower()
    htype = str(hazard.get("hazard_type", "landslide")).lower()

    sev_weight = SEVERITY_WEIGHTS.get(severity, 0.6)
    decayed = c * math.exp(-max(0.0, decay_lambda) * age_hours)

    # Conservative safety rule: high-consequence hazards retain a non-zero floor
    floor = CONSERVATIVE_FLOOR.get(severity, 0.05)
    if htype in HIGH_CONSEQUENCE_TYPES and c >= 0.5:
        floor = max(floor, 0.35 if htype == "bridge_collapse" else 0.25)

    # Floor applies only if initial confidence was meaningfully non-trivial (>= 0.35)
    apply_floor = c >= 0.35 and decayed < floor
    effective = max(decayed, floor) if c >= 0.35 else decayed

    # Hard block in Proposed mode only for high-influence active blockages or bridge collapses
    hard_blocked = bool(hazard.get("is_blocked", 1)) and (
        effective >= 0.70
        or (htype == "bridge_collapse" and c >= 0.60)
    )

    return {
        "raw_confidence": round(c, 4),
        "age_hours": round(age_hours, 2),
        "decayed_influence": round(decayed, 4),
        "effective_influence": round(effective, 4),
        "safety_floor_applied": apply_floor,
        "hard_blocked_proposed": hard_blocked,
        "severity_weight": sev_weight,
    }


class WayanadRoutingEngine:
    """In-memory Wayanad road network engine with fast spatial snapping and routing."""

    def __init__(self, graph_path: Path = GRAPH_PATH) -> None:
        if not graph_path.exists():
            raise FileNotFoundError(f"Road graph not found at {graph_path}")

        self.graph: nx.MultiDiGraph = ox.load_graphml(graph_path)

        # Identify largest strongly connected component so snapping never strands routes
        s_comps = list(nx.strongly_connected_components(self.graph))
        self.main_nodes_set = max(s_comps, key=len)
        self.main_subgraph: nx.MultiDiGraph = self.graph.subgraph(self.main_nodes_set)

        # Vectorized arrays for <1ms node snapping (within main connected component)
        node_ids: List[int] = []
        node_lats: List[float] = []
        node_lons: List[float] = []
        for nid, data in self.main_subgraph.nodes(data=True):
            node_ids.append(nid)
            node_lats.append(float(data["y"]))
            node_lons.append(float(data["x"]))

        self._node_ids = np.array(node_ids, dtype=np.int64)
        self._node_lats = np.array(node_lats, dtype=np.float64)
        self._node_lons = np.array(node_lons, dtype=np.float64)

        # Vectorized arrays for fast edge-midpoint snapping (for hazard placement)
        edge_keys: List[Tuple[int, int, int]] = []
        edge_lats: List[float] = []
        edge_lons: List[float] = []
        edge_names: List[str] = []

        for u, v, k, data in self.graph.edges(keys=True, data=True):
            if "geometry" in data and data["geometry"] is not None:
                coords = list(data["geometry"].coords)
                mid_lon, mid_lat = coords[len(coords) // 2]
            else:
                mid_lat = 0.5 * (float(self.graph.nodes[u]["y"]) + float(self.graph.nodes[v]["y"]))
                mid_lon = 0.5 * (float(self.graph.nodes[u]["x"]) + float(self.graph.nodes[v]["x"]))
            raw_name = data.get("name")
            if isinstance(raw_name, list):
                raw_name = ", ".join(str(x) for x in raw_name)
            edge_keys.append((int(u), int(v), int(k)))
            edge_lats.append(float(mid_lat))
            edge_lons.append(float(mid_lon))
            edge_names.append(str(raw_name) if raw_name else "Unnamed road")

        self._edge_keys = edge_keys
        self._edge_lats = np.array(edge_lats, dtype=np.float64)
        self._edge_lons = np.array(edge_lons, dtype=np.float64)
        self._edge_names = edge_names

    def snap_node(self, lat: float, lon: float) -> Tuple[int, float, float]:
        """Snap (lat, lon) to the nearest node in the main strongly connected component."""
        cos_lat = math.cos(math.radians(lat))
        d2 = (self._node_lats - lat) ** 2 + ((self._node_lons - lon) * cos_lat) ** 2
        idx = int(np.argmin(d2))
        return int(self._node_ids[idx]), float(self._node_lats[idx]), float(self._node_lons[idx])

    def snap_edge(self, lat: float, lon: float) -> Dict[str, Any]:
        """Snap (lat, lon) to the nearest road segment (u, v, key) and return metadata."""
        cos_lat = math.cos(math.radians(lat))
        d2 = (self._edge_lats - lat) ** 2 + ((self._edge_lons - lon) * cos_lat) ** 2
        idx = int(np.argmin(d2))
        u, v, k = self._edge_keys[idx]
        data = self.graph[u][v][k]
        return {
            "u": u,
            "v": v,
            "key": k,
            "road_name": self._edge_names[idx],
            "highway": data.get("highway", "unknown"),
            "length_m": round(float(data.get("length", 0.0)), 2),
            "lat": float(self._edge_lats[idx]),
            "lon": float(self._edge_lons[idx]),
        }

    def _affected_edge_pairs(self, hazard: Dict[str, Any]) -> List[Tuple[int, int]]:
        """Return (u, v) and bidirectional reverse (v, u) if present in graph."""
        u = hazard.get("u")
        v = hazard.get("v")
        if u is None or v is None:
            snapped = self.snap_edge(float(hazard["lat"]), float(hazard["lon"]))
            u, v = snapped["u"], snapped["v"]
        else:
            u, v = int(u), int(v)

        pairs: List[Tuple[int, int]] = []
        if self.graph.has_edge(u, v):
            pairs.append((u, v))
        # Disasters (landslides/floods/washed bridges) block two-way corridors symmetrically
        if self.graph.has_edge(v, u):
            pairs.append((v, u))
        return pairs

    def _build_hazard_edge_map(
        self,
        hazards: List[Dict[str, Any]],
        decay_lambda: float,
        time_offset_hours: float,
    ) -> Tuple[set, Dict[Tuple[int, int], Dict[str, Any]]]:
        """
        Precompute:
        - binary_blocked: set of (u, v) edges hard-blocked by Approach A
        - proposed_risk: map of (u, v) -> aggregated risk metadata for Approach B
        """
        binary_blocked: set = set()
        proposed_risk: Dict[Tuple[int, int], Dict[str, Any]] = {}
        eval_time = datetime.now(timezone.utc)

        for h in hazards:
            if h.get("status", "active") != "active":
                continue

            metrics = compute_effective_influence(
                h,
                decay_lambda=decay_lambda,
                eval_time=eval_time,
                time_offset_hours=time_offset_hours,
            )
            pairs = self._affected_edge_pairs(h)

            for pair in pairs:
                if h.get("is_blocked", 1):
                    binary_blocked.add(pair)

                entry = proposed_risk.setdefault(
                    pair,
                    {
                        "hard_blocked": False,
                        "penalty_sum": 0.0,
                        "max_influence": 0.0,
                        "hazards": [],
                    },
                )
                if metrics["hard_blocked_proposed"]:
                    entry["hard_blocked"] = True
                entry["penalty_sum"] += metrics["severity_weight"] * metrics["effective_influence"]
                entry["max_influence"] = max(entry["max_influence"], metrics["effective_influence"])
                entry["hazards"].append(
                    {
                        "id": h["id"],
                        "road_name": h.get("road_name", "Unnamed road"),
                        "hazard_type": h.get("hazard_type", "landslide"),
                        "severity": h.get("severity", "high"),
                        **metrics,
                    }
                )

        return binary_blocked, proposed_risk

    def _run_dijkstra(
        self,
        start_node: int,
        end_node: int,
        mode: str,
        binary_blocked: set,
        proposed_risk: Dict[Tuple[int, int], Dict[str, Any]],
        risk_alpha: float = 18.0,
    ) -> Dict[str, Any]:
        """Execute shortest path on main_subgraph using custom edge weight function."""
        t0 = time.perf_counter()

        def edge_weight(u: int, v: int, edge_attrs: Dict[int, Dict[str, Any]]) -> float:
            # MultiDiGraph passes dict of {key: attr_dict} to Dijkstra weight callable
            min_len = min(float(attr.get("length", 1.0)) for attr in edge_attrs.values())
            if mode == "binary":
                if (u, v) in binary_blocked:
                    return math.inf
                return min_len

            # Proposed confidence-weighted, time-decaying mode
            risk = proposed_risk.get((u, v))
            if risk:
                if risk["hard_blocked"]:
                    return math.inf
                return min_len * (1.0 + risk_alpha * risk["penalty_sum"])
            return min_len

        try:
            # networkx.shortest_path with callable weight handles MultiDiGraph cleanly
            path_nodes = nx.shortest_path(
                self.main_subgraph,
                source=start_node,
                target=end_node,
                weight=edge_weight,
                method="dijkstra",
            )
            # Verify no infinite-weight edge slipped through (when graph disconnects)
            total_cost = 0.0
            for a, b in zip(path_nodes[:-1], path_nodes[1:]):
                w = edge_weight(a, b, self.main_subgraph[a][b])
                if math.isinf(w):
                    raise nx.NetworkXNoPath("Path uses blocked edge")
                total_cost += w
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return {
                "found": False,
                "mode": mode,
                "compute_time_ms": round(elapsed_ms, 2),
                "distance_km": None,
                "estimated_time_min": None,
                "hazard_exposure": None,
                "max_edge_influence": 0.0,
                "hazards_encountered": [],
                "geojson": None,
                "reason": "No passable route exists under current road-blockage constraints.",
            }

        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        # Reconstruct exact road geometry and metrics
        coords_lonlat: List[List[float]] = []
        total_length_m = 0.0
        total_time_hours = 0.0
        hazard_exposure = 0.0
        max_influence = 0.0
        encountered: Dict[str, Dict[str, Any]] = {}

        for u, v in zip(path_nodes[:-1], path_nodes[1:]):
            # Pick minimum-length parallel edge key
            best_k = min(
                self.main_subgraph[u][v],
                key=lambda k: float(self.main_subgraph[u][v][k].get("length", 1.0)),
            )
            edata = self.main_subgraph[u][v][best_k]
            seg_len = float(edata.get("length", 0.0))
            total_length_m += seg_len

            hw = edata.get("highway", "unclassified")
            if isinstance(hw, list):
                hw = hw[0]
            speed_kmh = HIGHWAY_SPEED_KMH.get(str(hw), 25.0)
            total_time_hours += (seg_len / 1000.0) / speed_kmh

            risk = proposed_risk.get((u, v))
            if risk:
                hazard_exposure += risk["penalty_sum"]
                max_influence = max(max_influence, risk["max_influence"])
                for hz in risk["hazards"]:
                    encountered[hz["id"]] = hz

            if "geometry" in edata and edata["geometry"] is not None:
                seg_coords = [[float(x), float(y)] for x, y in edata["geometry"].coords]
            else:
                seg_coords = [
                    [float(self.graph.nodes[u]["x"]), float(self.graph.nodes[u]["y"])],
                    [float(self.graph.nodes[v]["x"]), float(self.graph.nodes[v]["y"])],
                ]

            if coords_lonlat and seg_coords and coords_lonlat[-1] == seg_coords[0]:
                coords_lonlat.extend(seg_coords[1:])
            else:
                coords_lonlat.extend(seg_coords)

        geojson = {
            "type": "Feature",
            "properties": {
                "mode": mode,
                "distance_km": round(total_length_m / 1000.0, 3),
                "estimated_time_min": round(total_time_hours * 60.0, 1),
                "hazard_exposure": round(hazard_exposure, 3),
            },
            "geometry": {
                "type": "LineString",
                "coordinates": coords_lonlat,
            },
        }

        return {
            "found": True,
            "mode": mode,
            "node_count": len(path_nodes),
            "compute_time_ms": round(elapsed_ms, 2),
            "distance_m": round(total_length_m, 1),
            "distance_km": round(total_length_m / 1000.0, 3),
            "estimated_time_min": round(total_time_hours * 60.0, 1),
            "hazard_exposure": round(hazard_exposure, 3),
            "max_edge_influence": round(max_influence, 3),
            "hazards_encountered": list(encountered.values()),
            "geojson": geojson,
        }

    def compare_routes(
        self,
        start_lat: float,
        start_lon: float,
        end_lat: float,
        end_lon: float,
        hazards: List[Dict[str, Any]],
        decay_lambda: float = 0.12,
        time_offset_hours: float = 0.0,
        risk_alpha: float = 18.0,
    ) -> Dict[str, Any]:
        """Compute both Approach A (Binary) and Approach B (Proposed) and compare them."""
        s_node, s_lat, s_lon = self.snap_node(start_lat, start_lon)
        e_node, e_lat, e_lon = self.snap_node(end_lat, end_lon)

        binary_blocked, proposed_risk = self._build_hazard_edge_map(
            hazards=hazards,
            decay_lambda=decay_lambda,
            time_offset_hours=time_offset_hours,
        )

        # Also compute unblocked reference shortest path for baseline detour analysis
        baseline_free = self._run_dijkstra(
            s_node, e_node, "free", set(), {}, risk_alpha=risk_alpha
        )
        approach_a = self._run_dijkstra(
            s_node, e_node, "binary", binary_blocked, proposed_risk, risk_alpha=risk_alpha
        )
        approach_b = self._run_dijkstra(
            s_node, e_node, "proposed", binary_blocked, proposed_risk, risk_alpha=risk_alpha
        )

        summary = self._summarize_comparison(baseline_free, approach_a, approach_b)

        return {
            "start": {"lat": s_lat, "lon": s_lon, "node_id": s_node},
            "end": {"lat": e_lat, "lon": e_lon, "node_id": e_node},
            "parameters": {
                "decay_lambda": decay_lambda,
                "time_offset_hours": time_offset_hours,
                "risk_alpha": risk_alpha,
            },
            "unblocked_baseline_km": baseline_free.get("distance_km"),
            "approach_a_binary": approach_a,
            "approach_b_proposed": approach_b,
            "comparison": summary,
        }

    @staticmethod
    def _summarize_comparison(
        free_route: Dict[str, Any],
        a: Dict[str, Any],
        b: Dict[str, Any],
    ) -> Dict[str, Any]:
        if not a["found"] and not b["found"]:
            return {
                "verdict": "both_blocked",
                "explanation": "Both routing methods found no passable path due to critical corridor blockages.",
                "distance_diff_km": None,
                "detour_savings_pct": None,
            }
        if not a["found"] and b["found"]:
            return {
                "verdict": "proposed_rescued_route",
                "explanation": (
                    "Binary routing failed to find any path because it hard-blocked stale or low-confidence "
                    "hazards. Confidence/time-aware routing found a viable route with quantified risk."
                ),
                "distance_diff_km": None,
                "detour_savings_pct": None,
            }
        if a["found"] and not b["found"]:
            return {
                "verdict": "proposed_conservative_block",
                "explanation": "Proposed routing enforced conservative safety rules on high-consequence hazards.",
                "distance_diff_km": None,
                "detour_savings_pct": None,
            }

        diff_km = round(b["distance_km"] - a["distance_km"], 3)
        pct = round(((a["distance_km"] - b["distance_km"]) / a["distance_km"]) * 100.0, 2) if a["distance_km"] else 0.0

        if abs(diff_km) < 0.05:
            explanation = (
                "Both approaches selected the same corridor under current hazard weights; "
                "try adjusting report age or adding an uncertain/stale hazard on a bypass."
            )
            verdict = "equivalent"
        elif b["distance_km"] < a["distance_km"]:
            explanation = (
                f"Proposed routing saved {abs(diff_km):.2f} km ({pct:.1f}% shorter) by allowing cautious "
                "traversal past stale/low-confidence reports while strictly avoiding fresh confirmed hazards."
            )
            verdict = "proposed_more_efficient"
        else:
            explanation = (
                f"Proposed routing added {diff_km:.2f} km to steer further away from unblocked medium-risk "
                "corridors, prioritizing responder safety."
            )
            verdict = "proposed_safer"

        return {
            "verdict": verdict,
            "explanation": explanation,
            "distance_diff_km": diff_km,
            "detour_savings_pct": pct,
        }

    def route_to_nearest_shelter(
        self,
        start_lat: float,
        start_lon: float,
        shelters: List[Dict[str, Any]],
        hazards: List[Dict[str, Any]],
        decay_lambda: float = 0.12,
        time_offset_hours: float = 0.0,
    ) -> Dict[str, Any]:
        """Evaluate routes to all available shelters (open/near_full) and return the best."""
        candidates = [
            s
            for s in shelters
            if s.get("status") in {"open", "near_full"} and int(s.get("occupancy", 0)) < int(s.get("capacity", 1))
        ]
        if not candidates:
            return {"found": False, "reason": "No open shelters with remaining capacity."}

        best: Optional[Dict[str, Any]] = None
        best_dist = math.inf
        evaluated: List[Dict[str, Any]] = []

        for sh in candidates:
            cmp_res = self.compare_routes(
                start_lat=start_lat,
                start_lon=start_lon,
                end_lat=float(sh["lat"]),
                end_lon=float(sh["lon"]),
                hazards=hazards,
                decay_lambda=decay_lambda,
                time_offset_hours=time_offset_hours,
            )
            prop = cmp_res["approach_b_proposed"]
            dist_km = prop["distance_km"] if prop["found"] else None
            evaluated.append(
                {
                    "shelter_id": sh["id"],
                    "shelter_name": sh["name"],
                    "location_name": sh["location_name"],
                    "available_beds": int(sh["capacity"]) - int(sh["occupancy"]),
                    "proposed_distance_km": dist_km,
                    "binary_distance_km": cmp_res["approach_a_binary"]["distance_km"],
                    "found": prop["found"],
                }
            )
            if prop["found"] and prop["distance_km"] < best_dist:
                best_dist = prop["distance_km"]
                best = {"shelter": sh, "route_comparison": cmp_res}

        if not best:
            return {
                "found": False,
                "reason": "No reachable open shelter under current hazard conditions.",
                "candidates": evaluated,
            }

        return {
            "found": True,
            "selected_shelter": best["shelter"],
            "route_comparison": best["route_comparison"],
            "candidates": sorted(
                evaluated,
                key=lambda x: x["proposed_distance_km"] if x["proposed_distance_km"] is not None else 1e9,
            ),
        }

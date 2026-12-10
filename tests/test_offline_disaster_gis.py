"""
Automated test suite for Offline Disaster GIS.

Covers:
- SQLite persistence & region-scoped seeding (backend.db)
- Exponential decay & conservative safety floor math (backend.routing)
- Multi-region RoutingEngine validation (Wayanad + synthetic/installed second region)
- Nearest open shelter routing
- Compact LoRa packet codec, sequence-based duplicate detection, & latency budget
- Multi-region O3 comparative benchmark & hardware profile (backend.evaluation)
"""

from __future__ import annotations

import statistics
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import geopandas as gpd
import networkx as nx
import osmnx as ox
from shapely.geometry import LineString, Polygon

from backend import config, db, evaluation, lora_codec, main
from backend.config import RegionProfile
from backend.routing import RoutingEngine, compute_effective_influence


def _build_synthetic_region(tmp_dir: Path) -> RegionProfile:
    """Create a minimal valid 4-node diamond GeoPackage + GraphML second region for testing."""
    rdir = tmp_dir / "region2"
    rdir.mkdir(parents=True, exist_ok=True)

    G = nx.MultiDiGraph(crs="epsg:4326")
    # Diamond graph: A -> B -> D (short path) and A -> C -> D (longer detour)
    coords = {
        1: (79.8400, 6.9300),
        2: (79.8600, 6.9300),
        3: (79.8600, 6.9150),
        4: (79.8800, 6.9300),
    }
    for nid, (lon, lat) in coords.items():
        G.add_node(nid, x=lon, y=lat)

    edges = [
        (1, 2, 2200.0, "Main Causeway"),
        (2, 4, 2200.0, "Harbour Road"),
        (1, 3, 2800.0, "South Bypass"),
        (3, 4, 2800.0, "East Link"),
    ]
    road_rows = []
    for u, v, length, name in edges:
        geom = LineString([coords[u], coords[v]])
        G.add_edge(u, v, key=0, length=length, name=name, highway="primary", oneway=False, geometry=geom)
        G.add_edge(v, u, key=0, length=length, name=name, highway="primary", oneway=False, geometry=LineString([coords[v], coords[u]]))
        road_rows.append({"u": u, "v": v, "key": 0, "highway": "primary", "name": name, "oneway": False, "length": length, "geometry": geom})

    graph_path = rdir / "roads.graphml"
    roads_path = rdir / "roads.gpkg"
    boundary_path = rdir / "boundary.gpkg"

    ox.save_graphml(G, graph_path)
    gpd.GeoDataFrame(road_rows, crs="EPSG:4326").to_file(roads_path, layer="roads", driver="GPKG")
    poly = Polygon([(79.83, 6.90), (79.89, 6.90), (79.89, 6.95), (79.83, 6.95)])
    gpd.GeoDataFrame([{"name": "Synthetic District", "geometry": poly}], crs="EPSG:4326").to_file(
        boundary_path, layer="boundary", driver="GPKG"
    )

    return RegionProfile(
        id="synthetic_lka",
        region_name="Synthetic Coastal District",
        country="Sri Lanka",
        place_query="Synthetic",
        boundary_path=boundary_path,
        roads_gpkg_path=roads_path,
        graphml_path=graph_path,
        default_center=(6.93, 79.86),
        towns=[
            {"id": "west", "name": "West Hub", "lat": 6.9300, "lon": 79.8400, "role": "Start"},
            {"id": "east", "name": "East Hub", "lat": 6.9300, "lon": 79.8800, "role": "Dest"},
        ],
        default_shelters=[],
        default_resources=[],
        benchmark_corridors={
            "primary": (6.9300, 79.8400, 6.9300, 79.8800, "West -> East"),
            "secondary": (6.9300, 79.8400, 6.9300, 79.8800, "West -> East"),
            "river": (6.9300, 79.8400, 6.9300, 79.8800, "West -> East"),
            "bypass": (6.9300, 79.8400, 6.9300, 79.8800, "West -> East"),
        },
    )


class TestOfflineDisasterGIS(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.engine = RoutingEngine(region=config.get_region_profile("wayanad"))
        cls._synth_dir = tempfile.TemporaryDirectory()
        cls.synth_region = _build_synthetic_region(Path(cls._synth_dir.name))
        cls.synth_engine = RoutingEngine(region=cls.synth_region)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._synth_dir.cleanup()

    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self._orig_db_path = db.DB_PATH
        db.DB_PATH = Path(self._tmp_dir.name) / "test_disaster_gis.db"
        db.init_db(seed_defaults=True, region_id="wayanad")

    def tearDown(self) -> None:
        db.DB_PATH = self._orig_db_path
        self._tmp_dir.cleanup()

    def test_seed_shelters_and_resources(self) -> None:
        shelters = db.list_shelters()
        resources = db.list_resources()
        self.assertGreaterEqual(len(shelters), 5)
        self.assertGreaterEqual(len(resources), 5)

        updated = db.update_shelter("SH-KAL-01", {"occupancy": 350})
        self.assertIsNotNone(updated)
        self.assertEqual(updated["status"], "full")

    def test_decay_and_conservative_safety_floor(self) -> None:
        now = datetime.now(timezone.utc)

        stale_debris = {
            "confidence": 0.45,
            "severity": "low",
            "hazard_type": "debris",
            "is_blocked": 1,
            "status": "active",
            "reported_at": (now - timedelta(hours=18)).isoformat(),
        }
        m1 = compute_effective_influence(stale_debris, decay_lambda=0.12, eval_time=now)
        self.assertLess(m1["effective_influence"], 0.1)
        self.assertFalse(m1["hard_blocked_proposed"])

        old_bridge = {
            "confidence": 0.85,
            "severity": "critical",
            "hazard_type": "bridge_collapse",
            "is_blocked": 1,
            "status": "active",
            "reported_at": (now - timedelta(hours=14)).isoformat(),
        }
        m2 = compute_effective_influence(old_bridge, decay_lambda=0.12, eval_time=now)
        self.assertTrue(m2["safety_floor_applied"])
        self.assertGreaterEqual(m2["effective_influence"], 0.35)
        self.assertTrue(m2["hard_blocked_proposed"])

    def test_binary_vs_proposed_routing_across_regions(self) -> None:
        # Parameterized across all available disk regions + synthetic second region
        engines_to_test = [
            RoutingEngine(region=config.get_region_profile(r["id"]))
            for r in config.list_regions()
            if r["available"]
        ]
        engines_to_test.append(self.synth_engine)

        for eng in engines_to_test:
            with self.subTest(region=eng.region.id):
                slat, slon, elat, elon, _ = eng.region.benchmark_corridors["secondary"]
                base = eng.compare_routes(slat, slon, elat, elon, [])
                self.assertTrue(base["approach_a_binary"]["found"])
                self.assertTrue(base["approach_b_proposed"]["found"])

                coords = base["approach_b_proposed"]["geojson"]["geometry"]["coordinates"]
                mid = coords[int(len(coords) * 0.67)]
                snapped = eng.snap_edge(mid[1], mid[0])

                stale_hazard = db.upsert_hazard(
                    {
                        **snapped,
                        "hazard_type": "flood",
                        "severity": "medium",
                        "confidence": 0.35,
                        "is_blocked": 1,
                        "reported_at": db.utc_now_iso(offset_hours=-20.0),
                        "status": "active",
                    }
                )
                cmp_res = eng.compare_routes(slat, slon, elat, elon, [stale_hazard], decay_lambda=0.12)
                self.assertTrue(cmp_res["approach_b_proposed"]["found"])
                if cmp_res["approach_a_binary"]["found"]:
                    self.assertGreaterEqual(
                        cmp_res["approach_a_binary"]["distance_km"],
                        base["approach_a_binary"]["distance_km"],
                    )

    def test_nearest_open_shelter(self) -> None:
        res = self.engine.route_to_nearest_shelter(
            start_lat=11.6085,
            start_lon=76.0830,
            shelters=db.list_shelters(),
            hazards=[],
        )
        self.assertTrue(res["found"])
        self.assertEqual(res["selected_shelter"]["id"], "SH-KAL-01")
        self.assertTrue(res["route_comparison"]["approach_b_proposed"]["found"])

    def test_lora_compact_codec_and_ingestion(self) -> None:
        pkt = lora_codec.encode_hazard_packet(
            node_id="LORA-01",
            lat=11.5822,
            lon=76.1049,
            hazard_type="landslide",
            severity="critical",
            confidence=0.91,
            is_blocked=True,
            note="Hill slide",
            seq=101,
        )
        self.assertLess(len(pkt.encode("utf-8")), 64)

        res = lora_codec.ingest_packet(pkt, edge_snapper=self.engine.snap_edge)
        self.assertTrue(res["ok"])
        self.assertFalse(res["duplicate"])
        self.assertEqual(res["applied_entity"]["source"], "lora")

        s_res = lora_codec.ingest_packet(
            "S|LORA-02|201|SH-VYT-03|190/200|N|ALC",
            edge_snapper=self.engine.snap_edge,
        )
        self.assertEqual(s_res["applied_entity"]["status"], "near_full")
        self.assertEqual(s_res["applied_entity"]["supplies_medical"], "critical")

        with self.assertRaises(ValueError):
            lora_codec.ingest_packet("Z|INVALID", edge_snapper=self.engine.snap_edge)

    def test_duplicate_packet_ignored(self) -> None:
        pkt = "H|LORA-07|50|11.5822,76.1049|LS|C|0.90|1|Mudslide"
        first = lora_codec.ingest_packet(pkt, edge_snapper=self.engine.snap_edge)
        self.assertFalse(first["duplicate"])
        self.assertEqual(first["packet"]["delivery_status"], "applied")
        self.assertEqual(len(db.list_hazards()), 1)

        # Replay exact same (node, seq) packet -> must be ignored and not double-applied
        second = lora_codec.ingest_packet(pkt, edge_snapper=self.engine.snap_edge)
        self.assertTrue(second["duplicate"])
        self.assertEqual(second["packet"]["delivery_status"], "duplicate_ignored")
        self.assertIsNone(second["applied_entity"])
        self.assertEqual(len(db.list_hazards()), 1)

        # Lower sequence number (small delta < threshold) from same node must be ignored
        stale_seq = "H|LORA-07|49|11.6085,76.0830|FL|H|0.80|1|StaleSeq"
        third = lora_codec.ingest_packet(stale_seq, edge_snapper=self.engine.snap_edge)
        self.assertTrue(third["duplicate"])
        self.assertEqual(third["packet"]["delivery_status"], "duplicate_ignored")
        self.assertEqual(len(db.list_hazards()), 1)

    def test_node_reboot_seq_reset_and_boot_epoch(self) -> None:
        # 1. Plain seq reboot: node at seq=50 reboots and restarts at seq=1, then seq=2
        r1 = lora_codec.ingest_packet(
            "H|LORA-08|50|11.5822,76.1049|LS|C|0.90|1|PreReboot",
            edge_snapper=self.engine.snap_edge,
        )
        self.assertFalse(r1["duplicate"])

        r_reboot = lora_codec.ingest_packet(
            "H|LORA-08|1|11.5885,76.0967|FL|H|0.85|1|PostReboot1",
            edge_snapper=self.engine.snap_edge,
        )
        self.assertFalse(r_reboot["duplicate"])
        self.assertTrue(r_reboot["reboot_detected"])
        self.assertEqual(r_reboot["packet"]["delivery_status"], "applied_reboot_reset")

        # Subsequent seq=2 after reboot must be accepted against the new seq=1 baseline
        r_after = lora_codec.ingest_packet(
            "H|LORA-08|2|11.6085,76.0830|DB|M|0.70|1|PostReboot2",
            edge_snapper=self.engine.snap_edge,
        )
        self.assertFalse(r_after["duplicate"])
        self.assertEqual(r_after["packet"]["delivery_status"], "applied")

        # 2. Boot-epoch reboot: epoch 1 seq 2 -> reboot to epoch 2 seq 1 (even after short run)
        e1 = lora_codec.ingest_packet(
            "H|LORA-09|1:2|11.5822,76.1049|LS|C|0.90|1|Epoch1",
            edge_snapper=self.engine.snap_edge,
        )
        self.assertFalse(e1["duplicate"])

        e2 = lora_codec.ingest_packet(
            "H|LORA-09|2:1|11.5885,76.0967|FL|H|0.85|1|Epoch2",
            edge_snapper=self.engine.snap_edge,
        )
        self.assertFalse(e2["duplicate"])
        self.assertTrue(e2["reboot_detected"])

        # Late packet from old boot epoch 1 must be ignored
        stale_epoch = lora_codec.ingest_packet(
            "H|LORA-09|1:3|11.6085,76.0830|DB|M|0.60|1|OldEpoch",
            edge_snapper=self.engine.snap_edge,
        )
        self.assertTrue(stale_epoch["duplicate"])
        self.assertEqual(stale_epoch["packet"]["delivery_status"], "duplicate_ignored")

    def test_lora_latency_budget(self) -> None:
        latencies_ms = []
        for seq in range(1, 21):
            pkt = lora_codec.encode_hazard_packet(
                node_id="LORA-BENCH",
                lat=11.5822,
                lon=76.1049,
                hazard_type="landslide",
                severity="high",
                confidence=0.85,
                seq=seq,
            )
            t0 = time.perf_counter()
            lora_codec.ingest_packet(pkt, edge_snapper=self.engine.snap_edge, latency_ms=0.0)
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        p50 = statistics.median(latencies_ms)
        p95 = sorted(latencies_ms)[int(0.95 * len(latencies_ms)) - 1]
        self.assertLess(p50, 50.0)
        self.assertLess(p95, 100.0)

    def test_multi_region_benchmark_and_hardware_profile(self) -> None:
        multi = evaluation.run_multi_region_benchmark(
            [self.engine, self.synth_engine],
            decay_lambda=0.12,
        )
        self.assertEqual(multi["regions_evaluated"], 2)
        self.assertEqual(len(multi["comparison_table"]), 2)
        self.assertIn("hardware_profile", multi["reports"][0])
        self.assertGreater(multi["reports"][0]["hardware_profile"]["dataset_storage_mb"], 0.0)

    def test_offline_tile_endpoint(self) -> None:
        tiles = list((Path("data/maps/tiles")).rglob("*.png"))
        if tiles:
            parts = tiles[0].parts
            z, x, y = int(parts[-3]), int(parts[-2]), int(parts[-1].replace(".png", ""))
            resp = main.get_local_tile(z, x, y)
            self.assertEqual(resp.media_type, "image/png")
        missing = main.get_local_tile(19, 0, 0)
        self.assertEqual(missing.status_code, 204)


if __name__ == "__main__":
    unittest.main()

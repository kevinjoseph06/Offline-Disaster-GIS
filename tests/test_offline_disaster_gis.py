"""
Automated test suite for Offline Disaster GIS (Wayanad).

Covers:
- SQLite persistence & seeding (backend.db)
- Exponential decay & conservative safety floor math (backend.routing)
- Approach A (Binary) vs Approach B (Confidence-Weighted, Time-Decaying) routing
- Nearest open shelter routing
- Compact LoRa packet codec & ingestion (backend.lora_codec)
- O3 multi-scenario benchmark suite (backend.evaluation)
"""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend import db, evaluation, lora_codec
from backend.routing import WayanadRoutingEngine, compute_effective_influence


class TestOfflineDisasterGIS(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.engine = WayanadRoutingEngine()

    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self._orig_db_path = db.DB_PATH
        db.DB_PATH = Path(self._tmp_dir.name) / "test_disaster_gis.db"
        db.init_db(seed_defaults=True)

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

        # Low-consequence stale debris should decay well below 0.25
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

        # High-consequence bridge collapse aged 14h must retain conservative safety floor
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

    def test_binary_vs_proposed_routing_on_wayanad_graph(self) -> None:
        # Kalpetta -> Sulthan Bathery baseline
        base = self.engine.compare_routes(11.6085, 76.0830, 11.6634, 76.2633, [])
        self.assertTrue(base["approach_a_binary"]["found"])
        self.assertTrue(base["approach_b_proposed"]["found"])
        coords = base["approach_b_proposed"]["geojson"]["geometry"]["coordinates"]
        mid = coords[len(coords) // 2]
        snapped = self.engine.snap_edge(mid[1], mid[0])

        # Place stale low-confidence hazard directly on the shortest path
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
        cmp_res = self.engine.compare_routes(
            11.6085, 76.0830, 11.6634, 76.2633, [stale_hazard], decay_lambda=0.12
        )
        a = cmp_res["approach_a_binary"]
        b = cmp_res["approach_b_proposed"]
        self.assertTrue(b["found"])
        # Binary either fails or is forced onto a longer detour compared to unblocked baseline
        if a["found"]:
            self.assertGreaterEqual(a["distance_km"], base["approach_a_binary"]["distance_km"])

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
        )
        self.assertLess(len(pkt.encode("utf-8")), 64)

        res = lora_codec.ingest_packet(pkt, edge_snapper=self.engine.snap_edge)
        self.assertTrue(res["ok"])
        self.assertEqual(res["applied_entity"]["source"], "lora")

        # Shelter update packet
        s_res = lora_codec.ingest_packet(
            "S|LORA-02|SH-VYT-03|190/200|N|ALC",
            edge_snapper=self.engine.snap_edge,
        )
        self.assertEqual(s_res["applied_entity"]["status"], "near_full")
        self.assertEqual(s_res["applied_entity"]["supplies_medical"], "critical")

        # Malformed packet raises ValueError
        with self.assertRaises(ValueError):
            lora_codec.ingest_packet("Z|INVALID", edge_snapper=self.engine.snap_edge)

    def test_benchmark_suite(self) -> None:
        report = evaluation.run_benchmark_suite(self.engine, decay_lambda=0.12)
        self.assertEqual(report["scenario_count"], 5)
        self.assertGreater(report["avg_proposed_compute_ms"], 0.0)


if __name__ == "__main__":
    unittest.main()

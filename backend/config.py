"""
Region profiles and configuration for Offline Disaster GIS.

Allows switching the entire GIS, routing, shelter/resource seeding, and
evaluation pipeline between regions (e.g. Wayanad, Kerala vs Colombo/Jaffna,
Sri Lanka or Nilgiris, Tamil Nadu) via the REGION environment variable or the
/api/system/region endpoint.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"

DEFAULT_REGION_ID = os.environ.get("REGION", "wayanad").strip().lower() or "wayanad"


@dataclass(frozen=True)
class RegionProfile:
    id: str
    region_name: str
    country: str
    place_query: str
    boundary_path: Path
    roads_gpkg_path: Path
    graphml_path: Path
    default_center: tuple[float, float]
    towns: List[Dict[str, Any]]
    default_shelters: List[Dict[str, Any]]
    default_resources: List[Dict[str, Any]]
    benchmark_corridors: Dict[str, tuple[float, float, float, float, str]]
    demo_hazards: List[Dict[str, Any]] = field(default_factory=list)

    def is_available(self) -> bool:
        return (
            self.boundary_path.exists()
            and self.roads_gpkg_path.exists()
            and self.graphml_path.exists()
        )

    def to_summary(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "region_name": self.region_name,
            "country": self.country,
            "available": self.is_available(),
            "default_center": list(self.default_center),
            "towns": self.towns,
        }


WAYANAD_PROFILE = RegionProfile(
    id="wayanad",
    region_name="Wayanad, Kerala",
    country="India",
    place_query="Wayanad district, Kerala, India",
    boundary_path=DATA_DIR / "wayanad_boundary.gpkg",
    roads_gpkg_path=DATA_DIR / "wayanad_roads.gpkg",
    graphml_path=DATA_DIR / "wayanad_roads.graphml",
    default_center=(11.63, 76.12),
    towns=[
        {"id": "kalpetta", "name": "Kalpetta", "lat": 11.6085, "lon": 76.0830, "role": "District HQ"},
        {"id": "meppadi", "name": "Meppadi", "lat": 11.5553, "lon": 76.1350, "role": "Hill Zone Hub"},
        {"id": "vythiri", "name": "Vythiri", "lat": 11.5517, "lon": 76.0403, "role": "Ghat Gateway"},
        {"id": "sulthan_bathery", "name": "Sulthan Bathery", "lat": 11.6634, "lon": 76.2633, "role": "Eastern Hub"},
        {"id": "mananthavady", "name": "Mananthavady", "lat": 11.8014, "lon": 76.0044, "role": "Northern Hub"},
        {"id": "panamaram", "name": "Panamaram", "lat": 11.7375, "lon": 76.0772, "role": "River Basin"},
        {"id": "ambalavayal", "name": "Ambalavayal", "lat": 11.6177, "lon": 76.2121, "role": "Agri Research Town"},
        {"id": "pulpally", "name": "Pulpally", "lat": 11.7924, "lon": 76.1667, "role": "Border Panchayat"},
    ],
    default_shelters=[
        {
            "id": "SH-KAL-01",
            "name": "SKMJ Higher Secondary School Camp",
            "location_name": "Kalpetta",
            "lat": 11.6102,
            "lon": 76.0835,
            "capacity": 350,
            "occupancy": 145,
            "status": "open",
            "supplies_food": "adequate",
            "supplies_water": "adequate",
            "supplies_medical": "adequate",
            "contact": "Kalpetta Control Room",
        },
        {
            "id": "SH-MEP-02",
            "name": "St. Joseph's UP School Relief Camp",
            "location_name": "Meppadi",
            "lat": 11.5568,
            "lon": 76.1346,
            "capacity": 280,
            "occupancy": 238,
            "status": "near_full",
            "supplies_food": "low",
            "supplies_water": "adequate",
            "supplies_medical": "low",
            "contact": "Meppadi Nodal Officer",
        },
        {
            "id": "SH-VYT-03",
            "name": "Vythiri Taluk Community Shelter",
            "location_name": "Vythiri",
            "lat": 11.5522,
            "lon": 76.0408,
            "capacity": 200,
            "occupancy": 74,
            "status": "open",
            "supplies_food": "adequate",
            "supplies_water": "adequate",
            "supplies_medical": "adequate",
            "contact": "Vythiri Panchayat Desk",
        },
        {
            "id": "SH-SBY-04",
            "name": "St. Mary's College Relief Center",
            "location_name": "Sulthan Bathery",
            "lat": 11.6648,
            "lon": 76.2612,
            "capacity": 450,
            "occupancy": 120,
            "status": "open",
            "supplies_food": "adequate",
            "supplies_water": "adequate",
            "supplies_medical": "adequate",
            "contact": "Bathery Taluk Office",
        },
        {
            "id": "SH-MND-05",
            "name": "Govt. Vocational HSS Shelter",
            "location_name": "Mananthavady",
            "lat": 11.8005,
            "lon": 76.0061,
            "capacity": 300,
            "occupancy": 92,
            "status": "open",
            "supplies_food": "adequate",
            "supplies_water": "adequate",
            "supplies_medical": "adequate",
            "contact": "Mananthavady Revenue Desk",
        },
        {
            "id": "SH-PAN-06",
            "name": "Panamaram Town Hall Camp",
            "location_name": "Panamaram",
            "lat": 11.7379,
            "lon": 76.0785,
            "capacity": 180,
            "occupancy": 180,
            "status": "full",
            "supplies_food": "low",
            "supplies_water": "low",
            "supplies_medical": "critical",
            "contact": "Panamaram Relief Desk",
        },
    ],
    default_resources=[
        {
            "id": "RES-HSP-01",
            "name": "Wayanad District Hospital",
            "category": "hospital",
            "location_name": "Mananthavady",
            "lat": 11.8023,
            "lon": 76.0029,
            "status": "operational",
            "inventory_summary": "Trauma unit, 48 emergency beds, oxygen bank",
        },
        {
            "id": "RES-HSP-02",
            "name": "DM WIMS Medical College Hospital",
            "category": "hospital",
            "location_name": "Meppadi",
            "lat": 11.5594,
            "lon": 76.1182,
            "status": "operational",
            "inventory_summary": "ICU active, 4 ambulances, emergency triage",
        },
        {
            "id": "RES-HSP-03",
            "name": "General Hospital Kalpetta",
            "category": "hospital",
            "location_name": "Kalpetta",
            "lat": 11.6079,
            "lon": 76.0858,
            "status": "operational",
            "inventory_summary": "24x7 emergency, blood bank, surgical unit",
        },
        {
            "id": "RES-DEP-04",
            "name": "District Civil Supplies & Relief Depot",
            "category": "relief_depot",
            "location_name": "Kalpetta",
            "lat": 11.6134,
            "lon": 76.0811,
            "status": "operational",
            "inventory_summary": "1,400 food kits, 8,000L potable water, tarpaulins",
        },
        {
            "id": "RES-FIR-05",
            "name": "Kalpetta Fire & Rescue Station",
            "category": "fire_station",
            "location_name": "Kalpetta",
            "lat": 11.6042,
            "lon": 76.0884,
            "status": "operational",
            "inventory_summary": "2 rescue tenders, hydraulic cutters, boats",
        },
        {
            "id": "RES-DEP-06",
            "name": "Sulthan Bathery Forward Logistics Hub",
            "category": "relief_depot",
            "location_name": "Sulthan Bathery",
            "lat": 11.6621,
            "lon": 76.2654,
            "status": "operational",
            "inventory_summary": "Generators, medical packs, dry rations",
        },
        {
            "id": "RES-HLP-07",
            "name": "SKMJ Ground Emergency Helipad",
            "category": "helipad",
            "location_name": "Kalpetta",
            "lat": 11.6114,
            "lon": 76.0846,
            "status": "operational",
            "inventory_summary": "Cleared daylight landing zone",
        },
    ],
    benchmark_corridors={
        "primary": (11.6085, 76.0830, 11.5553, 76.1350, "Kalpetta -> Meppadi"),
        "secondary": (11.6085, 76.0830, 11.6634, 76.2633, "Kalpetta -> Sulthan Bathery"),
        "river": (11.6085, 76.0830, 11.7375, 76.0772, "Kalpetta -> Panamaram"),
        "bypass": (11.5517, 76.0403, 11.5553, 76.1350, "Vythiri -> Meppadi"),
    },
    demo_hazards=[
        {
            "id": "HZ-DEMO-01",
            "lat": 11.5822,
            "lon": 76.1049,
            "hazard_type": "landslide",
            "severity": "critical",
            "confidence": 0.94,
            "is_blocked": 1,
            "source": "lora",
            "node_id": "LORA-MEP-01",
            "notes": "Fresh landslide mudflow across main Kalpetta-Meppadi hill road (verified by field team)",
            "age_hours": 0.3,
        },
        {
            "id": "HZ-DEMO-02",
            "lat": 11.5885,
            "lon": 76.0967,
            "hazard_type": "flood",
            "severity": "medium",
            "confidence": 0.35,
            "is_blocked": 1,
            "source": "lora",
            "node_id": "LORA-AMB-03",
            "notes": "Stale 18h-old unverified waterlogging rumor on Kalpetta-Meppadi bypass",
            "age_hours": 18.0,
        },
        {
            "id": "HZ-DEMO-03",
            "lat": 11.5642,
            "lon": 76.0680,
            "hazard_type": "fallen_tree",
            "severity": "low",
            "confidence": 0.45,
            "is_blocked": 1,
            "source": "ui",
            "node_id": "LOCAL-UI",
            "notes": "Partial tree branch obstruction reported 7h ago on Vythiri-Kalpetta stretch",
            "age_hours": 7.0,
        },
        {
            "id": "HZ-DEMO-04",
            "lat": 11.6671,
            "lon": 76.0809,
            "hazard_type": "bridge_collapse",
            "severity": "critical",
            "confidence": 0.85,
            "is_blocked": 1,
            "source": "lora",
            "node_id": "LORA-PAN-02",
            "notes": "Structural bridge washout on Mananthavady-Kalpetta road (conservative safety floor enforced)",
            "age_hours": 14.0,
        },
    ],
)


COLOMBO_PROFILE = RegionProfile(
    id="colombo",
    region_name="Colombo District",
    country="Sri Lanka",
    place_query="Colombo District, Western Province, Sri Lanka",
    boundary_path=DATA_DIR / "colombo" / "boundary.gpkg",
    roads_gpkg_path=DATA_DIR / "colombo" / "roads.gpkg",
    graphml_path=DATA_DIR / "colombo" / "roads.graphml",
    default_center=(6.9271, 79.8612),
    towns=[
        {"id": "fort", "name": "Colombo Fort", "lat": 6.9344, "lon": 79.8428, "role": "District Hub"},
        {"id": "dehiwala", "name": "Dehiwala", "lat": 6.8511, "lon": 79.8659, "role": "Coastal South"},
        {"id": "kaduwela", "name": "Kaduwela", "lat": 6.9333, "lon": 79.9833, "role": "Kelani River Basin"},
        {"id": "maharagama", "name": "Maharagama", "lat": 6.8480, "lon": 79.9265, "role": "Inland Hub"},
        {"id": "kolonnawa", "name": "Kolonnawa", "lat": 6.9310, "lon": 79.8920, "role": "Flood Zone"},
        {"id": "homagama", "name": "Homagama", "lat": 6.8440, "lon": 80.0020, "role": "Eastern Corridor"},
    ],
    default_shelters=[
        {
            "id": "SH-CMB-01",
            "name": "Sugathadasa Stadium Relief Center",
            "location_name": "Colombo North",
            "lat": 6.9478,
            "lon": 79.8668,
            "capacity": 600,
            "occupancy": 210,
            "status": "open",
            "supplies_food": "adequate",
            "supplies_water": "adequate",
            "supplies_medical": "adequate",
            "contact": "Colombo DMC Desk",
        },
        {
            "id": "SH-CMB-02",
            "name": "Kaduwela Municipal Relief Hall",
            "location_name": "Kaduwela",
            "lat": 6.9335,
            "lon": 79.9841,
            "capacity": 320,
            "occupancy": 275,
            "status": "near_full",
            "supplies_food": "low",
            "supplies_water": "adequate",
            "supplies_medical": "low",
            "contact": "Kaduwela DS Office",
        },
        {
            "id": "SH-CMB-03",
            "name": "Maharagama Central School Camp",
            "location_name": "Maharagama",
            "lat": 6.8491,
            "lon": 79.9278,
            "capacity": 250,
            "occupancy": 90,
            "status": "open",
            "supplies_food": "adequate",
            "supplies_water": "adequate",
            "supplies_medical": "adequate",
            "contact": "Maharagama Relief Desk",
        },
    ],
    default_resources=[
        {
            "id": "RES-CMB-01",
            "name": "National Hospital of Sri Lanka",
            "category": "hospital",
            "location_name": "Colombo 10",
            "lat": 6.9186,
            "lon": 79.8689,
            "status": "operational",
            "inventory_summary": "Trauma ICU, emergency surgical units, blood bank",
        },
        {
            "id": "RES-CMB-02",
            "name": "DMC Central Relief Logistics Depot",
            "category": "relief_depot",
            "location_name": "Narahenpita",
            "lat": 6.8919,
            "lon": 79.8768,
            "status": "operational",
            "inventory_summary": "Inflatable rescue boats, dry rations, water purifiers",
        },
    ],
    benchmark_corridors={
        "primary": (6.9344, 79.8428, 6.9333, 79.9833, "Colombo Fort -> Kaduwela"),
        "secondary": (6.9344, 79.8428, 6.8480, 79.9265, "Colombo Fort -> Maharagama"),
        "river": (6.9310, 79.8920, 6.8440, 80.0020, "Kolonnawa -> Homagama"),
        "bypass": (6.8511, 79.8659, 6.9333, 79.9833, "Dehiwala -> Kaduwela"),
    },
)


NILGIRIS_PROFILE = RegionProfile(
    id="nilgiris",
    region_name="The Nilgiris, Tamil Nadu",
    country="India",
    place_query="The Nilgiris district, Tamil Nadu, India",
    boundary_path=DATA_DIR / "nilgiris" / "boundary.gpkg",
    roads_gpkg_path=DATA_DIR / "nilgiris" / "roads.gpkg",
    graphml_path=DATA_DIR / "nilgiris" / "roads.graphml",
    default_center=(11.4102, 76.6950),
    towns=[
        {"id": "ooty", "name": "Udhagamandalam (Ooty)", "lat": 11.4102, "lon": 76.6950, "role": "District HQ"},
        {"id": "coonoor", "name": "Coonoor", "lat": 11.3530, "lon": 76.7959, "role": "Ghat Rail Hub"},
        {"id": "gudalur", "name": "Gudalur", "lat": 11.5015, "lon": 76.4917, "role": "Wayanad Border"},
        {"id": "kotagiri", "name": "Kotagiri", "lat": 11.4216, "lon": 76.8617, "role": "Eastern Slope"},
    ],
    default_shelters=[
        {
            "id": "SH-NIL-01",
            "name": "Ooty Govt. Arts College Shelter",
            "location_name": "Udhagamandalam",
            "lat": 11.4125,
            "lon": 76.7010,
            "capacity": 300,
            "occupancy": 110,
            "status": "open",
            "supplies_food": "adequate",
            "supplies_water": "adequate",
            "supplies_medical": "adequate",
            "contact": "Nilgiris Collectorate Control",
        },
        {
            "id": "SH-NIL-02",
            "name": "Coonoor Municipal Relief Center",
            "location_name": "Coonoor",
            "lat": 11.3545,
            "lon": 76.7945,
            "capacity": 220,
            "occupancy": 180,
            "status": "near_full",
            "supplies_food": "low",
            "supplies_water": "adequate",
            "supplies_medical": "adequate",
            "contact": "Coonoor Taluk Office",
        },
    ],
    default_resources=[
        {
            "id": "RES-NIL-01",
            "name": "Govt. Headquarters Hospital Ooty",
            "category": "hospital",
            "location_name": "Udhagamandalam",
            "lat": 11.4090,
            "lon": 76.6980,
            "status": "operational",
            "inventory_summary": "Emergency ward, trauma care, ambulance fleet",
        },
    ],
    benchmark_corridors={
        "primary": (11.4102, 76.6950, 11.3530, 76.7959, "Ooty -> Coonoor"),
        "secondary": (11.4102, 76.6950, 11.5015, 76.4917, "Ooty -> Gudalur"),
        "river": (11.3530, 76.7959, 11.4216, 76.8617, "Coonoor -> Kotagiri"),
        "bypass": (11.5015, 76.4917, 11.3530, 76.7959, "Gudalur -> Coonoor"),
    },
)


REGIONS: Dict[str, RegionProfile] = {
    "wayanad": WAYANAD_PROFILE,
    "colombo": COLOMBO_PROFILE,
    "nilgiris": NILGIRIS_PROFILE,
}


def get_region_profile(region_id: Optional[str] = None) -> RegionProfile:
    rid = (region_id or DEFAULT_REGION_ID).strip().lower()
    if rid not in REGIONS:
        raise ValueError(f"Unknown region '{rid}'. Available regions: {list(REGIONS.keys())}")
    return REGIONS[rid]


def list_regions() -> List[Dict[str, Any]]:
    return [profile.to_summary() for profile in REGIONS.values()]

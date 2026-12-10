"""
One-time online preparation script to acquire a second region dataset
(e.g., Colombo District, Sri Lanka or The Nilgiris, Tamil Nadu) using OSMnx.

Usage:
    python scripts/download_region.py --region colombo
    python scripts/download_region.py --region nilgiris
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import osmnx as ox

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from backend.config import get_region_profile


def download_region(region_id: str) -> None:
    profile = get_region_profile(region_id)
    out_dir = profile.graphml_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"Downloading boundary for {profile.region_name} ({profile.place_query})...")
    boundary = ox.geocode_to_gdf(profile.place_query)
    if boundary.empty:
        raise RuntimeError(f"Could not geocode '{profile.place_query}'.")

    polygon = boundary.geometry.iloc[0]
    print("Downloading drivable road network from OpenStreetMap...")
    graph = ox.graph_from_polygon(
        polygon,
        network_type="drive",
        simplify=True,
        retain_all=True,
    )

    ox.save_graphml(graph, profile.graphml_path)
    nodes, edges = ox.convert.graph_to_gdfs(graph)
    edges.to_file(profile.roads_gpkg_path, layer="roads", driver="GPKG")
    boundary.to_file(profile.boundary_path, layer="boundary", driver="GPKG")

    print(f"Completed '{profile.id}': {len(nodes)} nodes, {len(edges)} road segments.")
    print(f"  Boundary : {profile.boundary_path}")
    print(f"  Roads    : {profile.roads_gpkg_path}")
    print(f"  GraphML  : {profile.graphml_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Download OSMnx GIS dataset for a configured region.")
    parser.add_argument("--region", default="colombo", help="Region ID from backend/config.py (colombo, nilgiris)")
    args = parser.parse_args()
    download_region(args.region)

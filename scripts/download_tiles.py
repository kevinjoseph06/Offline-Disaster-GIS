"""
Offline basemap tile preparation script.

Supports two modes:
1. `--mode local` (default, 100% offline): Rasterizes the region's local GeoPackages
   (district boundary + road network) directly into standard 256x256 PNG XYZ tiles
   under `data/maps/tiles/{z}/{x}/{y}.png` using pure NumPy + zlib (no third-party
   tile server terms-of-use issues and no Internet required).
2. `--mode xyz` (optional online): Fetches XYZ PNG tiles from a permitted tile URL
   template while online for local caching.

Usage:
    python scripts/download_tiles.py --mode local --region wayanad --min-zoom 10 --max-zoom 13
"""

from __future__ import annotations

import argparse
import math
import struct
import sys
import time
import urllib.request
import zlib
from pathlib import Path

import geopandas as gpd
import numpy as np

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from backend.config import get_region_profile

TILES_DIR = BASE_DIR / "data" / "maps" / "tiles"


def deg2num(lat_deg: float, lon_deg: float, zoom: int) -> tuple[int, int]:
    lat_rad = math.radians(lat_deg)
    n = 2.0 ** zoom
    xtile = int((lon_deg + 180.0) / 360.0 * n)
    ytile = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return xtile, ytile


def lonlat_to_pixel_in_tile(
    lon: np.ndarray,
    lat: np.ndarray,
    zoom: int,
    xtile: int,
    ytile: int,
) -> tuple[np.ndarray, np.ndarray]:
    n = 2.0 ** zoom
    px = ((lon + 180.0) / 360.0 * n - xtile) * 256.0
    lat_rad = np.radians(np.clip(lat, -85.0511, 85.0511))
    py = ((1.0 - np.arcsinh(np.tan(lat_rad)) / math.pi) / 2.0 * n - ytile) * 256.0
    return px, py


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    chunk = chunk_type + data
    return struct.pack("!I", len(data)) + chunk + struct.pack("!I", zlib.crc32(chunk) & 0xFFFFFFFF)


def write_rgb_png(path: Path, rgb: np.ndarray) -> None:
    """Encode a (256, 256, 3) uint8 array as a valid standard PNG file."""
    h, w, _ = rgb.shape
    raw = b"".join(b"\x00" + rgb[y].tobytes() for y in range(h))
    ihdr = struct.pack("!IIBBBBB", w, h, 8, 2, 0, 0, 0)
    idat = zlib.compress(raw, level=6)
    png_bytes = (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png_bytes)


def _draw_segment(img: np.ndarray, x0: float, y0: float, x1: float, y1: float, color: tuple[int, int, int], width: int = 1) -> None:
    steps = max(2, int(max(abs(x1 - x0), abs(y1 - y0)) * 1.5) + 1)
    xs = np.rint(np.linspace(x0, x1, steps)).astype(np.int32)
    ys = np.rint(np.linspace(y0, y1, steps)).astype(np.int32)
    mask = (xs >= 0) & (xs < 256) & (ys >= 0) & (ys < 256)
    xs, ys = xs[mask], ys[mask]
    if xs.size == 0:
        return
    if width <= 1:
        img[ys, xs] = color
    else:
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                xx = np.clip(xs + dx, 0, 255)
                yy = np.clip(ys + dy, 0, 255)
                img[yy, xx] = color


def render_local_tiles(region_id: str, min_zoom: int, max_zoom: int) -> int:
    profile = get_region_profile(region_id)
    boundary = gpd.read_file(profile.boundary_path)
    roads = gpd.read_file(profile.roads_gpkg_path)

    minx, miny, maxx, maxy = boundary.total_bounds

    # Pre-extract road coordinate arrays for fast tile clipping
    major_types = {"motorway", "trunk", "primary", "secondary"}
    road_lines: list[tuple[np.ndarray, np.ndarray, bool]] = []
    for _, row in roads.iterrows():
        geom = row.geometry
        if geom is None or geom.is_empty:
            continue
        is_major = str(row.get("highway", "")) in major_types
        geoms = geom.geoms if geom.geom_type == "MultiLineString" else [geom]
        for g in geoms:
            coords = np.asarray(g.coords, dtype=np.float64)
            if len(coords) >= 2:
                road_lines.append((coords[:, 0], coords[:, 1], is_major))

    boundary_rings: list[tuple[np.ndarray, np.ndarray]] = []
    for geom in boundary.geometry:
        polys = geom.geoms if geom.geom_type == "MultiPolygon" else [geom]
        for p in polys:
            coords = np.asarray(p.exterior.coords, dtype=np.float64)
            boundary_rings.append((coords[:, 0], coords[:, 1]))

    bg_color = np.array([236, 241, 245], dtype=np.uint8)
    minor_color = (148, 163, 184)
    major_color = (16, 130, 95)
    boundary_color = (217, 119, 6)

    count = 0
    for z in range(min_zoom, max_zoom + 1):
        x0, y1 = deg2num(miny, minx, z)
        x1, y0 = deg2num(maxy, maxx, z)
        for tx in range(min(x0, x1), max(x0, x1) + 1):
            for ty in range(min(y0, y1), max(y0, y1) + 1):
                img = np.empty((256, 256, 3), dtype=np.uint8)
                img[:, :] = bg_color

                # Draw minor roads first, then major roads, then district boundary
                for is_major_pass in (False, True):
                    color = major_color if is_major_pass else minor_color
                    width = 2 if (is_major_pass and z >= 12) else 1
                    for lons, lats, is_major in road_lines:
                        if is_major != is_major_pass:
                            continue
                        px, py = lonlat_to_pixel_in_tile(lons, lats, z, tx, ty)
                        if px.max() < -4 or px.min() > 260 or py.max() < -4 or py.min() > 260:
                            continue
                        for i in range(len(px) - 1):
                            _draw_segment(img, px[i], py[i], px[i + 1], py[i + 1], color, width=width)

                for lons, lats in boundary_rings:
                    px, py = lonlat_to_pixel_in_tile(lons, lats, z, tx, ty)
                    for i in range(len(px) - 1):
                        _draw_segment(img, px[i], py[i], px[i + 1], py[i + 1], boundary_color, width=2)

                out_file = TILES_DIR / str(z) / str(tx) / f"{ty}.png"
                write_rgb_png(out_file, img)
                count += 1
        print(f"Zoom {z}: rendered tiles (cumulative {count})")

    return count


def fetch_xyz_tiles(region_id: str, min_zoom: int, max_zoom: int, url_template: str, delay_sec: float = 0.25) -> int:
    profile = get_region_profile(region_id)
    boundary = gpd.read_file(profile.boundary_path)
    minx, miny, maxx, maxy = boundary.total_bounds
    count = 0
    for z in range(min_zoom, max_zoom + 1):
        x0, y1 = deg2num(miny, minx, z)
        x1, y0 = deg2num(maxy, maxx, z)
        for tx in range(min(x0, x1), max(x0, x1) + 1):
            for ty in range(min(y0, y1), max(y0, y1) + 1):
                out_file = TILES_DIR / str(z) / str(tx) / f"{ty}.png"
                if out_file.exists():
                    continue
                url = url_template.format(z=z, x=tx, y=ty)
                req = urllib.request.Request(url, headers={"User-Agent": "OfflineDisasterGIS/2.0 (academic-research)"})
                with urllib.request.urlopen(req, timeout=15) as resp:
                    out_file.parent.mkdir(parents=True, exist_ok=True)
                    out_file.write_bytes(resp.read())
                count += 1
                time.sleep(delay_sec)
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Prepare offline basemap PNG tiles.")
    parser.add_argument("--mode", choices=["local", "xyz"], default="local")
    parser.add_argument("--region", default="wayanad")
    parser.add_argument("--min-zoom", type=int, default=10)
    parser.add_argument("--max-zoom", type=int, default=13)
    parser.add_argument("--url-template", default="https://tile.openstreetmap.org/{z}/{x}/{y}.png")
    args = parser.parse_args()

    if args.mode == "local":
        total = render_local_tiles(args.region, args.min_zoom, args.max_zoom)
        print(f"Generated {total} offline PNG tiles in {TILES_DIR}")
    else:
        total = fetch_xyz_tiles(args.region, args.min_zoom, args.max_zoom, args.url_template)
        print(f"Downloaded {total} PNG tiles into {TILES_DIR}")

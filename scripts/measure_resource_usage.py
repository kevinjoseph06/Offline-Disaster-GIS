"""
Resource usage & storage measurement script for Offline Disaster GIS.

Samples CPU%, RSS memory (via psutil if available, or OS process tools),
and local disk footprint of `data/` and `frontend/` over a test window.

Usage:
    python scripts/measure_resource_usage.py --duration 15 --interval 2 --out docs/resource_sample.json
"""

from __future__ import annotations

import argparse
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

BASE_DIR = Path(__file__).resolve().parent.parent


def dir_size_mb(path: Path) -> float:
    if not path.exists():
        return 0.0
    total = sum(p.stat().st_size for p in path.rglob("*") if p.is_file())
    return round(total / (1024 * 1024), 2)


def sample_process_metrics(pid: int) -> Dict[str, Any]:
    try:
        import psutil  # type: ignore

        proc = psutil.Process(pid)
        return {
            "cpu_percent": round(proc.cpu_percent(interval=0.2), 2),
            "rss_mb": round(proc.memory_info().rss / (1024 * 1024), 2),
            "system_cpu_percent": round(psutil.cpu_percent(interval=None), 2),
            "system_ram_used_pct": round(psutil.virtual_memory().percent, 2),
        }
    except ImportError:
        # Lightweight fallback when psutil is not installed
        return {
            "cpu_percent": None,
            "rss_mb": None,
            "note": "Install psutil (pip install psutil) for per-process CPU/RAM sampling.",
        }


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure storage and runtime resource usage.")
    parser.add_argument("--pid", type=int, default=os.getpid(), help="Target server PID (defaults to current PID)")
    parser.add_argument("--duration", type=int, default=10, help="Sampling duration in seconds")
    parser.add_argument("--interval", type=float, default=2.0, help="Sampling interval in seconds")
    parser.add_argument("--out", default="", help="Optional JSON output file path")
    args = parser.parse_args()

    storage = {
        "data_dir_mb": dir_size_mb(BASE_DIR / "data"),
        "tiles_dir_mb": dir_size_mb(BASE_DIR / "data" / "maps" / "tiles"),
        "frontend_dir_mb": dir_size_mb(BASE_DIR / "frontend"),
        "backend_dir_mb": dir_size_mb(BASE_DIR / "backend"),
    }
    storage["total_runtime_mb"] = round(
        storage["data_dir_mb"] + storage["frontend_dir_mb"] + storage["backend_dir_mb"], 2
    )

    samples: List[Dict[str, Any]] = []
    end_t = time.monotonic() + max(1, args.duration)
    while time.monotonic() < end_t:
        s = sample_process_metrics(args.pid)
        s["timestamp"] = datetime.now(timezone.utc).isoformat()
        samples.append(s)
        time.sleep(args.interval)

    report = {
        "measured_at": datetime.now(timezone.utc).isoformat(),
        "target_pid": args.pid,
        "storage_mb": storage,
        "samples": samples,
    }

    text = json.dumps(report, indent=2)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text, encoding="utf-8")
        print(f"Saved resource report to {out_path}")
    else:
        print(text)


if __name__ == "__main__":
    main()

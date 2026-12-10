"""
Multi-node LoRa field test logger.

Polls `/api/lora/feed` during live two-node (e.g., LORA-01 and LORA-02) hardware
testing and writes unique received packets to CSV for range, packet delivery rate,
and synchronization latency analysis.

Usage:
    python scripts/multinode_test_log.py --url http://127.0.0.1:8000 --out docs/lora_field_log.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


def poll_feed(base_url: str, limit: int = 100) -> list[dict]:
    url = f"{base_url.rstrip('/')}/api/lora/feed?limit={limit}"
    with urllib.request.urlopen(url, timeout=5) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data.get("packets", [])


def main() -> None:
    parser = argparse.ArgumentParser(description="Log live LoRa packets to CSV for multi-node tests.")
    parser.add_argument("--url", default="http://127.0.0.1:8000", help="Base URL of Offline Disaster GIS server")
    parser.add_argument("--interval", type=float, default=1.0, help="Polling interval in seconds")
    parser.add_argument("--out", default="docs/lora_field_log.csv", help="Output CSV path")
    args = parser.parse_args()

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    seen_ids: set[str] = set()

    file_exists = out_path.exists()
    with out_path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id",
                "source_node",
                "seq",
                "message_type",
                "rssi",
                "snr",
                "payload_bytes",
                "latency_ms",
                "delivery_status",
                "received_at",
                "recorded_at",
            ],
        )
        if not file_exists:
            writer.writeheader()

        print(f"Polling {args.url}/api/lora/feed every {args.interval}s -> {out_path} (Ctrl+C to stop)")
        try:
            while True:
                try:
                    packets = poll_feed(args.url)
                    for pkt in reversed(packets):
                        pid = str(pkt["id"])
                        if pid in seen_ids:
                            continue
                        seen_ids.add(pid)
                        row = {
                            "id": pid,
                            "source_node": pkt.get("source_node"),
                            "seq": pkt.get("seq"),
                            "message_type": pkt.get("message_type"),
                            "rssi": pkt.get("rssi"),
                            "snr": pkt.get("snr"),
                            "payload_bytes": pkt.get("payload_bytes"),
                            "latency_ms": pkt.get("latency_ms"),
                            "delivery_status": pkt.get("delivery_status"),
                            "received_at": pkt.get("received_at"),
                            "recorded_at": datetime.now(timezone.utc).isoformat(),
                        }
                        writer.writerow(row)
                        f.flush()
                        print(f"[{row['recorded_at']}] {row['source_node']} seq={row['seq']} rssi={row['rssi']} status={row['delivery_status']}")
                except Exception as exc:
                    print(f"Poll warning: {exc}")
                time.sleep(args.interval)
        except KeyboardInterrupt:
            print(f"\nStopped. Recorded {len(seen_ids)} packets to {out_path}")


if __name__ == "__main__":
    main()

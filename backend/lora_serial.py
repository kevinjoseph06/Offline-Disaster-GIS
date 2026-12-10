"""
Optional USB Serial bridge for ESP32 + LoRa Gateway receiver.

Expected line format from gateway_rx.ino over Serial:
    PKT:<raw_payload>|RSSI:<int>|SNR:<float>
or plain compact payload:
    H|N01|11.5818,76.1066|LS|C|0.90|1
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, Optional

from . import lora_codec

try:
    import serial  # type: ignore
    import serial.tools.list_ports  # type: ignore

    SERIAL_AVAILABLE = True
except ImportError:
    serial = None
    SERIAL_AVAILABLE = False


class LoRaSerialBridge:
    """Thread-safe background reader for a USB-connected LoRa gateway."""

    def __init__(self, edge_snapper: Callable[[float, float], Dict[str, Any]]) -> None:
        self._edge_snapper = edge_snapper
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._port_name: Optional[str] = None
        self._baud_rate: int = 115200
        self._connected: bool = False
        self._last_error: Optional[str] = None
        self._packets_received: int = 0

    def list_ports(self) -> list[Dict[str, str]]:
        if not SERIAL_AVAILABLE:
            return []
        return [
            {"device": p.device, "description": p.description or "Serial Port"}
            for p in serial.tools.list_ports.comports()
        ]

    def status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "pyserial_installed": SERIAL_AVAILABLE,
                "connected": self._connected,
                "port": self._port_name,
                "baud_rate": self._baud_rate,
                "packets_received": self._packets_received,
                "last_error": self._last_error,
                "available_ports": self.list_ports(),
            }

    def connect(self, port: str, baud_rate: int = 115200) -> Dict[str, Any]:
        if not SERIAL_AVAILABLE:
            raise RuntimeError(
                "pyserial is not installed. Install with 'pip install pyserial' when connecting LoRa hardware."
            )
        self.disconnect()
        self._stop_event.clear()
        with self._lock:
            self._port_name = port
            self._baud_rate = baud_rate
            self._last_error = None
            self._connected = True

        self._thread = threading.Thread(
            target=self._read_loop,
            args=(port, baud_rate),
            daemon=True,
        )
        self._thread.start()
        return self.status()

    def disconnect(self) -> Dict[str, Any]:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        with self._lock:
            self._connected = False
            self._thread = None
        return self.status()

    @staticmethod
    def _parse_serial_line(line: str) -> tuple[str, int, float]:
        text = line.strip()
        if text.startswith("PKT:"):
            # Format: PKT:<payload>|RSSI:-85|SNR:7.5
            rssi = -85
            snr = 7.5
            if "|RSSI:" in text:
                pkt_part, meta_part = text.split("|RSSI:", 1)
                payload = pkt_part[4:]
                if "|SNR:" in meta_part:
                    rssi_s, snr_s = meta_part.split("|SNR:", 1)
                    rssi = int(float(rssi_s))
                    snr = float(snr_s)
                else:
                    rssi = int(float(meta_part))
                return payload, rssi, snr
            return text[4:], rssi, snr
        return text, -85, 7.5

    def _read_loop(self, port: str, baud_rate: int) -> None:
        try:
            with serial.Serial(port, baud_rate, timeout=1.0) as ser:
                while not self._stop_event.is_set():
                    raw = ser.readline()
                    if not raw:
                        continue
                    line = raw.decode("utf-8", errors="ignore").strip()
                    if not line:
                        continue
                    try:
                        payload, rssi, snr = self._parse_serial_line(line)
                        lora_codec.ingest_packet(
                            raw_payload=payload,
                            edge_snapper=self._edge_snapper,
                            rssi=rssi,
                            snr=snr,
                        )
                        with self._lock:
                            self._packets_received += 1
                    except Exception as exc:
                        with self._lock:
                            self._last_error = f"Packet parse error: {exc}"
        except Exception as exc:
            with self._lock:
                self._connected = False
                self._last_error = str(exc)
            time.sleep(0.1)

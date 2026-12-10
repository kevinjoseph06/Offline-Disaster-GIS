# Raspberry Pi Edge Deployment Guide

## 1. Flash OS & Copy Project
1. Flash **Raspberry Pi OS Lite (64-bit)** onto a 32 GB+ microSD card using Raspberry Pi Imager.
2. Copy the `offline-disaster-gis` repository (including `data/` and `frontend/static/`) to `/home/pi/offline-disaster-gis`.
3. Assign a static IP (`192.168.4.1/24`) to `wlan0` in NetworkManager / `/etc/dhcpcd.conf` before enabling the AP.

## 2. Run Installer
```bash
cd /home/pi/offline-disaster-gis
chmod +x deploy/install_pi.sh
./deploy/install_pi.sh
```

## 3. Verify Service & Local Wi-Fi Access
- Check service logs: `sudo journalctl -u disaster-gis -f`
- Connect a smartphone or laptop to Wi-Fi SSID **`DisasterGIS-Edge`** (password: `disaster-relief-gis`).
- Open **`http://disaster.local:8000`** or **`http://192.168.4.1:8000`** with **no Internet connection**.

## 4. Physical Evidence Checklist (for Review / Report)
- [ ] Boot-to-ready time (`systemd-analyze` + first `/health` 200 OK)
- [ ] RAM & CPU load snapshot (`htop` + `python scripts/measure_resource_usage.py`)
- [ ] Photo/screenshot of smartphone connected to `DisasterGIS-Edge` viewing the Wayanad map

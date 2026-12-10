#!/usr/bin/env bash
set -euo pipefail

APP_DIR="/home/pi/offline-disaster-gis"

echo "=== Installing system dependencies for Offline Disaster GIS ==="
sudo apt-get update
sudo apt-get install -y \
  python3-venv python3-dev build-essential \
  gdal-bin libgdal-dev libspatialindex-dev \
  hostapd dnsmasq

echo "=== Setting up Python virtual environment ==="
cd "$APP_DIR"
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
pip install psutil

echo "=== Enabling systemd service ==="
sudo cp "$APP_DIR/deploy/disaster-gis.service" /etc/systemd/system/disaster-gis.service
sudo systemctl daemon-reload
sudo systemctl enable disaster-gis.service
sudo systemctl restart disaster-gis.service

echo "=== Configuring local Wi-Fi Access Point (disaster.local) ==="
sudo systemctl stop hostapd || true
sudo systemctl stop dnsmasq || true
sudo cp "$APP_DIR/deploy/hostapd.conf" /etc/hostapd/hostapd.conf
sudo cp "$APP_DIR/deploy/dnsmasq.conf" /etc/dnsmasq.conf
sudo systemctl unmask hostapd
sudo systemctl enable hostapd dnsmasq
sudo systemctl restart dnsmasq hostapd

echo "=== Deployment complete ==="
echo "Connect to Wi-Fi SSID 'DisasterGIS-Edge' and open http://disaster.local:8000 or http://192.168.4.1:8000"

from backend.gis import get_road_network_summary
from fastapi import FastAPI
from datetime import datetime, timezone

app = FastAPI(
    title="Offline Disaster GIS",
    description="Offline Geospatial Framework for Disaster Response",
    version="0.1.0"
)


@app.get("/")
def home():
    return {
        "project": "Offline Disaster GIS",
        "status": "Backend is running",
        "message": "Welcome to our disaster response system"
    }


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "timestamp": datetime.now(timezone.utc).isoformat()
    }


@app.get("/project")
def project_information():
    return {
        "project_name": "Offline Geospatial Framework for Disaster Response",
        "pilot_location": "Wayanad, Kerala",
        "modules": [
            "Offline GIS",
            "Edge Computing",
            "LoRa Communication",
            "Hazard-Aware Routing",
            "Resource Management"
        ]
    }
@app.get("/gis/wayanad/summary")
def wayanad_gis_summary():
    return get_road_network_summary()
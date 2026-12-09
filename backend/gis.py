
import os
import osmnx as ox
import geopandas as gpd

# Project data directory
DATA_DIR = os.path.join(
    os.path.dirname(os.path.dirname(__file__)),
    "data"
)

os.makedirs(DATA_DIR, exist_ok=True)

# Wayanad district boundary
PLACE = "Wayanad district, Kerala, India"


def download_wayanad_roads():
    print("Finding Wayanad district boundary...")

    # Retrieve the geographical boundary
    boundary = ox.geocode_to_gdf(PLACE)

    if boundary.empty:
        raise RuntimeError("Wayanad boundary could not be found.")

    polygon = boundary.geometry.iloc[0]

    print("Boundary retrieved.")
    print("Downloading road network...")

    # Download the drivable road network
    graph = ox.graph_from_polygon(
        polygon,
        network_type="drive",
        simplify=True,
        retain_all=True
    )

    print("Road network downloaded.")

    # Save the graph for future routing
    graph_path = os.path.join(
        DATA_DIR,
        "wayanad_roads.graphml"
    )

    ox.save_graphml(graph, graph_path)

    # Convert graph into geographical dataframes
    nodes, edges = ox.convert.graph_to_gdfs(graph)

    # Save road edges as GeoPackage
    roads_path = os.path.join(
        DATA_DIR,
        "wayanad_roads.gpkg"
    )

    edges.to_file(
        roads_path,
        layer="roads",
        driver="GPKG"
    )

    # Save the district boundary
    boundary_path = os.path.join(
        DATA_DIR,
        "wayanad_boundary.gpkg"
    )

    boundary.to_file(
        boundary_path,
        layer="boundary",
        driver="GPKG"
    )

    print("\nDownload completed!")
    print("Nodes:", len(nodes))
    print("Road segments:", len(edges))
    print("Graph saved:", graph_path)
    print("Road data saved:", roads_path)
    print("Boundary saved:", boundary_path)

    return {
        "district": "Wayanad",
        "nodes": len(nodes),
        "road_segments": len(edges),
        "status": "downloaded"
    }

def get_road_network_summary():
    graph_path = os.path.join(
        DATA_DIR,
        "wayanad_roads.graphml"
    )

    if not os.path.exists(graph_path):
        raise FileNotFoundError("Wayanad road network not found.")

    graph = ox.load_graphml(graph_path)

    nodes = list(graph.nodes(data=True))
    edges = list(graph.edges(data=True))

    total_length_km = sum(
        data.get("length", 0)
        for _, _, data in edges
    ) / 1000

    return {
        "district": "Wayanad",
        "network_type": graph.graph.get("network_type", "drive"),
        "nodes": len(nodes),
        "road_segments": len(edges),
        "total_road_length_km": round(total_length_km, 2),
        "coordinate_system": graph.graph.get("crs", "Unknown"),
        "data_source": "OpenStreetMap",
        "storage": "Local GraphML",
        "status": "available"
    }


if __name__ == "__main__":
    download_wayanad_roads()

/* Offline Disaster GIS — Wayanad Decision-Support Dashboard */

if (L && L.Icon && L.Icon.Default) {
    L.Icon.Default.imagePath = "/static/vendor/leaflet/images/";
}

const map = L.map("map", {
    zoomControl: true,
    preferCanvas: true,
}).setView([11.63, 76.12], 11);

const roadRenderer = L.canvas({ padding: 0.5 });

// Optional pre-cached local raster tiles (returns 204 silently if not cached)
L.tileLayer("/api/tiles/{z}/{x}/{y}.png", {
    maxZoom: 17,
    minZoom: 9,
    opacity: 0.45,
}).addTo(map);

// Layer groups
const layers = {
    boundary: L.layerGroup().addTo(map),
    roads: L.layerGroup().addTo(map),
    towns: L.layerGroup().addTo(map),
    shelters: L.layerGroup().addTo(map),
    resources: L.layerGroup().addTo(map),
    hazards: L.layerGroup().addTo(map),
    routes: L.layerGroup().addTo(map),
};

// Application state
const state = {
    mode: "inspect", // inspect | start | end | hazard
    towns: [],
    start: { lat: 11.6085, lon: 76.0830, label: "Kalpetta" },
    end: { lat: 11.5553, lon: 76.1350, label: "Meppadi" },
    decayLambda: 0.12,
    timeOffsetHours: 0,
    hazards: [],
    shelters: [],
    resources: [],
    lastBenchmark: null,
    startMarker: null,
    endMarker: null,
};

function esc(value) {
    return String(value ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
}

async function apiJson(url, options = {}) {
    const res = await fetch(url, {
        headers: { "Content-Type": "application/json", ...(options.headers || {}) },
        ...options,
    });
    if (!res.ok) {
        let detail = `HTTP ${res.status}`;
        try {
            const err = await res.json();
            detail = err.detail || detail;
        } catch (_) {}
        throw new Error(detail);
    }
    return res.json();
}

function showStatusBanner(message, isError = false) {
    const el = document.getElementById("loading");
    el.textContent = message;
    el.classList.toggle("error", isError);
    el.style.display = "block";
    if (!isError) {
        clearTimeout(showStatusBanner._timer);
        showStatusBanner._timer = setTimeout(() => {
            el.style.display = "none";
        }, 2600);
    }
}

/* ---------------- TABS & MODES ---------------- */

document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
        document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
        document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
        btn.classList.add("active");
        document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
    });
});

function setInteractionMode(mode) {
    state.mode = mode;
    document.querySelectorAll(".mode-btn").forEach((b) => {
        b.classList.toggle("active", b.dataset.mode === mode);
    });
    const mapEl = document.getElementById("map");
    mapEl.style.cursor = mode === "inspect" ? "" : "crosshair";
}

document.querySelectorAll(".mode-btn").forEach((btn) => {
    btn.addEventListener("click", () => setInteractionMode(btn.dataset.mode));
});

/* ---------------- LAYER TOGGLES ---------------- */

const togglePairs = [
    ["toggle-roads", "roads"],
    ["toggle-boundary", "boundary"],
    ["toggle-towns", "towns"],
    ["toggle-shelters", "shelters"],
    ["toggle-resources", "resources"],
    ["toggle-hazards", "hazards"],
];
togglePairs.forEach(([id, key]) => {
    document.getElementById(id).addEventListener("change", (e) => {
        if (e.target.checked) {
            layers[key].addTo(map);
        } else {
            map.removeLayer(layers[key]);
        }
    });
});

/* ---------------- START / END MARKERS ---------------- */

function updateEndpointMarkers() {
    layers.routes.clearLayers();
    drawEndpointPins();
}

function drawEndpointPins() {
    if (state.startMarker) layers.routes.removeLayer(state.startMarker);
    if (state.endMarker) layers.routes.removeLayer(state.endMarker);

    state.startMarker = L.circleMarker([state.start.lat, state.start.lon], {
        radius: 8,
        color: "#064e3b",
        weight: 2,
        fillColor: "#10b981",
        fillOpacity: 1,
    })
        .bindTooltip(`START: ${esc(state.start.label)}`, { permanent: false })
        .addTo(layers.routes);

    state.endMarker = L.circleMarker([state.end.lat, state.end.lon], {
        radius: 8,
        color: "#7c2d12",
        weight: 2,
        fillColor: "#f97316",
        fillOpacity: 1,
    })
        .bindTooltip(`DEST: ${esc(state.end.label)}`, { permanent: false })
        .addTo(layers.routes);

    document.getElementById("start-coord-label").textContent =
        `${state.start.lat.toFixed(4)}, ${state.start.lon.toFixed(4)} (${state.start.label})`;
    document.getElementById("end-coord-label").textContent =
        `${state.end.lat.toFixed(4)}, ${state.end.lon.toFixed(4)} (${state.end.label})`;
}

/* ---------------- INITIAL GIS DATA & REGION SWITCHING ---------------- */

async function loadRegionSelector() {
    const data = await apiJson("/api/system/region");
    const sel = document.getElementById("select-region");
    sel.innerHTML = "";
    (data.regions || []).forEach((r) => {
        const label = r.available
            ? `${r.region_name} (${r.country})`
            : `${r.region_name} (${r.country}) — not downloaded`;
        const opt = new Option(label, r.id);
        opt.disabled = !r.available;
        sel.add(opt);
    });
    sel.value = data.active_region.id;
    document.getElementById("hdr-subtitle").textContent =
        `${data.active_region.region_name} Edge Decision Support · Confidence & Time-Aware Routing`;
    return data.active_region;
}

document.getElementById("select-region").addEventListener("change", async (e) => {
    const rid = e.target.value;
    try {
        showStatusBanner(`Switching active region to ${rid}...`);
        const res = await apiJson("/api/system/region", {
            method: "POST",
            body: JSON.stringify({ region_id: rid }),
        });
        document.getElementById("hdr-subtitle").textContent =
            `${res.active_region.region_name} Edge Decision Support · Confidence & Time-Aware Routing`;
        layers.boundary.clearLayers();
        layers.roads.clearLayers();
        layers.towns.clearLayers();
        layers.routes.clearLayers();
        document.getElementById("compare-cards").style.display = "none";
        await loadStaticGis(res.active_region);
        await refreshDynamicData();
    } catch (err) {
        showStatusBanner(err.message, true);
        await loadRegionSelector();
    }
});

async function loadStaticGis(activeRegion = null) {
    const regionLabel = activeRegion ? activeRegion.region_name : "region";
    showStatusBanner(`Loading ${regionLabel} offline GIS dataset...`);
    const [boundaryData, roadsData, townsData] = await Promise.all([
        apiJson("/api/map/boundary"),
        apiJson("/api/map/roads"),
        apiJson("/api/map/towns"),
    ]);

    const boundaryLayer = L.geoJSON(boundaryData, {
        style: {
            color: "#d97706",
            weight: 2.5,
            opacity: 0.9,
            fillColor: "#fbbf24",
            fillOpacity: 0.05,
        },
    }).addTo(layers.boundary);

    L.geoJSON(roadsData, {
        renderer: roadRenderer,
        style(feature) {
            const hw = feature.properties.highway;
            const major = ["motorway", "trunk", "primary", "secondary"].includes(hw);
            return {
                color: major ? "#059669" : "#64748b",
                weight: major ? 2.0 : 0.9,
                opacity: major ? 0.9 : 0.55,
            };
        },
        onEachFeature(feature, layer) {
            layer.on("click", (e) => {
                if (state.mode !== "inspect") {
                    L.DomEvent.stopPropagation(e);
                    handleMapCoordinatePick(e.latlng.lat, e.latlng.lng);
                    return;
                }
                const p = feature.properties;
                const name = esc(p.name || "Unnamed road");
                const len = Number(p.length || 0).toFixed(1);
                const lat = e.latlng.lat.toFixed(5);
                const lon = e.latlng.lng.toFixed(5);
                layer
                    .bindPopup(
                        `<div class="popup-title">${name}</div>
                         <div class="popup-detail">Class: ${esc(p.highway || "road")} · ${len} m</div>
                         <div class="popup-detail">One-way: ${p.oneway ? "Yes" : "No"}</div>
                         <div class="popup-actions">
                            <button class="btn btn-primary btn-sm" onclick="window.__pickStart(${lat},${lon},'${name}')">Set Start</button>
                            <button class="btn btn-secondary btn-sm" onclick="window.__pickEnd(${lat},${lon},'${name}')">Set Dest</button>
                            <button class="btn btn-danger btn-sm" onclick="window.__prefillHazard(${lat},${lon})">+ Hazard</button>
                         </div>`
                    )
                    .openPopup(e.latlng);
            });
        },
    }).addTo(layers.roads);

    document.getElementById("hdr-roads").textContent =
        roadsData.features.length.toLocaleString("en-IN");

    // Populate towns dropdown + labels
    state.towns = townsData.towns || [];
    const startSel = document.getElementById("select-start-town");
    const endSel = document.getElementById("select-end-town");
    startSel.innerHTML = "";
    endSel.innerHTML = "";

    state.towns.forEach((t) => {
        const opt1 = new Option(`${t.name} (${t.role})`, t.id);
        const opt2 = new Option(`${t.name} (${t.role})`, t.id);
        startSel.add(opt1);
        endSel.add(opt2);

        L.marker([t.lat, t.lon], {
            icon: L.divIcon({
                className: "town-label-wrap",
                html: `<span class="town-label">${esc(t.name)}</span>`,
                iconSize: [90, 20],
                iconAnchor: [45, 10],
            }),
        }).addTo(layers.towns);
    });

    if (state.towns.length >= 2) {
        startSel.value = state.towns[0].id;
        endSel.value = state.towns[1].id;
        state.start = { lat: state.towns[0].lat, lon: state.towns[0].lon, label: state.towns[0].name };
        state.end = { lat: state.towns[1].lat, lon: state.towns[1].lon, label: state.towns[1].name };
    }

    startSel.addEventListener("change", () => {
        const t = state.towns.find((x) => x.id === startSel.value);
        if (t) {
            state.start = { lat: t.lat, lon: t.lon, label: t.name };
            drawEndpointPins();
        }
    });
    endSel.addEventListener("change", () => {
        const t = state.towns.find((x) => x.id === endSel.value);
        if (t) {
            state.end = { lat: t.lat, lon: t.lon, label: t.name };
            drawEndpointPins();
        }
    });

    map.fitBounds(boundaryLayer.getBounds(), { padding: [20, 20] });
    drawEndpointPins();
    showStatusBanner(`${regionLabel} offline GIS loaded.`);
}

window.__pickStart = (lat, lon, label) => {
    state.start = { lat, lon, label: label || "Custom Start" };
    drawEndpointPins();
    map.closePopup();
};

window.__pickEnd = (lat, lon, label) => {
    state.end = { lat, lon, label: label || "Custom Dest" };
    drawEndpointPins();
    map.closePopup();
};

window.__prefillHazard = (lat, lon) => {
    document.getElementById("hz-lat").value = Number(lat).toFixed(4);
    document.getElementById("hz-lon").value = Number(lon).toFixed(4);
    document.querySelector('[data-tab="hazards"]').click();
    map.closePopup();
};

async function handleMapCoordinatePick(lat, lon) {
    if (state.mode === "start") {
        state.start = { lat, lon, label: "Map Pick" };
        drawEndpointPins();
        setInteractionMode("inspect");
    } else if (state.mode === "end") {
        state.end = { lat, lon, label: "Map Pick" };
        drawEndpointPins();
        setInteractionMode("inspect");
    } else if (state.mode === "hazard") {
        document.getElementById("hz-lat").value = lat.toFixed(4);
        document.getElementById("hz-lon").value = lon.toFixed(4);
        document.querySelector('[data-tab="hazards"]').click();
        setInteractionMode("inspect");
        showStatusBanner("Road coordinate captured in Hazard form.");
    }
}

map.on("click", (e) => {
    if (state.mode !== "inspect") {
        handleMapCoordinatePick(e.latlng.lat, e.latlng.lng);
    }
});

/* ---------------- DYNAMIC STATE REFRESH ---------------- */

async function refreshDynamicData() {
    const [hzData, shData, resData, loraData] = await Promise.all([
        apiJson(`/api/hazards?decay_lambda=${state.decayLambda}&time_offset_hours=${state.timeOffsetHours}`),
        apiJson("/api/shelters"),
        apiJson("/api/resources"),
        apiJson("/api/lora/feed?limit=30"),
    ]);

    state.hazards = hzData.hazards || [];
    state.shelters = shData.shelters || [];
    state.resources = resData.resources || [];

    renderHazards(state.hazards);
    renderShelters(state.shelters);
    renderResources(state.resources);
    renderLoRaFeed(loraData.packets || []);

    document.getElementById("hdr-hazards").textContent = state.hazards.length;
    document.getElementById("hdr-shelters").textContent = state.shelters.filter(
        (s) => s.status === "open" || s.status === "near_full"
    ).length;
    document.getElementById("hdr-lora").textContent = (loraData.packets || []).length;
}

/* ---------------- HAZARDS RENDERING ---------------- */

function renderHazards(hazards) {
    layers.hazards.clearLayers();
    const listEl = document.getElementById("hazard-list");
    document.getElementById("hazard-list-count").textContent = hazards.length;

    if (!hazards.length) {
        listEl.innerHTML = `<div class="callout">No active hazards reported. Use <strong>Load Demo Scenario</strong> or click a road to report one.</div>`;
        return;
    }

    listEl.innerHTML = "";

    hazards.forEach((h) => {
        const eff = Number(h.effective_influence || 0);
        const radius = 7 + eff * 12;
        const color = eff >= 0.7 ? "#ef4444" : eff >= 0.35 ? "#f59e0b" : "#eab308";

        const circle = L.circleMarker([h.lat, h.lon], {
            radius,
            color: h.safety_floor_applied ? "#a855f7" : color,
            weight: h.safety_floor_applied ? 3 : 2,
            dashArray: h.safety_floor_applied ? "4 3" : null,
            fillColor: color,
            fillOpacity: Math.max(0.22, eff * 0.85),
        }).addTo(layers.hazards);

        circle.bindPopup(
            `<div class="popup-title">${esc(h.hazard_type.replace("_", " ").toUpperCase())} (${esc(h.severity)})</div>
             <div class="popup-detail">Road: ${esc(h.road_name)}</div>
             <div class="popup-detail">Confidence (c): ${h.raw_confidence} · Age: ${h.age_hours}h</div>
             <div class="popup-detail">Effective Influence (I): <strong>${eff.toFixed(3)}</strong></div>
             ${h.safety_floor_applied ? '<div class="popup-detail" style="color:#d8b4fe;">Conservative safety floor active</div>' : ""}
             <div class="popup-detail">Source: ${esc(h.source)} (${esc(h.node_id)})</div>`
        );

        const card = document.createElement("div");
        card.className = "item-card";
        const pct = Math.round(eff * 100);
        card.innerHTML = `
            <div class="item-card-header">
                <div>
                    <div class="item-title">${esc(h.road_name)}</div>
                    <div class="muted-text">${esc(h.hazard_type.replace("_", " "))} · ${esc(h.node_id)}</div>
                </div>
                <div>
                    <span class="badge ${esc(h.severity)}">${esc(h.severity)}</span>
                    ${h.source === "lora" ? '<span class="badge lora">LoRa</span>' : ""}
                    ${h.safety_floor_applied ? '<span class="badge floor">Safety Floor</span>' : ""}
                </div>
            </div>
            <div>c = ${h.raw_confidence} | Δt = ${h.age_hours}h | <strong>I = ${eff.toFixed(3)}</strong> ${h.hard_blocked_proposed ? "(HARD BLOCK)" : "(PENALTY)"}</div>
            <div class="progress-track"><div class="progress-fill ${eff >= 0.7 ? "danger" : eff >= 0.35 ? "warn" : ""}" style="width:${pct}%"></div></div>
            ${h.notes ? `<div class="muted-text">${esc(h.notes)}</div>` : ""}
            <div class="item-actions">
                <button class="btn btn-secondary btn-sm" data-fly="${h.lat},${h.lon}">Fly To</button>
                <button class="btn btn-ghost btn-sm" data-clear="${esc(h.id)}">Mark Cleared</button>
                <button class="btn btn-danger btn-sm" data-del="${esc(h.id)}">Delete</button>
            </div>
        `;
        card.querySelector("[data-fly]").addEventListener("click", () => {
            map.setView([h.lat, h.lon], 14);
            circle.openPopup();
        });
        card.querySelector("[data-clear]").addEventListener("click", async () => {
            await apiJson(`/api/hazards/${encodeURIComponent(h.id)}/clear`, { method: "POST" });
            await refreshDynamicData();
        });
        card.querySelector("[data-del]").addEventListener("click", async () => {
            await apiJson(`/api/hazards/${encodeURIComponent(h.id)}`, { method: "DELETE" });
            await refreshDynamicData();
        });
        listEl.appendChild(card);
    });
}

/* ---------------- SHELTERS & RESOURCES ---------------- */

function renderShelters(shelters) {
    layers.shelters.clearLayers();
    const listEl = document.getElementById("shelter-list");
    document.getElementById("shelter-list-count").textContent = shelters.length;
    listEl.innerHTML = "";

    shelters.forEach((s) => {
        const ratio = s.capacity ? s.occupancy / s.capacity : 1;
        const pct = Math.min(100, Math.round(ratio * 100));
        const fillColor = s.status === "full" ? "#ef4444" : s.status === "near_full" ? "#f59e0b" : "#3b82f6";

        const marker = L.circleMarker([s.lat, s.lon], {
            radius: 7,
            color: "#1e3a8a",
            weight: 2,
            fillColor,
            fillOpacity: 0.95,
        }).addTo(layers.shelters);

        marker.bindPopup(
            `<div class="popup-title">${esc(s.name)}</div>
             <div class="popup-detail">${esc(s.location_name)} · Status: ${esc(s.status)}</div>
             <div class="popup-detail">Occupancy: ${s.occupancy} / ${s.capacity}</div>
             <div class="popup-detail">Food: ${esc(s.supplies_food)} · Water: ${esc(s.supplies_water)} · Med: ${esc(s.supplies_medical)}</div>`
        );

        const card = document.createElement("div");
        card.className = "item-card";
        card.innerHTML = `
            <div class="item-card-header">
                <div>
                    <div class="item-title">${esc(s.name)}</div>
                    <div class="muted-text">${esc(s.location_name)} · ${esc(s.id)}</div>
                </div>
                <span class="badge ${esc(s.status)}">${esc(s.status.replace("_", " "))}</span>
            </div>
            <div>Occupancy: <strong>${s.occupancy} / ${s.capacity}</strong> (${pct}%)</div>
            <div class="progress-track"><div class="progress-fill ${ratio >= 0.9 ? "danger" : ratio >= 0.75 ? "warn" : ""}" style="width:${pct}%"></div></div>
            <div class="muted-text">Supplies — Food: ${esc(s.supplies_food)} · Water: ${esc(s.supplies_water)} · Med: ${esc(s.supplies_medical)}</div>
            <div class="item-actions">
                <button class="btn btn-primary btn-sm" data-route-sh>Route Here</button>
                <button class="btn btn-secondary btn-sm" data-occ-delta="10">+10 Occ</button>
                <button class="btn btn-secondary btn-sm" data-occ-delta="-10">-10 Occ</button>
            </div>
        `;
        card.querySelector("[data-route-sh]").addEventListener("click", async () => {
            state.end = { lat: s.lat, lon: s.lon, label: s.name };
            drawEndpointPins();
            document.querySelector('[data-tab="route"]').click();
            await runRouteComparison();
        });
        card.querySelectorAll("[data-occ-delta]").forEach((btn) => {
            btn.addEventListener("click", async () => {
                const delta = Number(btn.dataset.occDelta);
                const nextOcc = Math.max(0, s.occupancy + delta);
                await apiJson(`/api/shelters/${encodeURIComponent(s.id)}`, {
                    method: "PATCH",
                    body: JSON.stringify({ occupancy: nextOcc }),
                });
                await refreshDynamicData();
            });
        });
        listEl.appendChild(card);
    });
}

function renderResources(resources) {
    layers.resources.clearLayers();
    const listEl = document.getElementById("resource-list");
    document.getElementById("resource-list-count").textContent = resources.length;
    listEl.innerHTML = "";

    resources.forEach((r) => {
        const marker = L.circleMarker([r.lat, r.lon], {
            radius: 6,
            color: "#4c1d95",
            weight: 2,
            fillColor: "#a855f7",
            fillOpacity: 0.9,
        }).addTo(layers.resources);

        marker.bindPopup(
            `<div class="popup-title">${esc(r.name)}</div>
             <div class="popup-detail">${esc(r.category.replace("_", " "))} · ${esc(r.location_name)}</div>
             <div class="popup-detail">Status: ${esc(r.status)}</div>
             <div class="popup-detail">${esc(r.inventory_summary)}</div>`
        );

        const card = document.createElement("div");
        card.className = "item-card";
        card.innerHTML = `
            <div class="item-card-header">
                <div>
                    <div class="item-title">${esc(r.name)}</div>
                    <div class="muted-text">${esc(r.category.replace("_", " "))} · ${esc(r.location_name)}</div>
                </div>
                <span class="badge ${esc(r.status)}">${esc(r.status)}</span>
            </div>
            <div class="muted-text">${esc(r.inventory_summary)}</div>
            <div class="item-actions">
                <button class="btn btn-secondary btn-sm" data-fly-res>Fly To</button>
            </div>
        `;
        card.querySelector("[data-fly-res]").addEventListener("click", () => {
            map.setView([r.lat, r.lon], 14);
            marker.openPopup();
        });
        listEl.appendChild(card);
    });
}

/* ---------------- ROUTING & COMPARISON ---------------- */

async function runRouteComparison() {
    showStatusBanner("Computing Binary vs Confidence/Time-Aware routes...");
    const data = await apiJson("/api/route/compare", {
        method: "POST",
        body: JSON.stringify({
            start_lat: state.start.lat,
            start_lon: state.start.lon,
            end_lat: state.end.lat,
            end_lon: state.end.lon,
            decay_lambda: state.decayLambda,
            time_offset_hours: state.timeOffsetHours,
        }),
    });
    renderRouteComparisonResult(data);
    showStatusBanner("Routes updated.");
}

function renderRouteComparisonResult(data) {
    layers.routes.clearLayers();
    drawEndpointPins();

    const a = data.approach_a_binary;
    const b = data.approach_b_proposed;

    if (a.found && a.geojson) {
        L.geoJSON(a.geojson, {
            style: {
                color: "#f59e0b",
                weight: 5,
                opacity: 0.88,
                dashArray: "10 8",
            },
        })
            .bindPopup(
                `<div class="popup-title">Approach A · Binary Baseline</div>
                 <div class="popup-detail">Distance: ${a.distance_km} km</div>
                 <div class="popup-detail">Est. Time: ${a.estimated_time_min} min</div>
                 <div class="popup-detail">Compute: ${a.compute_time_ms} ms</div>`
            )
            .addTo(layers.routes);
    }

    if (b.found && b.geojson) {
        const proposedLayer = L.geoJSON(b.geojson, {
            style: {
                color: "#10b981",
                weight: 5,
                opacity: 0.95,
            },
        })
            .bindPopup(
                `<div class="popup-title">Approach B · Proposed Safe Route</div>
                 <div class="popup-detail">Distance: ${b.distance_km} km</div>
                 <div class="popup-detail">Est. Time: ${b.estimated_time_min} min</div>
                 <div class="popup-detail">Hazard Exposure: ${b.hazard_exposure}</div>
                 <div class="popup-detail">Compute: ${b.compute_time_ms} ms</div>`
            )
            .addTo(layers.routes);

        map.fitBounds(proposedLayer.getBounds(), { padding: [45, 45] });
    }

    document.getElementById("route-explanation").textContent = data.comparison.explanation;
    document.getElementById("compare-cards").style.display = "grid";

    document.getElementById("metrics-binary").innerHTML = a.found
        ? `<div>Distance: <strong>${a.distance_km} km</strong></div>
           <div>Est. Time: <strong>${a.estimated_time_min} min</strong></div>
           <div>Compute: <strong>${a.compute_time_ms} ms</strong></div>
           <div>Exposure: <strong>${a.hazard_exposure}</strong></div>`
        : `<div style="color:#fca5a5;"><strong>NO ROUTE</strong></div>
           <div>${esc(a.reason)}</div>
           <div>Compute: ${a.compute_time_ms} ms</div>`;

    document.getElementById("metrics-proposed").innerHTML = b.found
        ? `<div>Distance: <strong>${b.distance_km} km</strong></div>
           <div>Est. Time: <strong>${b.estimated_time_min} min</strong></div>
           <div>Compute: <strong>${b.compute_time_ms} ms</strong></div>
           <div>Exposure: <strong>${b.hazard_exposure}</strong></div>`
        : `<div style="color:#fca5a5;"><strong>BLOCKED (SAFETY)</strong></div>
           <div>${esc(b.reason)}</div>
           <div>Compute: ${b.compute_time_ms} ms</div>`;
}

document.getElementById("btn-compare-routes").addEventListener("click", runRouteComparison);

document.getElementById("btn-nearest-shelter").addEventListener("click", async () => {
    showStatusBanner("Finding nearest reachable open shelter...");
    const res = await apiJson("/api/route/nearest-shelter", {
        method: "POST",
        body: JSON.stringify({
            start_lat: state.start.lat,
            start_lon: state.start.lon,
            decay_lambda: state.decayLambda,
            time_offset_hours: state.timeOffsetHours,
        }),
    });
    if (!res.found) {
        showStatusBanner(res.reason || "No reachable shelter.", true);
        return;
    }
    const sh = res.selected_shelter;
    state.end = { lat: sh.lat, lon: sh.lon, label: sh.name };
    renderRouteComparisonResult(res.route_comparison);
    document.getElementById("route-explanation").textContent =
        `Selected Shelter: ${sh.name} (${sh.occupancy}/${sh.capacity} occupied). ` +
        res.route_comparison.comparison.explanation;
    showStatusBanner(`Routed to ${sh.name}`);
});

/* ---------------- RESEARCH SLIDERS ---------------- */

const lambdaSlider = document.getElementById("slider-lambda");
const timeSlider = document.getElementById("slider-time-offset");

lambdaSlider.addEventListener("input", async () => {
    state.decayLambda = Number(lambdaSlider.value);
    document.getElementById("val-lambda").textContent = state.decayLambda.toFixed(2);
    await refreshDynamicData();
});

timeSlider.addEventListener("input", async () => {
    state.timeOffsetHours = Number(timeSlider.value);
    document.getElementById("val-time-offset").textContent = `+${state.timeOffsetHours} h`;
    await refreshDynamicData();
    if (document.getElementById("compare-cards").style.display !== "none") {
        await runRouteComparison();
    }
});

/* ---------------- HAZARD FORM ---------------- */

document.getElementById("hz-confidence").addEventListener("input", (e) => {
    document.getElementById("hz-conf-val").textContent = Number(e.target.value).toFixed(2);
});

document.getElementById("hazard-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    await apiJson("/api/hazards", {
        method: "POST",
        body: JSON.stringify({
            lat: Number(document.getElementById("hz-lat").value),
            lon: Number(document.getElementById("hz-lon").value),
            hazard_type: document.getElementById("hz-type").value,
            severity: document.getElementById("hz-severity").value,
            confidence: Number(document.getElementById("hz-confidence").value),
            age_hours: Number(document.getElementById("hz-age").value),
            is_blocked: document.getElementById("hz-blocked").checked,
            notes: document.getElementById("hz-notes").value,
            source: "ui",
        }),
    });
    await refreshDynamicData();
    showStatusBanner("Hazard snapped to nearest road and saved to SQLite.");
});

/* ---------------- LORA TELEMETRY & SERIAL ---------------- */

const loraPayloadInput = document.getElementById("lora-payload");
function updateLoraByteCounter() {
    const bytes = new TextEncoder().encode(loraPayloadInput.value).length;
    document.getElementById("lora-byte-count").textContent = bytes;
}
loraPayloadInput.addEventListener("input", updateLoraByteCounter);
updateLoraByteCounter();

let loraSimSeq = 101;
document.querySelectorAll("[data-lora-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
        loraSimSeq += 1;
        const p = btn.dataset.loraPreset;
        if (p === "landslide") {
            loraPayloadInput.value = `H|LORA-01|${loraSimSeq}|11.5822,76.1049|LS|C|0.92|1|Mudslide`;
        } else if (p === "rumor") {
            loraPayloadInput.value = `H|LORA-04|${loraSimSeq}|11.5885,76.0967|FL|M|0.30|1|Unverified`;
        } else if (p === "shelter") {
            loraPayloadInput.value = `S|LORA-02|${loraSimSeq}|SH-MEP-02|275/280|N|LAL`;
        }
        updateLoraByteCounter();
    });
});

document.getElementById("lora-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
        const res = await apiJson("/api/lora/ingest", {
            method: "POST",
            body: JSON.stringify({
                raw_payload: loraPayloadInput.value,
                rssi: Number(document.getElementById("lora-rssi").value),
                snr: Number(document.getElementById("lora-snr").value),
            }),
        });
        await refreshDynamicData();
        showStatusBanner(
            res.duplicate
                ? "Duplicate LoRa packet detected and ignored by sync engine."
                : "LoRa packet decoded and applied to local DB."
        );
    } catch (err) {
        showStatusBanner("LoRa error: " + err.message, true);
    }
});

function renderLoRaFeed(packets) {
    const el = document.getElementById("lora-feed-list");
    if (!packets.length) {
        el.innerHTML = `<div class="callout">No LoRa packets received yet.</div>`;
        return;
    }
    el.innerHTML = packets
        .map(
            (p) => `
        <div class="item-card">
            <div class="item-card-header">
                <span class="item-title">${esc(p.source_node)} ${p.seq != null ? `#${p.seq}` : ""} · ${esc(p.message_type)}</span>
                <div>
                    ${p.delivery_status === "duplicate_ignored" ? '<span class="badge duplicate">DUP IGNORED</span>' : ""}
                    <span class="badge lora">${p.payload_bytes}B</span>
                </div>
            </div>
            <div class="mono">${esc(p.raw_payload)}</div>
            <div class="muted-text" style="margin-top:5px;">
                RSSI: ${p.rssi} dBm · SNR: ${p.snr} dB · Latency: ${p.latency_ms} ms · ${esc(p.delivery_status)}
            </div>
        </div>`
        )
        .join("");
}

async function refreshSerialStatus() {
    try {
        const s = await apiJson("/api/lora/serial/status");
        const ports = (s.available_ports || []).map((p) => p.device).join(", ") || "None detected";
        document.getElementById("serial-status-box").innerHTML = `
            <div>pyserial: <strong>${s.pyserial_installed ? "Installed" : "Not installed"}</strong></div>
            <div>Gateway: <strong>${s.connected ? "Connected (" + esc(s.port) + ")" : "Standby (Simulator ready)"}</strong></div>
            <div>Detected Ports: ${esc(ports)}</div>
        `;
    } catch (_) {}
}

document.getElementById("btn-serial-connect").addEventListener("click", async () => {
    const port = document.getElementById("serial-port-input").value.trim();
    if (!port) return;
    try {
        await apiJson("/api/lora/serial/connect", {
            method: "POST",
            body: JSON.stringify({ port }),
        });
        await refreshSerialStatus();
        showStatusBanner(`Connected LoRa Gateway on ${port}`);
    } catch (err) {
        showStatusBanner(err.message, true);
    }
});

/* ---------------- BENCHMARK (O3) ---------------- */

document.getElementById("btn-run-benchmark").addEventListener("click", async () => {
    const out = document.getElementById("benchmark-output");
    out.innerHTML = `<div class="callout">Running 5 routing scenarios on active region...</div>`;
    const res = await apiJson(`/api/experiments/benchmark?decay_lambda=${state.decayLambda}`);
    state.lastBenchmark = res;
    document.getElementById("btn-export-benchmark").disabled = false;

    const rows = res.scenarios
        .map(
            (s) => `
        <tr>
            <td><strong>${esc(s.id)}</strong><br><span class="muted-text">${esc(s.name)}</span></td>
            <td>${s.binary_found ? `${s.binary_distance_km} km<br>(${s.binary_compute_ms} ms)` : "Blocked"}</td>
            <td>${s.proposed_found ? `${s.proposed_distance_km} km<br>(${s.proposed_compute_ms} ms)` : "Blocked"}</td>
            <td>${esc(s.verdict)}</td>
        </tr>`
        )
        .join("");

    out.innerHTML = `
        <div class="callout">
            <strong>${esc(res.region.name)}</strong> (${res.region.nodes.toLocaleString()} nodes · ${res.hardware_profile.dataset_storage_mb} MB)<br>
            Avg Compute — Binary: <strong>${res.avg_binary_compute_ms} ms</strong> |
            Proposed: <strong>${res.avg_proposed_compute_ms} ms</strong> (λ=${res.decay_lambda})
        </div>
        <table class="bench-table">
            <thead><tr><th>Scenario</th><th>Approach A</th><th>Approach B</th><th>Outcome</th></tr></thead>
            <tbody>${rows}</tbody>
        </table>
    `;
});

document.getElementById("btn-run-multiregion").addEventListener("click", async () => {
    const out = document.getElementById("benchmark-output");
    out.innerHTML = `<div class="callout">Running multi-region comparative benchmark...</div>`;
    const res = await apiJson(`/api/experiments/benchmark?decay_lambda=${state.decayLambda}&multi_region=true`);
    state.lastBenchmark = res;
    document.getElementById("btn-export-benchmark").disabled = false;

    const rows = (res.comparison_table || [])
        .map(
            (r) => `
        <tr>
            <td><strong>${esc(r.region_name)}</strong><br><span class="muted-text">${esc(r.country)}</span></td>
            <td>${r.graph_nodes.toLocaleString()} / ${r.graph_edges.toLocaleString()}</td>
            <td>${r.dataset_storage_mb} MB</td>
            <td>${r.avg_binary_compute_ms} / ${r.avg_proposed_compute_ms} ms</td>
        </tr>`
        )
        .join("");

    out.innerHTML = `
        <div class="callout">Evaluated <strong>${res.regions_evaluated}</strong> region(s) (λ=${res.decay_lambda}).</div>
        <table class="bench-table">
            <thead><tr><th>Region</th><th>Nodes / Edges</th><th>Storage</th><th>Avg A / B</th></tr></thead>
            <tbody>${rows}</tbody>
        </table>
    `;
});

document.getElementById("btn-export-benchmark").addEventListener("click", () => {
    if (!state.lastBenchmark) return;
    const blob = new Blob([JSON.stringify(state.lastBenchmark, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "offline_disaster_gis_benchmark.json";
    a.click();
});

/* ---------------- SCENARIO & WI-FI MODAL ---------------- */

document.getElementById("btn-load-scenario").addEventListener("click", async () => {
    await apiJson("/api/scenario/load", { method: "POST" });
    await refreshDynamicData();
    await runRouteComparison();
    showStatusBanner("Wayanad disaster demo scenario loaded!");
});

document.getElementById("btn-reset-scenario").addEventListener("click", async () => {
    await apiJson("/api/scenario/reset", { method: "POST" });
    layers.routes.clearLayers();
    drawEndpointPins();
    document.getElementById("compare-cards").style.display = "none";
    document.getElementById("route-explanation").textContent =
        "State reset. Select Start & Destination or load the demo scenario.";
    await refreshDynamicData();
    showStatusBanner("Dynamic hazards & logs reset.");
});

const wifiModal = document.getElementById("wifi-modal");
document.getElementById("btn-wifi-info").addEventListener("click", async () => {
    const info = await apiJson("/api/system/network-info");
    document.getElementById("wifi-url-list").innerHTML = info.local_urls
        .map((u) => `<div class="wifi-url-item">${esc(u)}</div>`)
        .join("");
    wifiModal.style.display = "grid";
});
document.getElementById("btn-close-wifi").addEventListener("click", () => {
    wifiModal.style.display = "none";
});

/* ---------------- BOOTSTRAP ---------------- */

async function init() {
    try {
        const activeRegion = await loadRegionSelector();
        await loadStaticGis(activeRegion);
        await refreshDynamicData();
        await refreshSerialStatus();
    } catch (err) {
        console.error(err);
        showStatusBanner("Initialization error: " + err.message, true);
    }
}

init();

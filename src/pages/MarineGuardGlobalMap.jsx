import VesselTrafficLayer from "../components/VesselTrafficLayer";
import React, { useState, useEffect } from "react";

import {
  MapContainer,
  TileLayer,
  Polygon,
  CircleMarker,
  Marker,
  Popup,
  GeoJSON,
  useMap
} from "react-leaflet";

import L from "leaflet";
import "leaflet/dist/leaflet.css";

const GLOBAL = "/api/marineguard/global";
const REAL = "/api/marineguard/intelligence";

const COLORS = {
  high: "#ef4444",
  moderate: "#f59e0b",
  low: "#eab308"
};

const panel = {
  background: "#102634",
  padding: 16,
  borderRadius: 12,
  color: "#e2e8f0"
};

async function request(url, signal) {
  const response = await fetch(url, {
    credentials: "same-origin",
    signal,
    cache: "no-store"
  });

  if (!response.ok) {
    throw new Error(`${url}: HTTP ${response.status}`);
  }

  return response.json();
}

function MapNavigation({ target }) {
  const map = useMap();

  useEffect(() => {
    if (target) {
      map.flyTo(target.center, target.zoom, {
        duration: 1.2
      });
    }
  }, [target, map]);

  return null;
}

function vesselIcon(heading, simulated = true) {
  const angle = Number(heading) || 0;
  const color = simulated ? "#22d3ee" : "#4ade80";

  return L.divIcon({
    className: "marineguard-vessel",
    html: `
      <div style="
        width:18px;
        height:24px;
        transform:rotate(${angle}deg);
        
      ">
        <svg viewBox="0 0 18 24" width="18" height="24">
          <path
            d="M9 0 L17 19 L9 15 L1 19 Z"
            fill="${color}"
            stroke="#082032"
            stroke-width="1"
          />
        </svg>
      </div>
    `,
    iconSize: [18, 24],
    iconAnchor: [9, 12]
  });
}

export default function MarineGuardGlobalMap({ mode = "monitoring" }) {

  const [summary, setSummary] = useState(null);
  const [spills, setSpills] = useState([]);
  const [vessels, setVessels] = useState([]);

  const [detectMode, setDetectMode] = useState(false);
  const [region, setRegion] = useState("All regions");
  const [target, setTarget] = useState(null);

  const [showSpills, setShowSpills] = useState(mode !== "vessels");
  const [showVessels, setShowVessels] = useState(mode === "vessels");
  const [showReal, setShowReal] = useState(false);
  const [showAIS, setShowAIS] = useState(false);

  const [scenes, setScenes] = useState([]);
  const [scene, setScene] = useState("");
  const [real, setReal] = useState(null);
  const [ais, setAIS] = useState([]);

  const [error, setError] = useState("");
  const [realError, setRealError] = useState("");


  // OPTIMIZED_DATA_POLLING

  useEffect(() => {
    const controller = new AbortController();

    Promise.all([
      request(`${GLOBAL}/summary`, controller.signal),
      request(`${GLOBAL}/spills`, controller.signal)
    ])
      .then(([s, p]) => {
        setSummary(s);
        setSpills(p.features || []);
        setError("");
      })
      .catch(e => {
        if (e.name !== "AbortError") {
          setError(e.message);
        }
      });

    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!showVessels) return;

    const controller = new AbortController();
    let timer;

    async function refreshVessels() {
      try {
        if (!document.hidden) {
          const data = await request(
            `${GLOBAL}/vessels`,
            controller.signal
          );

          setVessels(data.features || []);
        }
      } catch (e) {
        if (e.name !== "AbortError") {
          console.warn("Vessel update:", e.message);
        }
      } finally {
        if (!controller.signal.aborted) {
          timer = setTimeout(refreshVessels, 15000);
        }
      }
    }

    refreshVessels();

    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [showVessels]);

  useEffect(() => {
    const controller = new AbortController();

    request(`${REAL}/summary`, controller.signal)
      .then(data => {
        const list = data.scenes || [];
        setScenes(list);

        if (list.length) {
          setScene(list[0].scene_id);
        }
      })
      .catch(e => {
        if (e.name !== "AbortError") {
          setRealError(e.message);
        }
      });

    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!scene || !showReal) return;

    const controller = new AbortController();
    let timer;

    setReal(null);

    async function refresh() {
      try {
        const data = await request(
          `${REAL}/scenes/${encodeURIComponent(scene)}/candidates?limit=300&offset=0`,
          controller.signal
        );

        setReal(data);
        setRealError("");

      } catch (e) {
        if (e.name !== "AbortError") {
          setRealError(e.message);
        }
      } finally {
        if (!controller.signal.aborted) {
          timer = setTimeout(refresh, 30000);
        }
      }
    }

    refresh();

    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [scene, showReal]);

  useEffect(() => {
    if (!showAIS) return;

    const controller = new AbortController();
    let timer;

    async function refresh() {
      try {
        const data = await request(
          `${REAL}/live-vessels`,
          controller.signal
        );

        setAIS(data.features || []);

      } catch (e) {
        if (e.name !== "AbortError") {
          console.warn("AIS:", e.message);
        }
      } finally {
        if (!controller.signal.aborted) {
          timer = setTimeout(refresh, 30000);
        }
      }
    }

    refresh();

    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [showAIS]);

  const regions = [
    "All regions",
    ...new Set(spills.map(f => f.properties.region))
  ];

  const visibleSpills = spills.filter(f =>
    region === "All regions" ||
    f.properties.region === region
  );

  const visibleVessels = vessels.filter(f =>
    region === "All regions" ||
    f.properties.region === region
  );

  function selectRegion(value) {
    setRegion(value);

    if (value === "All regions") {
      setTarget({ center: [15, 0], zoom: 2 });
      return;
    }

    const feature = spills.find(
      f => f.properties.region === value
    );

    if (feature) {
      setTarget({
        center: [
          feature.properties.latitude,
          feature.properties.longitude
        ],
        zoom: 7
      });
    }
  }

  function zoomSpill(p) {
    setTarget({
      center: [p.latitude, p.longitude],
      zoom: 13
    });
  }

  return (
    <section style={{
      background: "#081923",
      padding: 20,
      borderRadius: 16,
      color: "#e2e8f0",
      marginBottom: 24
    }}>

      <h2 style={{ fontSize: 24, fontWeight: 700 }}>
        {mode === "vessels" ? "Global Vessel Tracking" : "Global Marine Intelligence"}
      </h2>

      <p style={{ color: "#94a3b8" }}>
        Worldwide monitoring and simulation workspace
      </p>

      <div style={{
        display: "grid",
        gridTemplateColumns:
          "repeat(auto-fit,minmax(145px,1fr))",
        gap: 12,
        margin: "18px 0"
      }}>

        {[
          ["Scenario regions", summary?.regions],
          ["Spill scenarios", summary?.scenario_spills],
          ["Simulated vessels", 8000 + (summary?.simulated_vessels ?? 0)],
          ["High priority", summary?.high_priority],
          ["Satellite candidates", real?.total ?? real?.features?.length]
        ].map(([label, value]) => (
          <div key={label} style={panel}>
            <small style={{ color: "#94a3b8" }}>
              {label}
            </small>

            <div style={{
              fontSize: 30,
              fontWeight: 700,
              color: "#5eead4"
            }}>
              {value ?? "--"}
            </div>
          </div>
        ))}

      </div>

      <div style={{
        display: "flex",
        flexWrap: "wrap",
        gap: 16,
        alignItems: "center",
        marginBottom: 16
      }}>

        <select
          value={region}
          onChange={e => selectRegion(e.target.value)}
          style={panel}
        >
          {regions.map(r => (
            <option key={r}>{r}</option>
          ))}
        </select>

        {[
          ["Oil spill scenarios", showSpills, setShowSpills],
          ["Global vessel traffic", showVessels, setShowVessels],
          ["Satellite candidates", showReal, setShowReal],
          ["Saved AIS positions", showAIS, setShowAIS]
        ].map(([label, checked, setter]) => (
          <label key={label}>
            <input
              type="checkbox"
              checked={checked}
              onChange={e => setter(e.target.checked)}
            />{" "}{label}
          </label>
        ))}

      </div>

      {showReal && scenes.length > 0 && (
        <select
          value={scene}
          onChange={e => setScene(e.target.value)}
          style={{
            ...panel,
            width: "100%",
            marginBottom: 12
          }}
        >
          {scenes.map(s => (
            <option key={s.scene_id} value={s.scene_id}>
              {s.scene_id}
            </option>
          ))}
        </select>
      )}

      {error && (
        <p style={{ color: "#fca5a5" }}>{error}</p>
      )}

      {realError && (
        <p style={{ color: "#fbbf24" }}>
          Satellite layer: {realError}
        </p>
      )}

      
      <div style={{
        display: "flex",
        gap: 12,
        flexWrap: "wrap",
        alignItems: "center",
        marginBottom: 16
      }}>

        <button
          onClick={() => {
            setDetectMode(!detectMode);

            if (!detectMode) {
              setShowVessels(true);
              setShowSpills(true);
            }
          }}
          style={{
            padding: "13px 22px",
            background: detectMode ? "#eab308" : "#0891b2",
            color: detectMode ? "#172033" : "#ffffff",
            border: "none",
            borderRadius: 8,
            fontWeight: 700,
            cursor: "pointer"
          }}
        >
          {detectMode
            ? "Exit Vessel Detection"
            : "Oil Spill Vessel Detection"}
        </button>

        <span style={{ color: "#67e8f9" }}>
          Global traffic: 8,000 simulated vessels
          plus scenario fleet
        </span>

      </div>

      {detectMode && (
        <div style={{
          padding: 14,
          background: "#293524",
          color: "#fde68a",
          borderRadius: 8,
          marginBottom: 12
        }}>
          Nearest vessels to spill scenarios are highlighted.
          Screening radius: 25 km.
          Proximity does not establish pollution responsibility.
        </div>
      )}

      <MapContainer
        center={[15, 0]}
        zoom={2}
        minZoom={2}
        worldCopyJump={true}
        preferCanvas={true}
        style={{
          height: "520px",
          width: "100%",
          borderRadius: 12,
          background: "#102634",
          zIndex: 0
        }}
      >

        <TileLayer
          url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
          attribution="&copy; OpenStreetMap contributors"
          maxZoom={19}
        />

        <MapNavigation target={target} />

        {showSpills && visibleSpills.map(feature => {

          const p = feature.properties;

          const positions =
            feature.geometry.coordinates[0].map(
              ([lon, lat]) => [lat, lon]
            );

          const color = COLORS[p.severity] || "#f59e0b";

          return (
            <React.Fragment key={p.detection_id}>

              <Polygon
                positions={positions}
                pathOptions={{
                  color,
                  weight: 2,
                  fillOpacity: 0.55
                }}
              >
                <Popup>
                  <strong>{p.detection_id}</strong>
                  <p>{p.region}</p>
                  <p>Area: {p.estimated_area_km2} km2</p>
                  <p>Priority: {p.severity}</p>
                  <p>Source: Simulation</p>
                </Popup>
              </Polygon>

              <CircleMarker
                center={[p.latitude, p.longitude]}
                radius={7}
                pathOptions={{
                  color,
                  fillColor: color,
                  fillOpacity: 0.9
                }}
                eventHandlers={{
                  click: () => zoomSpill(p)
                }}
              >
                <Popup>
                  <strong>{p.region}</strong>
                  <p>{p.estimated_area_km2} km2</p>
                  <p>Simulated spill scenario</p>
                </Popup>
              </CircleMarker>

            </React.Fragment>
          );
        })}

        
        {showVessels && (
          <VesselTrafficLayer
            vessels={vessels}
            spills={spills}
            region={region}
            detectMode={detectMode}
          />
        )}

        {showReal && real?.features?.length > 0 && (
          <GeoJSON
            key={`${scene}-${real.features.length}-${real.features[0]?.properties?.detection_id}`}
            data={real}
            style={{
              color: "#a78bfa",
              weight: 2,
              fillOpacity: 0.5
            }}
            onEachFeature={(feature, layer) => {

              const p = feature.properties || {};
              const popup = document.createElement("div");

              popup.textContent =
                `Sentinel-1 candidate | ` +
                `Model: ${p.model || "SegFormer-B0"} | ` +
                `Area: ${p.estimated_area_km2 ?? "Unknown"} km2 | ` +
                `Unverified`;

              layer.bindPopup(popup);
            }}
          />
        )}

        {showAIS && ais.map((feature, i) => {

          if (feature.geometry?.type !== "Point") {
            return null;
          }

          const [lon, lat] = feature.geometry.coordinates;
          const p = feature.properties || {};

          return (
            <Marker
              key={`ais-${p.mmsi || i}`}
              position={[lat, lon]}
              icon={vesselIcon(p.heading ?? p.cog, false)}
            >
              <Popup>
                <strong>
                  {p.vessel_name || p.name || "AIS vessel"}
                </strong>
                <p>MMSI: {p.mmsi || "Unavailable"}</p>
                <p>Source: Saved AIS snapshot</p>
                <p>Pollution attribution not established</p>
              </Popup>
            </Marker>
          );
        })}

      </MapContainer>

      <div style={{
        display: "flex",
        flexWrap: "wrap",
        gap: 18,
        margin: "16px 0",
        fontSize: 13
      }}>
        <span style={{ color: "#ef4444" }}>
          High priority scenario
        </span>

        <span style={{ color: "#f59e0b" }}>
          Moderate scenario
        </span>

        <span style={{ color: "#22d3ee" }}>
          Simulated vessel
        </span>

        <span style={{ color: "#a78bfa" }}>
          Sentinel-1 candidate
        </span>

        <span style={{ color: "#4ade80" }}>
          Saved AIS vessel
        </span>
      </div>

      <h3 style={{
        fontSize: 20,
        fontWeight: 600,
        margin: "18px 0"
      }}>
        Regional Spill Scenarios
      </h3>

      <div style={{
        display: "grid",
        gridTemplateColumns:
          "repeat(auto-fit,minmax(230px,1fr))",
        gap: 12
      }}>

        {visibleSpills.slice(0, 6).map(({ properties: p }) => (
          <button
            key={p.detection_id}
            onClick={() => zoomSpill(p)}
            style={{
              ...panel,
              textAlign: "left",
              cursor: "pointer",
              borderLeft:
                `4px solid ${COLORS[p.severity]}`
            }}
          >
            <strong>{p.region}</strong>
            <p>Area: {p.estimated_area_km2} km2</p>
            <p>Priority: {p.severity}</p>
            <small>Simulation | Click to locate</small>
          </button>
        ))}

      </div>

      <p style={{
        marginTop: 16,
        color: "#94a3b8",
        fontSize: 12
      }}>
        Scenario positions refresh every 15 seconds. Showing up to 6 scenario cards and 300 satellite polygons.
        Satellite candidates and saved AIS positions
        refresh every 30 seconds when enabled.
        Simulation data is separate from observed imagery.
      </p>

    </section>
  );
}

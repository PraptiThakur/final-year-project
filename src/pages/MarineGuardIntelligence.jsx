import React, { useEffect, useState } from "react";
import {
  MapContainer,
  TileLayer,
  GeoJSON,
  useMap
} from "react-leaflet";
import L from "leaflet";
import "leaflet/dist/leaflet.css";

const API = "/api/marineguard/intelligence";

async function getData(path, signal, optional = false) {
  const response = await fetch(`${API}${path}`, {
    credentials: "same-origin",
    signal
  });

  if (optional && response.status === 404) {
    return null;
  }

  if (!response.ok) {
    throw new Error(`API error: ${response.status}`);
  }

  return response.json();
}

function FitBounds({ layers }) {
  const map = useMap();

  useEffect(() => {
    const bounds = L.latLngBounds([]);

    layers.filter(Boolean).forEach(data => {
      const layer = L.geoJSON(data);
      const next = layer.getBounds();

      if (next.isValid()) bounds.extend(next);
    });

    if (bounds.isValid()) {
      map.fitBounds(bounds, {
        padding: [25, 25],
        maxZoom: 12
      });
    }

    map.invalidateSize();
  }, [layers, map]);

  return null;
}

function bindPopup(feature, layer) {
  const p = feature.properties || {};
  const content = document.createElement("div");

  const entries = [
    ["Vessel", p.name || p.vessel_name],
    ["MMSI", p.mmsi],
    ["Last seen", p.seen],
    ["Model score", p.mean_model_score],
    ["Area km2", p.estimated_area_km2],
    ["Wind m/s", p.wind_speed_ms],
    ["Wind assessment", p.wind_assessment],
    ["Windage", p.windage],
    ["Status", p.verification || p.status]
  ];

  entries.forEach(([label, value]) => {
    if (value === undefined || value === null) return;

    const line = document.createElement("div");
    line.textContent = `${label}: ${value}`;
    content.appendChild(line);
  });

  layer.bindPopup(content);
}

export default function MarineGuardIntelligence() {
  const [summary, setSummary] = useState(null);
  const [scene, setScene] = useState("");
  const [mode, setMode] = useState("historical");
  const [filter, setFilter] = useState(
    "favorable_wind_conditions"
  );
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    const controller = new AbortController();

    getData("/summary", controller.signal)
      .then(data => {
        setSummary(data);
        setScene(previous =>
          previous || data.scenes?.[0]?.scene_id || ""
        );
      })
      .catch(e => {
        if (e.name !== "AbortError") setError(e.message);
      });

    return () => controller.abort();
  }, [refresh]);

  useEffect(() => {
    const controller = new AbortController();

    setResult(null);
    setError("");

    async function load() {
      if (mode === "vessels") {
        const vessels = await getData(
          "/live-vessels", controller.signal
        );

        setResult({ vessels });
        return;
      }

      if (!scene) return;

      const id = encodeURIComponent(scene);

      const [candidates, trajectories] = await Promise.all([
        getData(
          `/scenes/${id}/candidates?wind=${filter}&limit=500`,
          controller.signal
        ),
        getData(
          `/scenes/${id}/trajectories`,
          controller.signal,
          true
        )
      ]);

      setResult({ candidates, trajectories });
    }

    load().catch(e => {
      if (e.name !== "AbortError") setError(e.message);
    });

    return () => controller.abort();
  }, [scene, mode, filter, refresh]);

  const stats = [
    ["Candidate polygons", summary?.raw_candidate_polygons],
    ["Low-wind risk", summary?.low_wind_candidates],
    ["Favorable wind", summary?.favorable_wind_candidates],
    ["Trajectory scenarios", summary?.trajectory_scenarios],
    ["AIS snapshot vessels", summary?.mumbai_snapshot_vessels],
    ["Confirmed oil spills", summary?.confirmed_oil_spills]
  ];

  const layers = result
    ? Object.values(result).filter(Boolean)
    : [];

  return (
    <section style={{
      padding: 20,
      margin: "20px 0",
      borderRadius: 16,
      background: "#0f172a",
      color: "#e2e8f0",
      border: "1px solid #334155"
    }}>
      <h2 style={{ fontSize: 22, fontWeight: 700 }}>
        MarineGuard Unified Intelligence
      </h2>

      <p style={{ color: "#94a3b8", marginBottom: 16 }}>
        Satellite AI, environmental analysis and AIS monitoring
      </p>

      <div style={{
        display: "grid",
        gridTemplateColumns: "repeat(auto-fit,minmax(145px,1fr))",
        gap: 12
      }}>
        {stats.map(([label, value]) => (
          <div key={label} style={{
            background: "#1e293b",
            padding: 16,
            borderRadius: 12
          }}>
            <div style={{ fontSize: 12, color: "#94a3b8" }}>
              {label}
            </div>
            <div style={{ fontSize: 26, fontWeight: 700 }}>
              {value ?? "--"}
            </div>
          </div>
        ))}
      </div>

      <div style={{
        display: "flex",
        gap: 10,
        flexWrap: "wrap",
        margin: "20px 0"
      }}>
        <select value={mode}
          onChange={e => setMode(e.target.value)}
          style={controlStyle}>
          <option value="historical">Satellite intelligence</option>
          <option value="vessels">Mumbai AIS snapshot</option>
        </select>

        {mode === "historical" && (
          <>
            <select value={scene}
              onChange={e => setScene(e.target.value)}
              style={{ ...controlStyle, maxWidth: 300 }}>
              {summary?.scenes?.map(s => (
                <option key={s.scene_id} value={s.scene_id}>
                  {s.scene_id}
                </option>
              ))}
            </select>

            <select value={filter}
              onChange={e => setFilter(e.target.value)}
              style={controlStyle}>
              <option value="favorable_wind_conditions">
                Favorable wind candidates
              </option>
              <option value="low_wind_lookalike_risk">
                Low-wind risk
              </option>
              <option value="all">All candidates</option>
            </select>
          </>
        )}

        <button style={controlStyle}
          onClick={() => setRefresh(n => n + 1)}>
          Reload data
        </button>
      </div>

      {error && (
        <p style={{ color: "#fca5a5" }}>{error}</p>
      )}

      {mode === "vessels" && (
        <p style={{ marginBottom: 12, fontSize: 13 }}>
          Snapshot retrieved: {
            result?.vessels?.metadata?.retrieved_at || "Unavailable"
          }
          {" | "}Coverage may be incomplete.
        </p>
      )}

      {mode === "historical" && result?.candidates && (
        <p style={{ marginBottom: 12, fontSize: 13 }}>
          Showing {result.candidates.features.length} of {
            result.candidates.total
          } matching candidates. All detections are unverified.
        </p>
      )}

      <MapContainer preferCanvas={true}
        center={[19.0, 72.7]}
        zoom={7}
        style={{
          height: 500,
          width: "100%",
          borderRadius: 12,
          zIndex: 0
        }}
      >
        <TileLayer
          attribution="&copy; OpenStreetMap contributors"
          url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
        />

        <FitBounds layers={layers} />

        {result?.candidates && (
          <GeoJSON
            key={`candidates-${scene}-${filter}-${refresh}`}
            data={result.candidates}
            style={feature => ({
              color: feature.properties.wind_assessment ===
                "low_wind_lookalike_risk"
                ? "#f59e0b" : "#22c55e",
              weight: 1,
              fillOpacity: 0.4
            })}
            onEachFeature={bindPopup}
          />
        )}

        {result?.trajectories && (
          <GeoJSON
            key={`trajectory-${scene}-${refresh}`}
            data={result.trajectories}
            style={{
              color: "#38bdf8",
              weight: 3,
              dashArray: "6 5"
            }}
            onEachFeature={bindPopup}
          />
        )}

        {result?.vessels && (
          <GeoJSON
            key={`vessels-${refresh}`}
            data={result.vessels}
            pointToLayer={(feature, latlng) =>
              L.circleMarker(latlng, {
                radius: 5,
                color: "#2563eb",
                fillColor: "#60a5fa",
                fillOpacity: 0.9,
                weight: 2
              })
            }
            onEachFeature={bindPopup}
          />
        )}
      </MapContainer>

      <div style={{ marginTop: 12, fontSize: 13 }}>
        {mode === "historical"
          ? "Green: favorable wind | Amber: low-wind risk | Blue: hypothetical trajectories"
          : "Blue markers: AIS vessel positions in saved snapshot"}
      </div>
    </section>
  );
}

const controlStyle = {
  background: "#1e293b",
  border: "1px solid #475569",
  color: "#e2e8f0",
  padding: "10px 12px",
  borderRadius: 8,
  cursor: "pointer"
};

import { ReportCandidate } from "./MarineGuardReporting";
import "./MarineGuardPatternDashboard.css";
import React, { useEffect, useState } from "react";
import {
  MapContainer,
  TileLayer,
  GeoJSON,
  useMap
} from "react-leaflet";
import L from "leaflet";
import "leaflet/dist/leaflet.css";

const API = "/api/marineguard/patterns";

const COLORS = {
  linear: "#f59e0b",
  compact: "#38bdf8",
  irregular: "#a78bfa",
  fragmented: "#f472b6"
};

const panel = {
  background: "#101c2c",
  border: "1px solid #26394c",
  borderRadius: 14,
  padding: 20,
  color: "#e2e8f0"
};

const control = {
  background: "#142437",
  color: "#e2e8f0",
  border: "1px solid #334155",
  borderRadius: 8,
  padding: "10px 14px"
};

async function request(path, signal) {
  const response = await fetch(API + path, {
    credentials: "same-origin",
    signal
  });

  if (response.status === 401) {
    throw new Error("Session expired. Please sign in again.");
  }

  if (!response.ok) {
    throw new Error(`Request failed: ${response.status}`);
  }

  return response.json();
}

function FitCandidates({ data }) {
  const map = useMap();

  useEffect(() => {
    if (!data?.features?.length) return;

    const bounds = L.geoJSON(data).getBounds();

    if (bounds.isValid()) {
      map.fitBounds(bounds, {
        padding: [25, 25],
        maxZoom: 12
      });
    }
  }, [data, map]);

  return null;
}

function number(value, digits = 2) {
  if (value === null || value === undefined) return "Unavailable";
  const n = Number(value);
  return Number.isFinite(n) ? n.toFixed(digits) : "Unavailable";
}

export default function MarineGuardPatternDashboard() {

  const [summary, setSummary] = useState(null);
  const [scene, setScene] = useState("");
  const [pattern, setPattern] = useState("all");
  const [data, setData] = useState(null);
  const [selected, setSelected] = useState(null);
  const [investigation, setInvestigation] = useState(null);
  const [investigationError, setInvestigationError] = useState("");

  useEffect(() => {
    setInvestigation(null);
    setInvestigationError("");

    if (!selected?.detection_id || !scene) return;

    const controller = new AbortController();

    request(
      `/scenes/${encodeURIComponent(scene)}/investigation` +
      `?detection_id=${encodeURIComponent(selected.detection_id)}`,
      controller.signal
    )
      .then(setInvestigation)
      .catch(err => {
        if (err.name !== "AbortError") {
          setInvestigationError(err.message);
        }
      });

    return () => controller.abort();

  }, [selected, scene]);
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const limit = 500;

  useEffect(() => {
    const controller = new AbortController();

    async function load() {
      try {
        const result = await request(
          "/summary", controller.signal
        );

        setSummary(result);

        setScene(previous =>
          previous ||
          result.scene_reports?.[0]?.scene_id ||
          ""
        );

        setError("");
      } catch (err) {
        if (err.name !== "AbortError") {
          setError(err.message);
        }
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      }
    }

    load();

    const timer = setInterval(load, 60000);

    return () => {
      controller.abort();
      clearInterval(timer);
    };
  }, [revision]);

  useEffect(() => {
    if (!scene) return;

    const controller = new AbortController();

    setLoading(true);
    setSelected(null);
    setData(null);

    request(
      `/scenes/${encodeURIComponent(scene)}` +
      `?pattern=${pattern}&limit=${limit}&offset=${offset}`,
      controller.signal
    )
      .then(result => {
        setData(result);
        setError("");
      })
      .catch(err => {
        if (err.name !== "AbortError") {
          setError(err.message);
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });

    return () => controller.abort();

  }, [scene, pattern, offset, revision]);

  useEffect(() => {
    const handler = e => {
      if (summary?.scene_reports?.some(s => s.scene_id === e.detail)) {
        setScene(e.detail); setOffset(0);
      }
    };
    window.addEventListener("mg-ai-scene", handler);
    return () => window.removeEventListener("mg-ai-scene", handler);
  }, [summary]);
  const currentScene = summary?.scene_reports?.find(s => s.scene_id === scene);
  const counts = summary?.pattern_counts || {};

  const stats = [
    ["Analyzed candidates", summary?.analyzed_candidates || 0],
    ["Satellite scenes", summary?.scenes || 0],
    ["Linear patterns", counts.linear || 0],
    ["Compact patterns", counts.compact || 0],
    ["Irregular patterns", counts.irregular || 0],
    ["Confirmed spills", summary?.confirmed_oil_spills || 0]
  ];

  function style(feature) {
    const color =
      COLORS[feature.properties?.pattern_type] || "#94a3b8";

    return {
      color,
      fillColor: color,
      weight: 1.5,
      fillOpacity: 0.45
    };
  }

  function bindFeature(feature, layer) {
    const p = feature.properties || {};

    const tooltip = document.createElement("span");

    tooltip.textContent =
      `${p.pattern_type || "Unknown"} candidate`;

    layer.bindTooltip(tooltip);

    layer.on("click", () => setSelected(p));
  }

  return (
    <section className="mg-pattern-dashboard" style={{ ...panel, marginTop: 24 }}>

      <div style={{
        display: "flex",
        justifyContent: "space-between",
        alignItems: "center",
        flexWrap: "wrap",
        gap: 12
      }}>
        <div>
          <h2 style={{ margin: 0 }}>
            AI Pattern Intelligence
          </h2>

          <p style={{ color: "#94a3b8" }}>
            Sentinel-1 SAR | SegFormer-B0 |
            Geometric analysis
          </p>
        </div>

        <button
          style={control}
          onClick={() => setRevision(v => v + 1)}
        >
          Refresh Results
        </button>
      </div>

      <div style={{
        display: "grid",
        gridTemplateColumns:
          "repeat(auto-fit,minmax(150px,1fr))",
        gap: 12,
        marginBottom: 20
      }}>
        {stats.map(([label, value]) => (
          <div key={label} style={{
            ...panel,
            background: "#142437",
            padding: 16
          }}>
            <small style={{ color: "#94a3b8" }}>
              {label}
            </small>

            <h2 style={{ margin: "8px 0 0" }}>
              {Number(value).toLocaleString()}
            </h2>
          </div>
        ))}
      </div>

      <div style={{
        display: "flex",
        flexWrap: "wrap",
        gap: 12,
        marginBottom: 16
      }}>

        <select
          style={{ ...control, maxWidth: "100%" }}
          value={scene}
          onChange={e => {
            setScene(e.target.value);
            setOffset(0);
            window.dispatchEvent(new CustomEvent("mg-pattern-scene", {detail:e.target.value}));
          }}
        >
          <option value="">Select satellite scene</option>

          {(summary?.scene_reports || []).map(item => (
            <option
              key={item.scene_id}
              value={item.scene_id}
            >
              {item.region || "Unknown region"} | {item.acquisition_time?.slice(0,16).replace("T"," ") || "Unknown date"} UTC
            </option>
          ))}
        </select>

        <select
          style={control}
          value={pattern}
          onChange={e => {
            setPattern(e.target.value);
            setOffset(0);
          }}
        >
          <option value="all">All patterns</option>
          <option value="linear">Linear</option>
          <option value="compact">Compact</option>
          <option value="irregular">Irregular</option>
          <option value="fragmented">Fragmented</option>
        </select>

      </div>

      {error && (
        <p role="alert" style={{ color: "#fca5a5" }}>
          {error}
        </p>
      )}

      {loading && <p>Loading satellite analysis...</p>}

      <div style={{
        display: "grid",
        gridTemplateColumns:
          "repeat(auto-fit,minmax(min(100%,340px),1fr))",
        gap: 16
      }}>

        <div style={{
          height: 500,
          overflow: "hidden",
          borderRadius: 12,
          isolation: "isolate"
        }}>

          <MapContainer
            center={[20, 65]}
            zoom={3}
            style={{ height: "100%", width: "100%" }}
            preferCanvas={true}
          >

            <TileLayer
              attribution="&copy; OpenStreetMap contributors"
              url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
            />

            {data && (
              <>
                <GeoJSON
                  key={`${scene}-${pattern}-${offset}-${revision}`}
                  data={data}
                  style={style}
                  onEachFeature={bindFeature}
                />

                <FitCandidates data={data} />
              </>
            )}

          </MapContainer>
        </div>

        <div style={panel}>
          <h3>Candidate Investigation</h3>
          {selected?.detection_id && <ReportCandidate key={`${scene}:${selected.detection_id}`} scene={scene} selected={selected} />}
          {currentScene && <div style={{...panel,background:"#142437",marginBottom:12}}>
            <strong>Monitoring region: {currentScene.region || "Unknown"}</strong>
            <p>Acquisition: {currentScene.acquisition_time || "Unavailable"}</p>
            <p>{data?.total ?? 0} candidates in current filter</p>
          </div>}

          {!selected ? (
            <p style={{ color: "#94a3b8" }}>
              Select a detected polygon on the map
              to inspect its AI and environmental evidence.
            </p>
          ) : (
            <>
              <h2 style={{
                color: COLORS[selected.pattern_type],
                textTransform: "capitalize"
              }}>
                {selected.pattern_type} pattern
              </h2>

              <h3 style={{ color: "#38bdf8", marginTop: 24 }}>
                Geographic Intelligence
              </h3>

              {investigationError && (
                <p style={{color:"#fca5a5"}}>
                  {investigationError}
                </p>
              )}

              {!investigation && !investigationError && (
                <p>Analyzing geographic and vessel evidence...</p>
              )}

              {investigation && (
                <>
                  {[
                    ["Ocean monitoring region", investigation.monitoring_region],
                    ["Nearest mapped country", investigation.nearest_country],
                    ["Latitude", investigation.latitude],
                    ["Longitude", investigation.longitude],
                    ["Distance to country",
                      investigation.country_distance_km != null
                      ? investigation.country_distance_km + " km"
                      : null],
                    ["Satellite acquisition", investigation.acquisition_time]
                  ].map(([label,value]) => (
                    <div key={label} style={{
                      display:"flex",
                      justifyContent:"space-between",
                      gap:12,
                      padding:"12px 0",
                      borderBottom:"1px solid #26394c"
                    }}>
                      <span style={{color:"#94a3b8"}}>{label}</span>
                      <strong style={{textAlign:"right"}}>
                        {value ?? "Unavailable"}
                      </strong>
                    </div>
                  ))}

                  <h3 style={{marginTop:24}}>
                    Vessel Intelligence
                  </h3>

                  {[
                    ["Nearest recorded vessel", investigation.nearest_vessel],
                    ["Vessel MMSI", investigation.vessel_mmsi],
                    ["Distance from candidate",
                      investigation.vessel_distance_km != null
                      ? investigation.vessel_distance_km + " km"
                      : null],
                    ["AIS observation", investigation.vessel_timestamp],
                    ["AIS assessment", investigation.ais_status],
                    ["Responsible vessel", investigation.responsible_vessel]
                  ].map(([label,value]) => (
                    <div key={label} style={{
                      display:"flex",
                      justifyContent:"space-between",
                      gap:12,
                      padding:"12px 0",
                      borderBottom:"1px solid #26394c"
                    }}>
                      <span style={{color:"#94a3b8"}}>{label}</span>
                      <strong style={{textAlign:"right"}}>
                        {value ?? "Unavailable"}
                      </strong>
                    </div>
                  ))}
                </>
              )}

              <h3 style={{marginTop:24}}>
                AI Detection Intelligence
              </h3>

              {[
                ["Model score",
                  number(selected.mean_model_score * 100, 1) + "%"],
                ["Estimated area",
                  number(selected.estimated_area_km2, 4) + " km²"],
                ["Length",
                  number(selected.length_m) + " m"],
                ["Width",
                  number(selected.width_m) + " m"],
                ["Elongation",
                  number(selected.elongation_ratio)],
                ["Orientation",
                  number(selected.orientation_deg) + "°"],
                ["Compactness",
                  number(selected.compactness)],
                ["Wind speed",
                  number(selected.wind_speed_ms) + " m/s"],
                ["Wind assessment",
                  selected.wind_assessment || "Unavailable"],
                ["Verification", "Unverified candidate"]
              ].map(([label, value]) => (
                <div key={label} style={{
                  display: "flex",
                  justifyContent: "space-between",
                  gap: 12,
                  padding: "12px 0",
                  borderBottom: "1px solid #26394c"
                }}>
                  <span style={{ color: "#94a3b8" }}>
                    {label}
                  </span>

                  <strong style={{ textAlign: "right" }}>
                    {value}
                  </strong>
                </div>
              ))}
            </>
          )}
        </div>
      </div>

      <div style={{
        display: "flex",
        flexWrap: "wrap",
        gap: 18,
        marginTop: 16
      }}>
        {Object.entries(COLORS).map(([name, color]) => (
          <span key={name} style={{
            color,
            textTransform: "capitalize"
          }}>
            ● {name}
          </span>
        ))}
      </div>

      <div style={{
        display: "flex",
        alignItems: "center",
        gap: 12,
        marginTop: 16
      }}>
        <button
          style={control}
          disabled={offset === 0 || loading}
          onClick={() => setOffset(v => Math.max(0, v-limit))}
        >
          Previous
        </button>

        <span>
          {data?.total
            ? `${offset+1}-${offset+data.features.length} of ${data.total}`
            : "0 candidates"}
        </span>

        <button
          style={control}
          disabled={
            loading ||
            !data ||
            offset + limit >= data.total
          }
          onClick={() => setOffset(v => v+limit)}
        >
          Next
        </button>
      </div>

      

    </section>
  );
}

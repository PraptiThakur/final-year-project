import * as L from "leaflet";
import { useEffect, useMemo, useState } from "react";
import {
  MapContainer,
  TileLayer,
  GeoJSON,
  useMap,
} from "react-leaflet";
import "leaflet/dist/leaflet.css";
import "./GlobalMonitoring.css";

const API = "/api/marineguard";

const DEMO_SCENE =
  "S1D_IW_GRDH_1SDV_20261125T013354_" +
  "20261125T013417_005617_00AC59_01BF_COG";

const INITIAL_CENTER = [24.498244, 65.376555];

function FitDetections({ geojson }) {
  const map = useMap();

  useEffect(() => {
    if (!geojson?.features?.length) return;

    const layer = new L.GeoJSON(geojson);
    const bounds = layer.getBounds();

    if (bounds.isValid()) {
      map.fitBounds(bounds.pad(0.35), { maxZoom: 13 });
    }
  }, [geojson, map]);

  return null;
}

async function request(path, signal) {
  const response = await fetch(`${API}${path}`, { signal });

  if (!response.ok) {
    throw new Error(
      `API error ${response.status}: ${path}`
    );
  }

  return response.json();
}

function Stat({ label, value, suffix = "" }) {
  return (
    <div className="mg-stat">
      <span>{label}</span>
      <strong>
        {value ?? "—"}
        {suffix}
      </strong>
    </div>
  );
}

export default function GlobalMonitoring() {
  const [summary, setSummary] = useState(null);
  const [scenes, setScenes] = useState([]);
  const [selectedScene, setSelectedScene] = useState(DEMO_SCENE);
  const [detection, setDetection] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();

    async function refresh() {
      try {
        const [stats, sceneData] = await Promise.all([
          request("/summary", controller.signal),
          request("/scenes?limit=50", controller.signal),
        ]);

        setSummary(stats);
        setScenes(sceneData.scenes || []);
        setError("");
      } catch (err) {
        if (err.name !== "AbortError") {
          setError(err.message);
        }
      } finally {
        setLoading(false);
      }
    }

    refresh();
    const timer = setInterval(refresh, 30000);

    return () => {
      clearInterval(timer);
      controller.abort();
    };
  }, []);

  useEffect(() => {
    const controller = new AbortController();

    setDetection(null);

    async function loadDetection() {
      try {
        const data = await request(
          `/scenes/${encodeURIComponent(selectedScene)}/candidates`,
          controller.signal
        );

        setDetection(data);
      } catch (err) {
        if (
          err.name !== "AbortError" &&
          !err.message.includes("404")
        ) {
          setError(err.message);
        }
      }
    }

    loadDetection();

    return () => controller.abort();
  }, [selectedScene]);

  const geojson = detection?.geojson;

  const queue = summary?.processing_states || {};

  const displayed = useMemo(
    () => geojson?.features?.length || 0,
    [geojson]
  );

  function styleFeature(feature) {
    const nearEdge =
      feature.properties?.near_invalid_boundary;

    return {
      color: nearEdge ? "#f97316" : "#facc15",
      weight: 2,
      opacity: 1,
      fillColor: nearEdge ? "#f97316" : "#eab308",
      fillOpacity: 0.55,
    };
  }

  function describeFeature(feature, layer) {
    const p = feature.properties || {};

    const details = document.createElement("div");
    const heading = document.createElement("strong");
    const body = document.createElement("div");

    heading.textContent = `Candidate region ${p.region_id ?? "?"}`;

    body.textContent =
      `Pixels: ${p.pixel_count ?? "?"} | ` +
      `Estimated area: ${p.estimated_area_km2 ?? "?"} km² | ` +
      `Max model score: ${Number(
        p.max_probability || 0
      ).toFixed(3)} | ` +
      `Near invalid boundary: ${
        p.near_invalid_boundary ? "Yes" : "No"
      }`;

    details.append(heading, body);
    layer.bindPopup(details);
  }

  return (
    <div className="mg-global">
      <header className="mg-global-header">
        <div>
          <span className="mg-eyebrow">
            MARINEGUARD / GLOBAL INTELLIGENCE
          </span>
          <h1>Ocean Monitoring Command Center</h1>
          <p>
            Sentinel-1 satellite discovery and experimental
            AI oil-spill candidate analysis
          </p>
        </div>

        <span className="mg-monitor-status">
          {loading ? "Connecting..." : "Catalog monitoring"}
        </span>
      </header>

      {error && (
        <div className="mg-alert">
          API connection issue: {error}
        </div>
      )}

      <section className="mg-stats">
        <Stat
          label="Satellite scenes"
          value={summary?.satellite_scenes}
        />
        <Stat
          label="Queued scenes"
          value={queue.queued || 0}
        />
        <Stat
          label="Metadata ready"
          value={queue.sar_metadata_ready || 0}
        />
        <Stat
          label="Displayed candidates"
          value={displayed}
        />
      </section>

      <section className="mg-monitor-layout">
        <div className="mg-map-panel">
          <div className="mg-panel-heading">
            <div>
              <h2>Geospatial Detection Map</h2>
              <p>
                Yellow: AI candidates · Orange: near invalid
                image boundary
              </p>
            </div>
          </div>

          <div className="mg-map-wrapper">
            <MapContainer preferCanvas={true}
              center={INITIAL_CENTER}
              zoom={8}
              className="mg-leaflet"
              scrollWheelZoom
            >
              <TileLayer
                attribution="&copy; OpenStreetMap contributors"
                url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
              />

              {geojson?.features?.length > 0 && (
                <>
                  <GeoJSON
                    key={selectedScene}
                    data={geojson}
                    style={styleFeature}
                    onEachFeature={describeFeature}
                  />
                  <FitDetections geojson={geojson} />
                </>
              )}
            </MapContainer>
          </div>

          <div className="mg-disclaimer">
            Experimental predictions only. Geographic areas
            are provisional. No oil spills have been
            independently confirmed.
          </div>
        </div>

        <aside className="mg-side-panel">
          <h2>Satellite Acquisition</h2>

          <label htmlFor="mg-scene">Selected scene</label>

          <select
            id="mg-scene"
            value={selectedScene}
            onChange={(event) =>
              setSelectedScene(event.target.value)
            }
          >
            <option value={DEMO_SCENE}>
              Processed Arabian Sea scene
            </option>

            {scenes
              .filter((scene) => scene.scene_id !== DEMO_SCENE)
              .map((scene) => (
                <option
                  key={scene.scene_id}
                  value={scene.scene_id}
                >
                  {scene.region} ·{" "}
                  {scene.acquisition_time?.slice(0, 16)}
                </option>
              ))}
          </select>

          <div className="mg-scene-details">
            <Stat
              label="Candidate pixels"
              value={detection?.summary?.candidate_pixels}
            />
            <Stat
              label="Connected regions"
              value={detection?.summary?.connected_regions}
            />
            <Stat
              label="Displayed polygons"
              value={detection?.summary?.displayed_regions}
            />
            <Stat
              label="Near-boundary regions"
              value={detection?.summary?.near_boundary_regions}
            />
          </div>

          {!detection && (
            <p className="mg-muted">
              No candidate-analysis output available for this
              scene. Most discovered scenes have not been
              processed by the AI worker.
            </p>
          )}

          <div className="mg-review">
            <strong>Verification status</strong>
            <span>Unverified AI candidates</span>
            <p>
              Model scores are not calibrated incident
              probabilities. Validate detections using SAR
              preprocessing, external evidence and human
              review before issuing alerts.
            </p>
          </div>
        </aside>
      </section>
    </div>
  );
}


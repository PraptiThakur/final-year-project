import { useState, useEffect, useRef } from "react";
import {
  BrainCircuit,
  UploadCloud,
  Download,
  Satellite,
  RefreshCw
} from "lucide-react";

import "./AIDetection.css";

const API = "/api/marineguard/segformer";

export default function AIDetection() {

  const [health, setHealth] = useState(null);
  const [file, setFile] = useState(null);
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const [catalog, setCatalog] = useState([]);
  const [scene, setScene] = useState("");
  const [tile, setTile] = useState("");
  const [catalogError, setCatalogError] = useState("");
  const [revision, setRevision] = useState(0);
  const chosen = catalog.find(s => s.scene_id === scene);
  const input = useRef(null);
  const activeRequest = useRef(null);

  useEffect(() => {

    const controller = new AbortController();

    fetch(`${API}/health`, {
      credentials: "same-origin",
      signal: controller.signal
    })
      .then(async response => {
        if (!response.ok) {
          throw new Error(`HTTP ${response.status}`);
        }
        return response.json();
      })
      .then(setHealth)
      .catch(e => {
        if (e.name !== "AbortError") {
          setError(`Engine connection: ${e.message}`);
        }
      });

    return () => {
      controller.abort();
      activeRequest.current?.abort();
    };

  }, []);

  useEffect(() => {
    const controller = new AbortController();
    fetch(`${API}/satellite-scenes`, {credentials:"same-origin", signal:controller.signal})
      .then(async r => {if (!r.ok) throw new Error(`Catalog HTTP ${r.status}`); return r.json();})
      .then(d => {
        setCatalog(d.scenes || []);
        setCatalogError("");
        setScene(old => d.scenes.some(s => s.scene_id === old) ? old : d.scenes[0]?.scene_id || "");
      })
      .catch(e => {if(e.name !== "AbortError") setCatalogError(e.message);});
    return () => controller.abort();
  }, [revision]);

  useEffect(() => {
    setTile(old => chosen?.tiles.some(t => t.tile_id === old) ? old : chosen?.tiles[0]?.tile_id || "");
  }, [chosen]);

  useEffect(() => {
    const handler = e => {
      if (catalog.some(s => s.scene_id === e.detail)) {
        setScene(e.detail); setResult(null);
      }
    };
    window.addEventListener("mg-pattern-scene", handler);
    return () => window.removeEventListener("mg-pattern-scene", handler);
  }, [catalog]);

  async function run(sample = false) {

    if (loading || (sample ? !scene || !tile : !file)) return;

    const controller = new AbortController();
    activeRequest.current = controller;

    setLoading(true);
    setResult(null);
    setError("");

    try {

      const form = new FormData();

      if (!sample) {
        form.append("file", file);
      }

      const response = await fetch(
        sample ? `${API}/satellite-scenes/${encodeURIComponent(scene)}/${encodeURIComponent(tile)}` : `${API}/predict`,
        {
          method: sample ? "GET" : "POST",
          credentials: "same-origin",
          signal: controller.signal,
          ...(sample ? {} : { body: form })
        }
      );

      const data = await response.json();

      if (!response.ok) {
        throw new Error(
          data.detail || "Inference failed"
        );
      }

      setResult(data);

    } catch (e) {

      if (e.name !== "AbortError") {
        setError(e.message);
      }

    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="ai-workspace">

      <div className="ai-workspace-header">

        <div>

          <div className="ai-eyebrow">
            <BrainCircuit size={18} />
            MARINEGUARD INTELLIGENCE ENGINE
          </div>

          <h2>AI Oil Spill Detection</h2>

          <p>
            Transformer-based semantic segmentation
            of Sentinel-1 SAR imagery.
          </p>

        </div>

        <div className={
          `ai-api-status ${health?.ready ? "online" : "offline"}`
        }>
          <span className="ai-status-dot" />

          {loading
            ? "Processing SAR imagery"
            : health?.ready
              ? "AI Engine Ready"
              : "AI Engine Unavailable"}

        </div>

      </div>

      <div className="ai-info-strip">
        <span>MODEL: SegFormer-B0</span>
        <span>CHECKPOINT: Epoch 14</span>
        <span>TEST IoU: 74.43%</span>
        <span>TEST DICE: 85.34%</span>
        <span>RECALL: 88.59%</span>
      </div>

      <div className="ai-upload-panel">

        <div className="ai-dropzone">

          <UploadCloud size={36} />

          <h3>Upload Satellite Imagery</h3>

          <p>
            Calibrated single-band sigma0 SAR GeoTIFF
            in decibels, up to 2048 x 2048 pixels.
          </p>

          <input
            ref={input}
            type="file"
            accept=".tif,.tiff"
            hidden
            onChange={e => {
              setFile(e.target.files[0]);
              setResult(null);
            }}
          />

          <button
            className="ai-secondary-button"
            disabled={loading}
            onClick={() => input.current.click()}
          >
            Browse SAR Image
          </button>

          {file && <p>{file.name}</p>}

          <button
            className="ai-primary-button"
            disabled={!file || loading || !health?.ready}
            onClick={() => run(false)}
          >
            Run AI Detection
          </button>

        </div>

        <div className="ai-action-area">

          <Satellite size={36} />

          <h3>Sentinel-1 Satellite Analysis</h3>

          <p>
            View stored SegFormer results for a selected ocean satellite tile.
          </p>

          <div style={{display:"grid",gap:10,width:"100%",textAlign:"left"}}>
            <label>Ocean monitoring region / acquisition</label>
            <select style={{background:"#142437",color:"#e2e8f0",padding:12,borderRadius:8,width:"100%"}} value={scene} disabled={loading} onChange={e=>{setScene(e.target.value);setResult(null);window.dispatchEvent(new CustomEvent("mg-ai-scene",{detail:e.target.value}));}}>
              <option value="">Select satellite acquisition</option>
              {catalog.map(s=><option key={s.scene_id} value={s.scene_id}>{s.region} | {s.acquisition_time?.slice(0,16).replace("T"," ")} UTC</option>)}
            </select>
            <label>Satellite tile</label>
            <select style={{background:"#142437",color:"#e2e8f0",padding:12,borderRadius:8,width:"100%"}} value={tile} disabled={loading} onChange={e=>{setTile(e.target.value);setResult(null);}}>
              <option value="">Select tile</option>
              {chosen?.tiles.map(t=><option key={t.tile_id} value={t.tile_id}>{t.tile_id} | {t.latitude}, {t.longitude} | {t.candidate_pixels} candidate pixels</option>)}
            </select>
            <button className="ai-secondary-button" disabled={loading} onClick={()=>setRevision(v=>v+1)}>Refresh satellite inventory</button>
            {catalogError && <p role="alert">{catalogError}</p>}
            {chosen && <p>{chosen.region} | {chosen.tiles.length} eligible tiles</p>}
          </div>
          <button
            className="ai-primary-button"
            disabled={loading || !scene || !tile || !chosen?.tiles.some(t=>t.tile_id===tile)}
            onClick={() => run(true)}
          >
            {loading
              ? <RefreshCw size={18} className="ai-spin" />
              : <BrainCircuit size={18} />}

            {loading
              ? "Analyzing satellite imagery..."
              : "View Selected Satellite Analysis"}

          </button>

        </div>

      </div>

      {loading && (
        <p>
          Loading satellite results or running uploaded image inference...
        </p>
      )}

      {error && (
        <div className="ai-error" role="alert">
          {error}
        </div>
      )}

      {result && (!result.scene_id || (result.scene_id === scene && result.tile_id === tile)) && (

        <div className="ai-results">

          <h3>SegFormer Detection Results</h3>
          <small>Verification: unverified candidate</small>
          {result.scene_id && <div className="ai-info-strip">
            <span>Monitoring region: {result.region}</span>
            <span>Nearest mapped country: {result.nearest_country ?? "Unavailable"}</span>
            <span>Coordinates: {result.latitude}, {result.longitude}</span>
            <span>Acquired: {result.acquisition_time}</span>
            <span>Tile: {result.tile_id}</span>
            <span>Stored inference / ocean-screened</span>
          </div>}

          <div className="ai-info-strip">

            <span>
              {result.result_mode ? "Cached result" : `Processing: ${result.processing_seconds}s`}
            </span>

            <span>
              Candidate pixels: {result.candidate_pixels}
            </span>

            <span>
              Candidate coverage: {result.candidate_percentage}%
            </span>

          </div>

          <p>
            {result.candidate_pixels > 0
              ? "Potential oil-spill regions identified"
              : "No candidate pixels above the prediction threshold"}
          </p>

          <div className="ai-image-grid">

            {[
              ["Original SAR Image", result.original],
              ["Segmentation Mask", result.mask],
              ["Detection Overlay", result.overlay]
            ].map(([label, image]) => (

              <div className="ai-image-card" key={label}>

                <div className="ai-image-label">
                  {label}
                </div>

                <div className="ai-image-frame">
                  <img src={image} alt={label} />
                </div>

              </div>

            ))}

          </div>

          <a
            className="ai-secondary-button"
            href={result.mask}
            download="marineguard_segformer_mask.png"
          >
            <Download size={17} />
            Download Segmentation Mask
          </a>

        </div>

      )}

      

    </section>
  );
}

import { useEffect, useState } from 'react'
import { MapContainer, TileLayer, Rectangle, Popup, GeoJSON, useMap } from 'react-leaflet'
import { geoJSON as leafletGeoJSON } from 'leaflet'
import {
  Satellite, RefreshCw, Radio, Clock3,
  MapPinned, Layers3, Activity, CheckCircle2,
  AlertCircle, ArrowUpRight
} from 'lucide-react'
import 'leaflet/dist/leaflet.css'
import './LiveSatelliteMonitoring.css'

// Same-origin requests go through the existing Vite /api proxy.
// The browser sends the existing HTTP-only officer session cookie.
const API = '/api/marineguard'
const PROCESSED_SCENE = 'S1D_IW_GRDH_1SDV_20261125T013354_20261125T013417_005617_00AC59_01BF_COG'

function formatDate(value) {
  if (!value) return 'Unavailable'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? 'Unavailable' : date.toLocaleString('en-IN', {
    dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Kolkata'
  })
}

function boundsFromBbox(bbox) {
  if (!Array.isArray(bbox) || bbox.length !== 4) return null
  const values = bbox.map(Number)
  if (!values.every(Number.isFinite)) return null
  const [west, south, east, north] = values
  if (west >= east || south >= north) return null
  return [[south, west], [north, east]]
}

function FitSelection({ bbox, geojson }) {
  const map = useMap()
  useEffect(() => {
    if (geojson?.features?.length) {
      const bounds = leafletGeoJSON(geojson).getBounds()
      if (bounds.isValid()) { map.fitBounds(bounds.pad(0.6), { maxZoom: 12 }); return }
    }
    const bounds = boundsFromBbox(bbox)
    if (bounds) map.fitBounds(bounds, { padding: [30, 30] })
  }, [bbox, geojson, map])
  return null
}

async function getJson(path, signal) {
  const response = await fetch(`${API}${path}`, {
    signal,
    credentials: 'same-origin'
  })
  if (response.status === 401 || response.status === 403) {
    throw new Error('Officer session expired or access denied. Log in again.')
  }
  if (!response.ok) throw new Error(`Monitoring API returned HTTP ${response.status}`)
  return response.json()
}

export default function LiveSatelliteMonitoring() {
  const [summary, setSummary] = useState(null)
  const [acquisitions, setAcquisitions] = useState([])
  const [selectedId, setSelectedId] = useState(PROCESSED_SCENE)
  const [detection, setDetection] = useState(null)
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    let alive = true
    async function load(signal) {
      try {
        const [stats, catalogue] = await Promise.all([
          getJson('/summary', signal), getJson('/scenes?limit=100', signal)
        ])
        if (!alive) return
        setSummary(stats)
        setAcquisitions(catalogue.scenes || [])
        setError('')
      } catch (err) {
        if (alive && err.name !== 'AbortError') setError(err.message)
      } finally {
        if (alive) { setLoading(false); setRefreshing(false) }
      }
    }
    const controller = new AbortController()
    load(controller.signal)
    const timer = setInterval(() => load(controller.signal), 60000)
    return () => { alive = false; controller.abort(); clearInterval(timer) }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    setDetection(null)
    getJson(`/scenes/${encodeURIComponent(selectedId)}/candidates`, controller.signal)
      .then(setDetection)
      .catch(err => {
        // 404 means this satellite scene has not been processed yet.
        if (err.name !== 'AbortError' && !err.message.includes('404')) setError(err.message)
      })
    return () => controller.abort()
  }, [selectedId])

  // Refresh reads the local database; it does not trigger new satellite downloads.
  async function refreshCatalogue() {
    setRefreshing(true)
    try {
      const [stats, catalogue] = await Promise.all([
        getJson('/summary'), getJson('/scenes?limit=100')
      ])
      setSummary(stats)
      setAcquisitions(catalogue.scenes || [])
      if (selectedId === PROCESSED_SCENE) {
        setDetection(await getJson(`/scenes/${PROCESSED_SCENE}/candidates`))
      }
      setError('')
    } catch (err) {
      setError(err.message)
    } finally {
      setRefreshing(false)
    }
  }

  const selected = acquisitions.find(item => item.scene_id === selectedId) ||
    (selectedId === PROCESSED_SCENE ? {
      scene_id: PROCESSED_SCENE,
      region: 'Arabian Sea',
      acquisition_time: '2026-11-25T01:33:54Z',
      state: 'sar_metadata_ready'
    } : null)
  const latestDate = acquisitions[0]?.acquisition_time
  const geojson = detection?.geojson
  const queue = summary?.processing_states || {}
  const dataStatus = error ? 'Connection issue' : loading ? 'Loading' : 'Connected'

  return (
    <section className="live-sat-workspace">
      <div className="live-sat-header">
        <div>
          <div className="live-sat-eyebrow"><Radio size={15} /> SENTINEL-1 ACQUISITION MONITORING</div>
          <h2>Live Coastal Monitoring</h2>
          <p>Global Sentinel-1 catalogue monitoring and prototype oil-spill candidate mapping.</p>
        </div>
        <button className="live-sat-refresh" onClick={refreshCatalogue} disabled={refreshing}>
          <RefreshCw size={16} className={refreshing ? 'live-sat-spin' : ''} />
          {refreshing ? 'Refreshing...' : 'Refresh Database'}
        </button>
      </div>

      <div className="live-sat-stats">
        <div className="live-sat-stat"><Radio size={20} /><span>Catalogue Status</span><strong>{dataStatus}</strong></div>
        <div className="live-sat-stat"><Layers3 size={20} /><span>Discovered Scenes</span><strong>{summary?.satellite_scenes ?? '—'}</strong></div>
        <div className="live-sat-stat"><Clock3 size={20} /><span>Latest Acquisition</span><strong>{formatDate(latestDate)}</strong></div>
        <div className="live-sat-stat"><MapPinned size={20} /><span>Monitoring Regions</span><strong>{Object.keys(summary?.regions || {}).length || '—'}</strong></div>
      </div>

      {error && <div className="live-sat-error"><AlertCircle size={18} />{error}</div>}

      <div className="live-sat-grid">
        <div className="live-sat-map-card">
          <div className="live-sat-card-header">
            <div><h3>Satellite Coverage Map</h3><p>Acquisition footprints and unverified candidate polygons (where available)</p></div>
            <span className="live-sat-map-tag">Sentinel-1 GRD</span>
          </div>
          <div className="live-sat-map">
            <MapContainer preferCanvas={true} center={[24.498244, 65.376555]} zoom={6} scrollWheelZoom style={{ height: '100%', width: '100%' }}>
              <TileLayer attribution="&copy; OpenStreetMap contributors" url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
              {acquisitions.map(item => {
                const bounds = boundsFromBbox(item.bbox)
                if (!bounds) return null
                return (
                  <Rectangle key={item.scene_id} bounds={bounds}
                    pathOptions={{ color: item.scene_id === selectedId ? '#00e3d5' : '#4c8fff', weight: 2, fillOpacity: 0.03 }}
                    eventHandlers={{ click: () => setSelectedId(item.scene_id) }}>
                    <Popup><strong>{item.region || 'Sentinel-1'}</strong><div>{formatDate(item.acquisition_time)}</div><div>{item.state}</div></Popup>
                  </Rectangle>
                )
              })}
              {geojson?.features?.length > 0 && (
                <GeoJSON key={selectedId} data={geojson}
                  style={feature => ({
                    color: feature?.properties?.near_invalid_boundary ? '#ff9f43' : '#facc15',
                    weight: 2, fillColor: '#eab308', fillOpacity: 0.55
                  })}
                  onEachFeature={(feature, layer) => {
                    const p = feature.properties || {}
                    const popup = document.createElement('div')
                    const head = document.createElement('strong')
                    head.textContent = `Candidate ${p.region_id ?? ''} — unverified`
                    const detail = document.createElement('div')
                    detail.textContent = `${p.pixel_count ?? '?'} pixels · provisional ${p.estimated_area_km2 ?? '?'} km² · model score ${Number(p.max_probability || 0).toFixed(3)}`
                    popup.append(head, detail)
                    layer.bindPopup(popup)
                  }}
                />
              )}
              <FitSelection bbox={selected?.bbox} geojson={geojson} />
            </MapContainer>
          </div>
          <div className="live-sat-map-footer">
            <span><i className="live-sat-dot cyan" /> Selected scene</span>
            <span><i className="live-sat-dot blue" /> Acquisition footprint</span>
            <span>Yellow polygons: unverified AI candidates · prototype geocoding</span>
          </div>
        </div>

        <div className="live-sat-side">
          <div className="live-sat-list-card">
            <div className="live-sat-card-header">
              <div><h3>Recent Satellite Activity</h3><p>{summary?.satellite_scenes ?? acquisitions.length} registered scenes · showing latest {acquisitions.length}</p></div>
              <Activity size={20} />
            </div>
            <div className="live-sat-list">
              <button className={`live-sat-scene ${selectedId === PROCESSED_SCENE ? 'selected' : ''}`} onClick={() => setSelectedId(PROCESSED_SCENE)}>
                <div><strong>PROCESSED ARABIAN SEA SCENE</strong><span>25 Nov 2026 · SegFormer-B0</span><small>Candidate polygons available</small></div>
                <div className="live-sat-scene-right"><span>AI demo</span><ArrowUpRight size={16} /></div>
              </button>
              {loading && <p>Loading satellite acquisitions...</p>}
              {!loading && acquisitions.length === 0 && <p>No satellite records currently available.</p>}
              {acquisitions.filter(item => item.scene_id !== PROCESSED_SCENE).map(item => (
                <button key={item.scene_id} className={`live-sat-scene ${selectedId === item.scene_id ? 'selected' : ''}`} onClick={() => setSelectedId(item.scene_id)}>
                  <div><strong>{item.region || 'Sentinel-1'}</strong><span>{formatDate(item.acquisition_time)}</span><small>{item.state || 'queued'}</small></div>
                  <div className="live-sat-scene-right"><span>{item.scene_id.slice(0, 3)}</span><ArrowUpRight size={16} /></div>
                </button>
              ))}
            </div>
          </div>

          <div className="live-sat-ai-card">
            <div className="live-sat-card-header"><div><h3>AI Detection Pipeline</h3><p>SegFormer-B0 · experimental SAR segmentation</p></div><Satellite size={20} /></div>
            <div className="live-sat-ai-status">
              {detection ? <CheckCircle2 size={22} /> : <AlertCircle size={22} />}
              <div>
                <strong>{detection ? `${detection.summary?.displayed_regions ?? 0} candidate regions mapped` : 'No processed detections for selected scene'}</strong>
                <p>{detection
                  ? `${detection.summary?.candidate_pixels ?? 0} candidate pixels; ${detection.summary?.near_boundary_regions ?? 0} regions near image boundaries. Results are not confirmed oil spills.`
                  : 'Discovered acquisitions do not automatically have AI inference results. Select the processed Arabian Sea scene for the verified pipeline demonstration.'}</p>
              </div>
            </div>
            <div className="live-sat-ai-footer"><CheckCircle2 size={15} /> Queue: {queue.queued ?? '—'} awaiting processing · {queue.sar_metadata_ready ?? '—'} metadata ready</div>
          </div>
        </div>
      </div>

      {selected && (
        <div className="live-sat-selected">
          <div><span>SELECTED ACQUISITION</span><h3>{selected.region || 'Sentinel-1'}</h3><p>{selected.scene_id}</p></div>
          <div className="live-sat-selected-info">
            <div><span>Captured</span><strong>{formatDate(selected.acquisition_time)}</strong></div>
            <div><span>Queue Status</span><strong>{selected.state || 'Unknown'}</strong></div>
            <div><span>AI Result</span><strong>{detection ? 'Prototype candidates' : 'Not processed'}</strong></div>
          </div>
        </div>
      )}
    </section>
  )
}

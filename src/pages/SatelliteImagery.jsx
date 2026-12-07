import { useEffect, useState } from 'react'
import { MapContainer, TileLayer, Rectangle, Popup, useMap } from 'react-leaflet'
import {
  Satellite, RefreshCw, Clock3, Radio,
  MapPinned, Layers3, AlertCircle
} from 'lucide-react'
import 'leaflet/dist/leaflet.css'
import './SatelliteImagery.css'

const API = import.meta.env.VITE_AI_API_URL || 'http://127.0.0.1:8001'

const MUMBAI = [18.95, 72.5]
const MONITORING_BOUNDS = [[18.0, 71.9], [19.5, 73.2]]

function formatDate(value) {
  if (!value) return 'Unavailable'
  return new Date(value).toLocaleString('en-IN', {
    dateStyle: 'medium',
    timeStyle: 'short',
    timeZone: 'Asia/Kolkata'
  })
}

function toBounds(bbox) {
  if (!Array.isArray(bbox) || bbox.length !== 4) return null
  const [west, south, east, north] = bbox
  if (![west, south, east, north].every(Number.isFinite)) return null
  return [[south, west], [north, east]]
}

function FitScene({ bbox }) {
  const map = useMap()

  useEffect(() => {
    const bounds = toBounds(bbox)
    if (bounds) map.fitBounds(bounds, { padding: [35, 35] })
  }, [bbox, map])

  return null
}

export default function SatelliteImagery() {
  const [data, setData] = useState(null)
  const [selected, setSelected] = useState(null)
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState('')

  async function loadData() {
    const response = await fetch(`${API}/api/satellite/latest`)
    if (!response.ok) throw new Error(`Satellite API returned ${response.status}`)
    const result = await response.json()
    setData(result)
    setSelected(previous => {
      const items = result.acquisitions || []
      return items.find(item => item.id === previous?.id) || items[0] || null
    })
    if (result.status === 'error') {
      setError(result.error || 'Catalogue refresh failed; showing cached results.')
    } else {
      setError('')
    }
  }

  useEffect(() => {
    let active = true

    async function initialLoad() {
      try {
        const response = await fetch(`${API}/api/satellite/latest`)
        if (!response.ok) throw new Error(`Satellite API returned ${response.status}`)
        const result = await response.json()
        if (!active) return
        setData(result)
        setSelected(result.acquisitions?.[0] || null)
        if (result.status === 'error') {
          setError(result.error || 'Catalogue refresh failed.')
        }
      } catch (err) {
        if (active) setError(err.message)
      } finally {
        if (active) setLoading(false)
      }
    }

    initialLoad()
    const interval = setInterval(initialLoad, 60000)

    return () => {
      active = false
      clearInterval(interval)
    }
  }, [])

  async function refresh() {
    setRefreshing(true)
    setError('')
    try {
      const response = await fetch(`${API}/api/satellite/refresh`, {
        method: 'POST'
      })
      if (!response.ok) {
        const result = await response.json().catch(() => ({}))
        throw new Error(result.detail || 'Satellite refresh failed')
      }
      await loadData()
    } catch (err) {
      setError(err.message)
    } finally {
      setRefreshing(false)
    }
  }

  const items = data?.acquisitions || []

  return (
    <section className="sat-workspace">
      <div className="sat-heading">
        <div>
          <div className="sat-eyebrow"><Satellite size={16} /> COPERNICUS SENTINEL-1</div>
          <h2>Live Satellite Imagery</h2>
          <p>Recent radar acquisitions covering the Mumbai coastal monitoring region.</p>
        </div>
        <button className="sat-refresh" onClick={refresh} disabled={refreshing}>
          <RefreshCw size={16} className={refreshing ? 'sat-spin' : ''} />
          {refreshing ? 'Refreshing...' : 'Refresh Catalogue'}
        </button>
      </div>

      <div className="sat-stats">
        <div><Radio size={18} /><span>Catalogue Status</span><strong>{data?.status || (loading ? 'Loading' : 'Unavailable')}</strong></div>
        <div><Layers3 size={18} /><span>Available Acquisitions</span><strong>{items.length}</strong></div>
        <div><Clock3 size={18} /><span>Last Successful Check</span><strong>{formatDate(data?.last_success)}</strong></div>
        <div><MapPinned size={18} /><span>Monitoring Region</span><strong>Mumbai Coast</strong></div>
      </div>

      {error && <div className="sat-error"><AlertCircle size={17} /> {error}</div>}

      <div className="sat-layout">
        <div className="sat-map-panel">
          <div className="sat-panel-title">
            <h3>Satellite Coverage Map</h3>
            <span>Footprints are approximate bounding boxes</span>
          </div>

          <div className="sat-map">
            <MapContainer preferCanvas={true} center={MUMBAI} zoom={8} scrollWheelZoom={true} style={{ height: '100%', width: '100%' }}>
              <TileLayer
                attribution='&copy; OpenStreetMap contributors'
                url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
              />

              <Rectangle bounds={MONITORING_BOUNDS} pathOptions={{ color: '#22c9c3', weight: 2, dashArray: '6 5', fillOpacity: 0.03 }}>
                <Popup>Mumbai coastal monitoring region</Popup>
              </Rectangle>

              {items.map(item => {
                const bounds = toBounds(item.bbox)
                if (!bounds) return null
                return (
                  <Rectangle
                    key={item.id}
                    bounds={bounds}
                    pathOptions={{
                      color: selected?.id === item.id ? '#ffb454' : '#3f86ff',
                      weight: selected?.id === item.id ? 3 : 1.5,
                      fillOpacity: selected?.id === item.id ? 0.18 : 0.05
                    }}
                    eventHandlers={{ click: () => setSelected(item) }}
                  >
                    <Popup>
                      <strong>{item.platform || 'Sentinel-1'}</strong>
                      <div>{formatDate(item.datetime)}</div>
                      <div>{item.instrument_mode || 'SAR'}</div>
                    </Popup>
                  </Rectangle>
                )
              })}

              <FitScene bbox={selected?.bbox} />
            </MapContainer>
          </div>
        </div>

        <div className="sat-scenes-panel">
          <div className="sat-panel-title">
            <h3>Recent Acquisitions</h3>
            <span>{items.length} catalogue records</span>
          </div>

          <div className="sat-scene-list">
            {loading && <p>Loading Copernicus acquisitions...</p>}
            {!loading && items.length === 0 && <p>No acquisitions returned for this region.</p>}

            {items.map(item => (
              <button
                key={item.id}
                className={`sat-scene ${selected?.id === item.id ? 'selected' : ''}`}
                onClick={() => setSelected(item)}
              >
                <span className="sat-scene-top">
                  <strong>{(item.platform || 'Sentinel-1').toUpperCase()}</strong>
                  <span>{item.instrument_mode || 'SAR'}</span>
                </span>
                <span>{formatDate(item.datetime)}</span>
                <small>{item.polarizations?.join(' / ') || 'Polarization unavailable'}</small>
              </button>
            ))}
          </div>
        </div>
      </div>

      {selected && (
        <div className="sat-details">
          <h3>Selected Satellite Acquisition</h3>
          <div className="sat-detail-grid">
            <div><span>Satellite</span><strong>{selected.platform || 'Unknown'}</strong></div>
            <div><span>Acquisition Time</span><strong>{formatDate(selected.datetime)}</strong></div>
            <div><span>Instrument Mode</span><strong>{selected.instrument_mode || 'Unknown'}</strong></div>
            <div><span>Polarizations</span><strong>{selected.polarizations?.join(', ') || 'Unknown'}</strong></div>
          </div>
          <p className="sat-product-id">Product ID: {selected.id}</p>
          <p className="sat-note">Catalogue metadata only. Satellite image download and AI inference will be integrated next.</p>
        </div>
      )}
    </section>
  )
}

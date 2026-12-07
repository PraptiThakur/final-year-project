import { useState } from "react";
import {
  MapContainer,
  TileLayer,
  CircleMarker,
  Popup,
} from "react-leaflet";
import "leaflet/dist/leaflet.css";

import { demoIncidents } from "../data/demoIncidents";
import "./SpillMonitoringMap.css";

const colors = {
  High: "#ef4444",
  Medium: "#f59e0b",
  Low: "#22c55e",
};

export default function SpillMonitoringMap() {
  const [selected, setSelected] = useState(demoIncidents[0]);

  return (
    <section className="spill-monitoring">
      <div className="spill-monitoring-header">
        <h2>Oil Spill Monitoring</h2>
        <span>DEMO MODE - NOT LIVE DATA</span>
      </div>

      <div className="spill-monitoring-map">
        <MapContainer preferCanvas={true}
          center={[18.7, 72.5]}
          zoom={7}
          scrollWheelZoom={true}
          style={{ height: "100%", width: "100%" }}
        >
          <TileLayer
            attribution="&copy; OpenStreetMap contributors"
            url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          />

          {demoIncidents.map((incident) => (
            <CircleMarker
              key={incident.id}
              center={[incident.latitude, incident.longitude]}
              radius={11}
              pathOptions={{
                color: colors[incident.severity],
                fillOpacity: 0.65,
              }}
              eventHandlers={{
                click: () => setSelected(incident),
              }}
            >
              <Popup>
                <strong>{incident.name}</strong>
                <p>{incident.severity} severity (demo)</p>
              </Popup>
            </CircleMarker>
          ))}
        </MapContainer>
      </div>

      <div className="spill-incident-details">
        <h3>{selected.name}</h3>
        <p>Incident ID: {selected.id}</p>
        <p>Severity: {selected.severity}</p>
        <p>Status: {selected.status}</p>
        <p>Source: {selected.source}</p>

        <div className="spill-incident-actions">
          {demoIncidents.map((incident) => (
            <button
              key={incident.id}
              onClick={() => setSelected(incident)}
              className={selected.id === incident.id ? "selected" : ""}
            >
              {incident.id}
            </button>
          ))}
        </div>
      </div>
    </section>
  );
}

import React, { useEffect, useState } from "react";

const API = "/api/marineguard/incidents";

const panel = {
  background: "#102c3c",
  color: "#e2e8f0",
  padding: 24,
  borderRadius: 16,
  margin: "20px 0",
  border: "1px solid #29495c"
};

const control = {
  background: "#19394b",
  color: "#e2e8f0",
  padding: "10px 14px",
  border: "1px solid #426477",
  borderRadius: 8
};

async function request(path, options = {}) {
  const response = await fetch(`${API}${path}`, {
    ...options,
    credentials: "same-origin"
  });

  if (response.status === 401) {
    throw new Error("Session expired. Log in again.");
  }

  if (!response.ok) {
    throw new Error(`API error: ${response.status}`);
  }

  return response.json();
}

export default function MarineGuardIncidentReview() {
  const [data, setData] = useState(null);
  const [selected, setSelected] = useState(null);
  const [status, setStatus] = useState("pending");
  const [notes, setNotes] = useState("");
  const [filter, setFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  async function load() {
    try {
      setData(await request("/"));
    } catch (error) {
      setMessage(error.message);
    }
  }

  useEffect(() => {
    load();
  }, []);

  function selectIncident(incident) {
    setSelected(incident);
    setStatus(incident.status || "pending");
    setNotes(incident.officer_notes || "");
    setMessage("");
  }

  async function saveReview() {
    if (!selected || busy) return;

    setBusy(true);
    setMessage("");

    try {
      await request(
        `/${encodeURIComponent(selected.detection_id)}`,
        {
          method: "PATCH",
          headers: {
            "Content-Type": "application/json"
          },
          body: JSON.stringify({ status, notes })
        }
      );

      setSelected({
        ...selected,
        status,
        officer_notes: notes
      });

      setMessage("Investigation saved successfully.");
      await load();

    } catch (error) {
      setMessage(error.message);
    } finally {
      setBusy(false);
    }
  }

  async function sync() {
    setBusy(true);
    setMessage("");

    try {
      const result = await request("/sync", {
        method: "POST"
      });

      setMessage(
        `Synchronized ${result.synced} candidate records.`
      );

      await load();

    } catch (error) {
      setMessage(error.message);
    } finally {
      setBusy(false);
    }
  }

  const counts = data?.counts || {};

  const incidents = (data?.incidents || []).filter(item =>
    (filter === "all" || item.status === filter) &&
    item.detection_id.toLowerCase().includes(
      search.toLowerCase()
    )
  );

  return (
    <section style={panel}>
      <h2 style={{ fontSize: 24, fontWeight: 700 }}>
        MarineGuard Investigation Centre
      </h2>

      <p style={{ color: "#94b6c8", marginBottom: 20 }}>
        Review and investigate unverified satellite detections.
      </p>

      <div style={{
        display: "grid",
        gridTemplateColumns: "repeat(auto-fit,minmax(160px,1fr))",
        gap: 12
      }}>
        {[
          ["Pending review", counts.pending],
          ["Under investigation", counts.under_investigation],
          ["Dismissed", counts.dismissed]
        ].map(([label, value]) => (
          <div key={label} style={{
            background: "#19394b",
            padding: 18,
            borderRadius: 12
          }}>
            <div>{label}</div>
            <div style={{ fontSize: 30, fontWeight: 700 }}>
              {data ? value ?? 0 : "--"}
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
        <input
          style={control}
          placeholder="Search candidate ID..."
          value={search}
          onChange={e => setSearch(e.target.value)}
        />

        <select
          style={control}
          value={filter}
          onChange={e => setFilter(e.target.value)}
        >
          <option value="all">All statuses</option>
          <option value="pending">Pending</option>
          <option value="under_investigation">
            Under investigation
          </option>
          <option value="dismissed">Dismissed</option>
        </select>

        <button
          style={control}
          onClick={sync}
          disabled={busy}
        >
          Sync detections
        </button>

        <button
          style={control}
          onClick={load}
          disabled={busy}
        >
          Refresh
        </button>
      </div>

      {message && <p role="status">{message}</p>}

      <div style={{
        display: "grid",
        gridTemplateColumns: "repeat(auto-fit,minmax(280px,1fr))",
        gap: 20
      }}>
        <div>
          <h3>Candidate review queue</h3>

          <p style={{ fontSize: 12, color: "#94b6c8" }}>
            Showing {incidents.length} matching records
            from the first 100 API results.
          </p>

          <div style={{
            maxHeight: 480,
            overflowY: "auto"
          }}>
            {incidents.map(item => (
              <button
                key={item.detection_id}
                disabled={busy}
                onClick={() => selectIncident(item)}
                style={{
                  ...control,
                  display: "block",
                  width: "100%",
                  textAlign: "left",
                  marginBottom: 8,
                  borderColor:
                    selected?.detection_id === item.detection_id
                      ? "#2dd4bf" : "#426477"
                }}
              >
                <strong>
                  Candidate {item.detection_id.split("_").slice(-3).join("_")}
                </strong>

                <div>
                  Model score: {
                    item.model_score == null
                      ? "Unavailable"
                      : (item.model_score * 100).toFixed(1) + "%"
                  }
                </div>

                <div>
                  Area: {
                    item.area_km2?.toFixed(4) ?? "Unavailable"
                  } km²
                </div>

                <small>
                  {item.status.replaceAll("_", " ")}
                </small>
              </button>
            ))}
          </div>
        </div>

        <div style={{
          background: "#19394b",
          padding: 20,
          borderRadius: 12,
          overflowWrap: "anywhere"
        }}>
          <h3>Investigation details</h3>

          {!selected ? (
            <p>Select a candidate to begin review.</p>
          ) : (
            <>
              <p><strong>Detection ID</strong></p>
              <p>{selected.detection_id}</p>

              <p><strong>Wind assessment</strong></p>
              <p>{selected.wind_assessment}</p>

              <p><strong>Estimated area</strong></p>
              <p>
                {selected.area_km2?.toFixed(4) ?? "Unavailable"} km²
              </p>

              <p style={{ color: "#fbbf24" }}>
                Unverified oil-spill candidate
              </p>

              <label>Investigation status</label>

              <select
                style={{ ...control, width: "100%" }}
                value={status}
                disabled={busy}
                onChange={e => setStatus(e.target.value)}
              >
                <option value="pending">Pending review</option>
                <option value="under_investigation">
                  Under investigation
                </option>
                <option value="dismissed">Dismissed</option>
              </select>

              <p>Officer investigation notes</p>

              <textarea
                style={{ ...control, width: "100%" }}
                rows={6}
                maxLength={5000}
                value={notes}
                disabled={busy}
                placeholder="Record observations and evidence..."
                onChange={e => setNotes(e.target.value)}
              />

              <button
                disabled={busy}
                onClick={saveReview}
                style={{
                  ...control,
                  marginTop: 12,
                  background: "#0f766e"
                }}
              >
                {busy ? "Processing..." : "Save investigation"}
              </button>
            </>
          )}
        </div>
      </div>
    </section>
  );
}

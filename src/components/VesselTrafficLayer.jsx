import globalTraffic from "./globalTraffic.json";
import { useEffect, useMemo } from "react";
import { useMap } from "react-leaflet";
import L from "leaflet";

const TYPES = [
  "Cargo",
  "Tanker",
  "Passenger",
  "Fishing",
  "Support Vessel"
];

const COLORS = {
  Cargo: "#22c55e",
  Tanker: "#ef4444",
  Passenger: "#2563eb",
  Fishing: "#f97316",
  "Support Vessel": "#06b6d4"
};

const NAMES = [
  "Ocean Voyager",
  "Pacific Horizon",
  "Atlantic Pioneer",
  "Blue Meridian",
  "Nordic Explorer",
  "Eastern Mariner",
  "Silver Neptune",
  "Global Navigator",
  "Coral Express",
  "Ocean Sapphire",
  "Southern Star",
  "Arctic Pearl",
  "Marine Phoenix",
  "Sea Guardian",
  "Indian Ocean Spirit",
  "Pacific Titan"
];

// Illustrative ocean corridors, not navigational routes.
const ROUTES = [
  ["Atlantic Ocean", [[40,-65],[43,-45],[47,-25],[48,-10]]],
  ["Atlantic Ocean", [[25,-65],[30,-45],[36,-25],[38,-12]]],
  ["Atlantic Ocean", [[-28,-42],[-15,-30],[5,-25],[30,-25]]],
  ["Gulf of Mexico", [[24,-88],[25,-91],[27,-94],[28,-95]]],
  ["Gulf of Mexico", [[23,-86],[25,-87],[28,-88]]],
  ["North Sea", [[53,2],[55,3],[57,3],[59,2]]],
  ["Mediterranean Sea", [[36,-3],[37,3],[38,9]]],
  ["Mediterranean Sea", [[34,18],[34,25],[33,30]]],
  ["Arabian Sea", [[12,72],[16,68],[20,64],[23,60]]],
  ["Arabian Sea", [[8,60],[12,65],[17,70]]],
  ["Persian Gulf", [[26,52],[27,51],[28,50]]],
  ["Indian Ocean", [[-34,35],[-25,50],[-12,65],[0,75]]],
  ["Indian Ocean", [[-15,65],[-10,80],[-6,92]]],
  ["South China Sea", [[5,110],[10,113],[15,115],[19,117]]],
  ["Strait of Malacca", [[5,97],[3.5,100],[2,102]]],
  ["Pacific Ocean", [[35,145],[39,165],[42,179]]],
  ["Pacific Ocean", [[42,-179],[43,-155],[40,-135],[36,-125]]],
  ["Pacific Ocean", [[-30,165],[-20,175],[-8,179]]],
  ["Pacific Ocean", [[-8,-179],[0,-155],[10,-135],[20,-115]]],
  ["Gulf of Guinea", [[2,-10],[3,-5],[3,0],[2,5]]],
  ["Southern Ocean", [[-50,-40],[-52,0],[-50,40]]],
  ["Southern Ocean", [[-50,80],[-50,110],[-48,140]]]
];

function random(seed) {
  const n = Math.sin(seed * 127.1 + 311.7) * 43758.5453;
  return n - Math.floor(n);
}

function createTraffic() {

  return Array.from({ length: 3000 }, (_, i) => {

    const [region, route] = ROUTES[i % ROUTES.length];

    const segment = Math.floor(
      random(i + 12) * (route.length - 1)
    );

    const a = route[segment];
    const b = route[segment + 1];

    const t = random(i + 27);
    const spread = (random(i + 51) - 0.5) * 0.08;

    const lat = a[0] + (b[0] - a[0]) * t + spread;
    const lon = a[1] + (b[1] - a[1]) * t + spread;

    const heading = (
      Math.atan2(
        (b[1] - a[1]) * Math.cos(lat * Math.PI / 180),
        b[0] - a[0]
      ) * 180 / Math.PI + 360
    ) % 360;

    const type = TYPES[
      Math.floor(random(i + 77) * TYPES.length)
    ];

    const id = String(i + 1).padStart(4, "0");

    return {
      type: "Feature",
      geometry: {
        type: "Point",
        coordinates: [lon, lat]
      },
      properties: {
        vessel_id: `MG-FLEET-${id}`,
        vessel_name: `${NAMES[i % NAMES.length]} ${id}`,
        vessel_type: type,
        region,
        speed_knots: Number(
          (8 + random(i + 80) * 17).toFixed(1)
        ),
        heading: Number(heading.toFixed(1)),
        source: "simulation"
      }
    };
  });
}

const TRAFFIC = globalTraffic;

function vesselColor(type) {
  const name = String(type || "").toLowerCase();

  if (name.includes("tanker")) return COLORS.Tanker;
  if (name.includes("cargo")) return COLORS.Cargo;
  if (name.includes("container")) return COLORS.Cargo;
  if (name.includes("passenger")) return COLORS.Passenger;
  if (name.includes("fishing")) return COLORS.Fishing;

  return COLORS["Support Vessel"];
}

export default function VesselTrafficLayer({
  vessels = [],
  spills = [],
  region = "All regions",
  detectMode = false
}) {

  const map = useMap();

  const fleet = useMemo(() => {

    return [...TRAFFIC, ...vessels].filter(f => {

      if (f.geometry?.type !== "Point") return false;

      const [lon, lat] = f.geometry.coordinates;

      return Number.isFinite(lat) &&
        Number.isFinite(lon) &&
        (region === "All regions" ||
          f.properties.region === region);
    });

  }, [vessels, region]);

  const matches = useMemo(() => {

    const selected = new Map();

    if (!detectMode) return selected;

    for (const spill of spills) {

      const p = spill.properties || {};

      if (
        region !== "All regions" &&
        p.region !== region
      ) continue;

      if (
        !Number.isFinite(p.latitude) ||
        !Number.isFinite(p.longitude)
      ) continue;

      let nearest = null;
      let minimum = Infinity;

      for (const vessel of fleet) {

        const [lon, lat] = vessel.geometry.coordinates;

        const distance = map.distance(
          [p.latitude, p.longitude],
          [lat, lon]
        ) / 1000;

        if (distance < minimum) {
          minimum = distance;
          nearest = vessel;
        }
      }

      if (nearest) {

        const id = nearest.properties.vessel_id;
        const previous = selected.get(id);

        if (!previous || minimum < previous.distance) {

          selected.set(id, {
            distance: minimum,
            spill: p.detection_id,
            nearby: minimum <= 25
          });
        }
      }
    }

    return selected;

  }, [fleet, spills, region, detectMode, map]);

  useEffect(() => {

    const canvas = L.DomUtil.create(
      "canvas",
      "marineguard-traffic-canvas",
      map.getPanes().overlayPane
    );

    canvas.style.position = "absolute";
    canvas.style.pointerEvents = "none";

    const ctx = canvas.getContext("2d");

    let visible = [];
    let frame = 0;

    function draw() {

      frame = 0;

      const size = map.getSize();
      const dpr = Math.min(window.devicePixelRatio || 1, 2);

      canvas.width = size.x * dpr;
      canvas.height = size.y * dpr;

      canvas.style.width = `${size.x}px`;
      canvas.style.height = `${size.y}px`;

      L.DomUtil.setPosition(
        canvas,
        map.containerPointToLayerPoint([0, 0])
      );

      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, size.x, size.y);

      visible = [];

      const zoom = map.getZoom();
      const markerSize = zoom <= 3 ? 2.5 : zoom <= 6 ? 4 : 7;
      const center = map.getCenter().lng;

      const ordered = [...fleet].sort((a, b) =>
        Number(matches.has(a.properties.vessel_id)) -
        Number(matches.has(b.properties.vessel_id))
      );

      for (const feature of ordered) {

        const p = feature.properties;
        const [lon, lat] = feature.geometry.coordinates;

        const wrappedLon =
          lon + 360 * Math.round((center - lon) / 360);

        const point = map.latLngToContainerPoint(
          [lat, wrappedLon]
        );

        if (
          point.x < -20 || point.y < -20 ||
          point.x > size.x + 20 ||
          point.y > size.y + 20
        ) continue;

        const match = matches.get(p.vessel_id);
        const highlighted = Boolean(match);

        ctx.save();
        ctx.translate(point.x, point.y);

        if (highlighted) {

          ctx.beginPath();
          ctx.arc(0, 0, 13, 0, Math.PI * 2);
          ctx.fillStyle = "rgba(250,204,21,0.35)";
          ctx.fill();
          ctx.strokeStyle = "#eab308";
          ctx.lineWidth = 2;
          ctx.stroke();
        }

        ctx.rotate(
          (Number(p.heading) || 0) * Math.PI / 180
        );

        ctx.globalAlpha =
          detectMode && !highlighted ? 0.2 : 1;

        const s = highlighted ? 9 : markerSize;

        ctx.beginPath();
        ctx.moveTo(0, -s);
        ctx.lineTo(s * 0.65, s);
        ctx.lineTo(0, s * 0.45);
        ctx.lineTo(-s * 0.65, s);
        ctx.closePath();

        ctx.fillStyle = highlighted
          ? "#facc15"
          : vesselColor(p.vessel_type);

        ctx.fill();

        ctx.strokeStyle = "#334155";
        ctx.lineWidth = 0.35;
        ctx.stroke();

        ctx.restore();

        visible.push({
          feature,
          point,
          match
        });
      }
    }

    function scheduleDraw() {
      if (!frame) frame = requestAnimationFrame(draw);
    }

    function onClick(event) {

      let nearest = null;
      let distance = 14;

      for (const item of visible) {

        const d = item.point.distanceTo(
          event.containerPoint
        );

        if (d < distance) {
          nearest = item;
          distance = d;
        }
      }

      if (!nearest) return;

      const p = nearest.feature.properties;
      const [lon, lat] = nearest.feature.geometry.coordinates;

      const popup = document.createElement("div");

      const title = document.createElement("strong");
      title.textContent = p.vessel_name || p.vessel_id;
      popup.appendChild(title);

      const rows = [
        ["Vessel ID", p.vessel_id],
        ["Type", p.vessel_type],
        ["Region", p.region],
        ["Speed", `${p.speed_knots} knots`],
        ["Heading", `${p.heading} degrees`],
        ["Position", `${lat.toFixed(5)}, ${lon.toFixed(5)}`],
        ["Source", "Simulation"]
      ];

      if (nearest.match) {

        rows.push([
          "Distance to scenario",
          `${nearest.match.distance.toFixed(2)} km`
        ]);

        rows.push([
          "Assessment",
          nearest.match.nearby
            ? "Within 25 km screening radius"
            : "Nearest vessel; outside screening radius"
        ]);

        rows.push([
          "Attribution",
          "Not established"
        ]);
      }

      for (const [label, value] of rows) {

        const line = document.createElement("p");
        line.textContent = `${label}: ${value}`;
        popup.appendChild(line);
      }

      L.popup()
        .setLatLng(event.latlng)
        .setContent(popup)
        .openOn(map);
    }

    map.on("move zoom resize viewreset", scheduleDraw);
    map.on("click", onClick);

    draw();

    return () => {

      map.off("move zoom resize viewreset", scheduleDraw);
      map.off("click", onClick);

      if (frame) cancelAnimationFrame(frame);

      canvas.remove();
    };

  }, [map, fleet, matches, detectMode]);

  return null;
}

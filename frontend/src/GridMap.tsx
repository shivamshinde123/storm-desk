import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { useEffect, useEffectEvent, useRef } from "react";
import type { MapPoint } from "./api";

const UNITED_STATES = L.latLngBounds([24, -125], [50, -66]);
const STEPS = [0.1, 0.25, 0.5, 1, 2, 5, 10, 20]; // degrees between grid lines

/** Draw latitude and longitude lines for the visible area, with labels at its edges. */
function drawGrid(map: L.Map, grid: L.LayerGroup) {
  const view = map.getBounds();
  const [west, east, south, north] = [
    view.getWest(), view.getEast(), view.getSouth(), view.getNorth(),
  ];
  const pixels = map.getSize().x / (east - west);
  const step = STEPS.find((degrees) => degrees * pixels >= 72) ?? 30;

  function line(from: L.LatLngTuple, to: L.LatLngTuple, degrees: number, ends: string) {
    const direction = degrees ? ` ${ends[+(degrees < 0)]}` : "";
    const text = `${+Math.abs(degrees).toFixed(2)}°${direction}`;
    const className = `grid-label ${ends === "NS" ? "left" : "bottom"}`;
    const icon = L.divIcon({ className, html: text, iconSize: [0, 0] });
    L.polyline([from, to], { pane: "grid", className: "grid-line", interactive: false })
      .addTo(grid);
    L.marker(from, { pane: "grid", icon, interactive: false, keyboard: false }).addTo(grid);
  }

  grid.clearLayers();
  for (let i = Math.ceil(south / step); i * step < north; i++) {
    line([i * step, west], [i * step, east], i * step, "NS");
  }
  for (let i = Math.ceil(west / step); i * step < east; i++) {
    line([south, i * step], [north, i * step], i * step, "EW");
  }
}

type Props = {
  points: MapPoint[];
  used: Set<string>;
  selected: string | undefined;
  describe: (id: string) => string;
  onOpen: (id: string) => void;
};

/** The supplied coordinates on a plain grid. Nothing is loaded from a map service. */
export default function GridMap({ points, used, selected, describe, onOpen }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const state = useRef<{ map: L.Map; pins: L.LayerGroup }>(null);
  const open = useEffectEvent(onOpen);
  const name = useEffectEvent(describe);

  useEffect(() => {
    const map = L.map(box.current!, {
      attributionControl: false,
      zoomControl: false,
      zoomSnap: 0.25,
      minZoom: 2,
      maxZoom: 12,
      maxBounds: [[-85, -180], [85, 180]],
    });
    map.createPane("grid").style.zIndex = "300"; // below the pins
    L.control.zoom({ position: "topright" }).addTo(map);
    const grid = L.layerGroup().addTo(map);
    map.on("moveend resize", () => drawGrid(map, grid));
    state.current = { map, pins: L.layerGroup().addTo(map) };
    const resized = new ResizeObserver(() => map.invalidateSize());
    resized.observe(box.current!);
    return () => {
      resized.disconnect();
      map.remove();
    };
  }, []);

  useEffect(() => {
    const bounds = points.length
      ? L.latLngBounds(points.map((point) => [point.lat, point.lon]))
      : UNITED_STATES;
    state.current!.map.fitBounds(bounds, { padding: [36, 36], maxZoom: 6, animate: false });
  }, [points]);

  useEffect(() => {
    const { pins } = state.current!;
    pins.clearLayers();
    // The pins that matter most are drawn last, so that they are on top.
    const rank = (id: string) => (id === selected ? 2 : +used.has(id));
    const order = points.toSorted((a, b) => rank(a.report_id) - rank(b.report_id));
    for (const { report_id: id, lat, lon } of order) {
      const look = ["pin other", "pin", "pin selected"][rank(id)];
      L.circleMarker([lat, lon], { radius: id === selected ? 9 : 6, className: look })
        .bindTooltip(() => {
          const text = document.createElement("span"); // a string would be read as HTML
          text.textContent = name(id);
          return text;
        })
        .on("click", () => open(id))
        .addTo(pins);
    }
  }, [points, used, selected]);

  return (
    <div
      ref={box}
      className="map"
      role="region"
      aria-label="Map of report positions. The table lists the same reports."
    />
  );
}

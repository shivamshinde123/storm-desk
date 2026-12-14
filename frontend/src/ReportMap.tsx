import type { Position } from "geojson";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { useEffect, useEffectEvent, useRef } from "react";
import { feature } from "topojson-client";
import type { GeometryCollection, Topology } from "topojson-specification";
import statesFile from "us-atlas/states-10m.json";
import countriesFile from "world-atlas/countries-50m.json";
import type { MapPoint } from "./api";

const UNITED_STATES = L.latLngBounds([24, -125], [50, -66]);
const USA = "United States of America";
const STATE_ZOOM = 3.5; // below it, the pins would cover the names of the states

type Shapes = Topology<{ [name: string]: GeometryCollection<{ name: string }> }>;
// `state` tells whether the name is shown with the names of the states or instead of them.
type Name = { text: string; at: L.LatLng; degrees: number; state?: boolean };

// Outlines from Natural Earth and the US Census Bureau, installed with the page. They are only
// drawn. The states stand in for the outline of the country, which is less exact.
const shapesOf = (file: unknown, object: string) =>
  feature(file as Shapes, (file as Shapes).objects[object]);
const countries = shapesOf(countriesFile, "countries");
countries.features = countries.features.filter((shape) => shape.properties.name !== USA);
const states = shapesOf(statesFile, "states");

/** Continue a ring beyond the date line, where its longitude jumps from 180 to -180. */
function join(ring: Position[]) {
  if (ring.some(([, lat]) => lat < -85)) return; // Antarctica goes all the way around
  for (let i = 1; i < ring.length; i++) {
    ring[i][0] -= 360 * Math.round((ring[i][0] - ring[i - 1][0]) / 360);
  }
}
/** Repeat a part that crosses the date line on the other edge of the map. */
function repeat(part: Position[][]) {
  const lons = part[0].map(([lon]) => lon);
  const shift = Math.max(...lons) > 180 ? -360 : Math.min(...lons) < -180 ? 360 : 0;
  return shift ? [part.map((ring) => ring.map(([lon, lat]) => [lon + shift, lat]))] : [];
}
for (const shape of [...countries.features, ...states.features]) {
  const { geometry } = shape;
  if (geometry.type !== "Polygon" && geometry.type !== "MultiPolygon") continue;
  const all = geometry.type === "Polygon" ? [geometry.coordinates] : geometry.coordinates;
  // The first ring of Antarctica is only a line along the pole.
  const parts = all.map((part) => part.filter((ring) => ring.some(([, lat]) => lat > -89)));
  parts.flat().forEach(join);
  shape.geometry = { type: "MultiPolygon", coordinates: [...parts, ...parts.flatMap(repeat)] };
}

/** The middle of the widest stretch inside a ring, halfway between its north and south. */
function inside(ring: L.LatLng[]) {
  const { lat } = L.latLngBounds(ring).getCenter();
  const edges = ring
    .flatMap((a, i) => {
      const b = ring.at(i - 1)!;
      if (a.lat > lat === b.lat > lat) return [];
      return [a.lng + ((b.lng - a.lng) * (lat - a.lat)) / (b.lat - a.lat)];
    })
    .sort((a, b) => a - b);
  let best = 0;
  for (let i = 2; i < edges.length; i += 2) {
    if (edges[i + 1] - edges[i] > edges[best + 1] - edges[best]) best = i;
  }
  return L.latLng(lat, (edges[best] + edges[best + 1]) / 2);
}

/** Where to write the name of each shape: in its largest part, with the width of that part. */
function namesOf(shapes: L.GeoJSON, state?: boolean): Name[] {
  return shapes.getLayers().map((layer) => {
    const shape = layer as L.Polygon & { feature: { properties: { name: string } } };
    const parts = (shape.getLatLngs() as L.LatLng[][][]).map((part) => part[0]);
    const sizes = parts.map((part) => {
      const box = L.latLngBounds(part);
      const degrees = box.getEast() - box.getWest();
      return { part, degrees, area: degrees * (box.getNorth() - box.getSouth()) };
    });
    const largest = sizes.reduce((a, b) => (b.area > a.area ? b : a));
    return {
      text: shape.feature.properties.name,
      at: inside(largest.part),
      degrees: largest.degrees,
      state,
    };
  });
}

/** Write the names that fit into their shape at this zoom. */
function writeNames(map: L.Map, names: Name[], layer: L.LayerGroup) {
  layer.clearLayers();
  const zoom = map.getZoom();
  const pixels = (256 * 2 ** zoom) / 360; // in one degree of longitude
  const view = map.getBounds();
  for (const { text, at, degrees, state } of names) {
    if (state !== undefined && state !== zoom >= STATE_ZOOM) continue;
    if (degrees * pixels < text.length * 7 || !view.contains(at)) continue;
    const label = document.createElement("span");
    label.textContent = text;
    const icon = L.divIcon({ className: "place", html: label, iconSize: [0, 0] });
    L.marker(at, { pane: "names", icon, interactive: false, keyboard: false }).addTo(layer);
  }
}

type Props = {
  points: MapPoint[];
  used: Set<string>;
  selected: string | undefined;
  beside: boolean; // next to the conversation, which changes the size of the map
  describe: (id: string) => string;
  onOpen: (id: string) => void;
};

/** The supplied coordinates on a world map. Nothing is loaded from a map service. */
export default function ReportMap({ points, used, selected, beside, describe, onOpen }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const state = useRef<{ map: L.Map; pins: L.LayerGroup }>(null);
  const open = useEffectEvent(onOpen);
  const name = useEffectEvent(describe);

  useEffect(() => {
    const map = L.map(box.current!, {
      attributionControl: false,
      zoomControl: false,
      zoomSnap: 0.25,
      maxZoom: 10,
      maxBounds: [[-85, -180], [85, 180]],
    });
    map.createPane("places").style.zIndex = "300";
    map.createPane("names").style.zIndex = "310"; // the pins are above both
    const draw = (shapes: typeof states, className: string) =>
      L.geoJSON(shapes, { pane: "places", interactive: false, style: { className } }).addTo(map);
    const names = [
      { text: "United States", at: L.latLng(43.5, -108.5), degrees: 57, state: false },
      ...namesOf(draw(countries, "land")),
      ...namesOf(draw(states, "land state"), true),
    ];
    L.control.zoom({ position: "topright" }).addTo(map);
    const written = L.layerGroup().addTo(map);
    map.on("moveend resize", () => writeNames(map, names, written));
    const fitEarth = () => {
      const { x, y } = map.getSize();
      map.setMinZoom(Math.floor(4 * Math.log2(Math.max(64, Math.min(x, y)) / 256)) / 4);
    };
    fitEarth();
    map.on("resize", fitEarth);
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
    const { map } = state.current!;
    map.invalidateSize({ pan: false });
    map.fitBounds(bounds, { padding: [36, 36], maxZoom: 6, animate: false });
  }, [points, beside]);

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

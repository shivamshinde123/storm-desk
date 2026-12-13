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
type Name = { text: string; at: L.LatLng; degrees: number; state: boolean };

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
for (const { geometry } of [...countries.features, ...states.features]) {
  if (geometry.type === "Polygon") geometry.coordinates.forEach(join);
  if (geometry.type === "MultiPolygon") geometry.coordinates.flat().forEach(join);
}

/** Where to write the name of each shape: in its largest part, with the width of that part. */
function namesOf(shapes: L.GeoJSON, state: boolean): Name[] {
  return shapes.getLayers().map((layer) => {
    const shape = layer as L.Polygon & { feature: { properties: { name: string } } };
    const parts = (shape.getLatLngs() as L.LatLng[][][]).map((part) =>
      Array.isArray(part[0]) ? part[0] : (part as unknown as L.LatLng[]),
    );
    const width = (part: L.LatLng[]) => {
      const bounds = L.latLngBounds(part);
      return bounds.getEast() - bounds.getWest();
    };
    const largest = parts.reduce((a, b) => (width(b) > width(a) ? b : a));
    return {
      text: shape.feature.properties.name,
      at: L.PolyUtil.polygonCenter(largest, L.CRS.EPSG3857),
      degrees: width(largest),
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
    if (state && zoom < STATE_ZOOM) continue;
    if (degrees * pixels < text.length * 6.5 || !view.contains(at)) continue;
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
  describe: (id: string) => string;
  onOpen: (id: string) => void;
};

/** The supplied coordinates on a world map. Nothing is loaded from a map service. */
export default function ReportMap({ points, used, selected, describe, onOpen }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const state = useRef<{ map: L.Map; pins: L.LayerGroup }>(null);
  const open = useEffectEvent(onOpen);
  const name = useEffectEvent(describe);

  useEffect(() => {
    const map = L.map(box.current!, {
      attributionControl: false,
      zoomControl: false,
      zoomSnap: 0.25,
      minZoom: 0.5, // the whole Earth, also on a phone
      maxZoom: 10,
      maxBounds: [[-85, -180], [85, 180]],
    });
    map.createPane("places").style.zIndex = "300";
    map.createPane("names").style.zIndex = "310"; // the pins are above both
    const draw = (shapes: typeof states, className: string) =>
      L.geoJSON(shapes, { pane: "places", interactive: false, style: { className } }).addTo(map);
    const names = [
      ...namesOf(draw(countries, "land"), false),
      ...namesOf(draw(states, "land state"), true),
    ];
    L.control.zoom({ position: "topright" }).addTo(map);
    const written = L.layerGroup().addTo(map);
    map.on("moveend resize", () => writeNames(map, names, written));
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

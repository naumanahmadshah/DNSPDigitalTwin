// The zoom out: from any asset or site, up through the network that supplies it, to the national grid. Scroll out (or step up the
// ladder on the right) and each level shows the next tier and how the asset connects into it: the street and its feeder, the zone
// substation and its sub-transmission circuits, the transmission substation and its 132 kV circuits, the bulk supply point where the
// network meets the transmission company's 330 kV network, the state's 500 and 330 kV grid with its power stations, and the regions of
// the National Electricity Market joined by their interconnectors. The supply path is drawn throughout, with current flowing along it
// towards the asset. In the vegetation view the same zoom colours the network by the share of spans needing cutting, rolled up as the
// view widens (spans, then H3 cells, then the transmission companies' easements).
//
// mountZoom() builds the view in any container (the 3D site view and the LiDAR view hand over to it when zoomed out past their furthest
// view); zoomScreen() is the full-screen route #/zoom/<kind>/<id>, opened from the drawers, Asset 360, the Network screen and Vegetation.
import { api, h, n0, n1, n2, toast } from "./ui.js";
import { showBehind, ZOOM_BEHIND } from "./behind.js";
import { fog, HAZE } from "./fog.js";
import { spanCanvas, blends, hoverWide, gradLine, hitLine, hitGeo } from "./spanlines.js";

const enc = encodeURIComponent;
const fill = (el, ...kids) => el.replaceChildren(...kids.flat().filter((k) => k !== null && k !== undefined && k !== false));
const pct = (x) => (x === null || x === undefined ? "-" : `${Math.round(x * 100)}%`);
const lc = (t) => (t ? t[0].toLowerCase() + t.slice(1) : t);   // a label inside a sentence: first letter lower case, acronyms kept

// Voltage is ordered, so it is encoded as two one-hue ramps (validated): warm for the transmission network, blue for the distribution
// network, darker and heavier the higher the voltage. HVDC links are dark and dashed.
const KV = [[500, "#7a2a05", 3.6], [400, "#7a2a05", 3.2], [330, "#a33903", 3.0], [275, "#cb4e17", 2.6], [220, "#e4744a", 2.3],
  [110, "#104281", 2.1], [30, "#2a78d6", 1.8], [0, "#6da7ec", 1.4]];
const kvOf = (kv) => KV.find(([k]) => kv >= k) || KV.at(-1);
const KV_LEGEND = [["500 kV", "#7a2a05", 3.6], ["330 kV", "#a33903", 3.0], ["275 kV", "#cb4e17", 2.6], ["220 kV", "#e4744a", 2.3],
  ["132 and 110 kV", "#104281", 2.1], ["33 and 66 kV", "#2a78d6", 1.8], ["11 and 22 kV feeders", "#6da7ec", 1.4], ["HVDC", "#2b2b2b", 2.2, "6 5"]];
// Vegetation needed: the share of spans needing cutting now, one sequential ramp shared by every level (the lightest step recedes on
// purpose: little is needed there); lines carry a dark casing so even the lightest stays visible
const NEED = ["#f9d1c2", "#f49f80", "#e16a3d", "#b7440f", "#842c00"];
let NEED_AT = [0.10, 0.20, 0.30, 0.40];
const needCol = (x) => { if (x === null || x === undefined) return "#9aa3ad"; const i = NEED_AT.findIndex((t) => x < t); return NEED[i === -1 ? 4 : i]; };
const NEED_LEGEND = () => [`Under ${pct(NEED_AT[0])}`, `${pct(NEED_AT[0])} to ${pct(NEED_AT[1])}`, `${pct(NEED_AT[1])} to ${pct(NEED_AT[2])}`,
  `${pct(NEED_AT[2])} to ${pct(NEED_AT[3])}`, `${pct(NEED_AT[3])} or more`];
// power stations: shape says the fuel (colour stays neutral, so identity never rests on colour)
const FUEL_GROUP = { "Black coal": "coal", "Brown coal": "coal", "Natural gas": "gas", Hydro: "hydro", "Pumped hydro": "hydro", Wind: "wind", Solar: "solar", Battery: "battery" };
const SHAPE = {
  coal: (s) => `<rect x="${-s}" y="${-s}" width="${2 * s}" height="${2 * s}" rx="1.5"/>`,
  gas: (s) => `<path d="M0 ${-s * 1.3}L${s * 1.3} 0L0 ${s * 1.3}L${-s * 1.3} 0Z"/>`,
  hydro: (s) => `<circle r="${s * 1.1}"/>`,
  wind: (s) => `<path d="M0 ${-s * 1.35}L${s * 1.2} ${s * 0.9}L${-s * 1.2} ${s * 0.9}Z"/>`,
  solar: (s) => `<path d="M0 ${-s * 1.3}L${s * 0.38} ${-s * 0.38}L${s * 1.3} 0L${s * 0.38} ${s * 0.38}L0 ${s * 1.3}L${-s * 0.38} ${s * 0.38}L${-s * 1.3} 0L${-s * 0.38} ${-s * 0.38}Z"/>`,
  battery: (s) => `<rect x="${-s * 1.2}" y="${-s * 0.75}" width="${s * 2.4}" height="${s * 1.5}" rx="1.5"/><rect x="${s * 1.2}" y="${-s * 0.35}" width="${s * 0.35}" height="${s * 0.7}"/>`,
};
const FUEL_LEGEND = [["coal", "Coal"], ["gas", "Gas"], ["hydro", "Hydro"], ["wind", "Wind"], ["solar", "Solar"], ["battery", "Battery"]];
const glyph = (g, s, cls = "") => `<svg class="zm-glyph ${cls}" viewBox="${-s * 1.6} ${-s * 1.6} ${s * 3.2} ${s * 3.2}" width="${s * 3.2}" height="${s * 3.2}">${SHAPE[g](s)}</svg>`;

const PAD = [36, 36];
// Leaflet focuses the map on a press (for its keyboard panning) and the browser scrolls the page to show it: the press and the release then
// land on different places, and the click on a site is lost. The map takes focus without scrolling.
export function noScrollFocus(m) {
  if (!m.keyboard) return;
  m.keyboard.disable();
  m.keyboard._onMouseDown = function () { if (!this._focused) this._map._container.focus({ preventScroll: true }); };
  m.keyboard.enable();
}
// what the overlays cover: the title at the top, the ladder on the right, the caption card at the bottom left (measured as they stand)
const pads = (root) => {
  const lad = root.querySelector(".zm-ladder"), card = root.querySelector(".zm-card");
  return { tl: L.point(24, 76), br: L.point((lad?.offsetWidth || 160) + 34, Math.min(Math.max(card?.offsetHeight || 0, 150), root.clientHeight * 0.38) + 30) };
};
const DATA = {};   // the layers, read once a session
const load = (k, url) => (DATA[k] ||= api(url).catch((e) => { delete DATA[k]; throw e; }));

// ---------------------------------------------------------------- the view, in any container
export async function mountZoom(host, opt = {}) {
  const st = { mode: opt.mode || "network", ctx: null, levels: [], zl: [], cur: -1, layers: [], live: new Map(), destroyed: false, wheelIn: 0 };
  const mapEl = h("div", { class: "zm-map" });
  const title = h("div", { class: "zm-title" }), seg = h("div", { class: "zm-seg", role: "tablist" });
  const ladder = h("div", { class: "zm-ladder", role: "navigation", "aria-label": "Zoom levels" });
  const card = h("div", { class: "zm-card" }), hint = h("div", { class: "zm-hint" });
  const acts = h("div", { class: "zm-acts" });
  const root = h("div", { class: `zm ${st.mode}` }, mapEl, h("div", { class: "zm-top" }, title, seg), ladder, card, acts, hint,
    opt.hazed ? null : h("div", { class: "zm-wait" }, h("span", { class: "zm-spin" }), "Tracing the supply path up to the national grid"));
  host.append(root);
  const m = L.map(mapEl, { zoomControl: false, attributionControl: true, zoomSnap: 0, zoomDelta: 0.5, scrollWheelZoom: false, minZoom: 3.5,
    maxZoom: 19, preferCanvas: false, worldCopyJump: false, fadeAnimation: true });
  // the haze the map comes out of (handed over from a 3D or LiDAR view that has gone into its own haze), and that thickens again as the map
  // closes in on a site before it lands there
  const haze = fog(root, { z: 900, colour: opt.haze || HAZE });
  if (opt.hazed) { haze.set(1); root.classList.add("hazed"); haze.note("Tracing the supply path up to the national grid"); }   // (the note shows only on a slow load)
  L.control.zoom({ position: "bottomright" }).addTo(m);
  noScrollFocus(m);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, updateWhenZooming: false, keepBuffer: 4, attribution: "&copy; OpenStreetMap contributors. National grid modelled for the demo from public information; locations approximate." }).addTo(m);
  for (const [p, z] of [["zm-area", 330], ["zm-veg", 360], ["zm-spans", 380], ["zm-grid", 400], ["zm-net", 420], ["zm-path", 450], ["zm-node", 610], ["zm-lbl", 640]]) m.createPane(p).style.zIndex = z;
  m.getPane("zm-lbl").style.pointerEvents = "none";
  // SVG, so every layer stays clickable (a canvas takes every pointer event over its whole area, so one canvas pane above another blocks
  // it); only the 20,000 vegetation spans draw on a canvas, in their own pane with nothing to click under them. Thin lines are easy to
  // pick: the spans' canvas takes the nearest span within a few pixels of the pointer, and each SVG line has a wider invisible line over
  // it that takes the pointer (spanlines.js)
  const R = { grid: L.svg({ pane: "zm-grid", padding: 0.4 }), net: L.svg({ pane: "zm-net", padding: 0.4 }), veg: L.svg({ pane: "zm-veg", padding: 0.4 }),
    node: L.svg({ pane: "zm-node", padding: 0.4 }), path: L.svg({ pane: "zm-path", padding: 0.4 }), spans: spanCanvas({ pane: "zm-spans", padding: 0.4 }) };
  m.setView([opt.lat || -33.7, opt.lon || 150.8], 15);
  // Smooth zoom for a trackpad (pinch or two-finger scroll) and for a wheel, as Leaflet's smooth wheel zoom plugin does it: each gesture
  // moves a goal, and the map eases towards it every frame, tiles and canvases following by transform and redrawn when the gesture ends.
  // (Leaflet's own wheel zoom steps, and reads a pinch's small deltas as almost nothing.)
  const SW = { on: false, goal: 0, raf: 0, end: 0, pt: null, ll: null };
  const wheelFrame = () => {
    if (!SW.on) return;
    const z0 = m.getZoom();
    if (Math.abs(SW.goal - z0) > 0.0006) {
      const z = Math.abs(SW.goal - z0) < 0.004 ? SW.goal : z0 + (SW.goal - z0) * 0.3;
      const c = m.unproject(m.project(SW.ll, z).subtract(SW.pt.subtract(m.getSize().divideBy(2))), z);
      m._move(c, z);
      // the lines and markers drawn on the map are stretched from the zoom they were drawn at until the gesture ends; over a long pinch
      // they would swell into blurred bands, so every zoom level or so they are drawn again at the zoom reached
      if (Math.abs(z - SW.rz) > 0.9) { SW.rz = z; redrawVectors(); }
    }
    SW.raf = requestAnimationFrame(wheelFrame);
  };
  const redrawVectors = () => {
    for (const r of Object.values(R)) {
      if (!r._map) continue;
      for (const id in r._layers) r._layers[id]._project();   // at the zoom and origin the view has now
      r._update();                                            // the renderer's bounds, and its paths clipped and drawn in them
      r._updateTransform(r._center, r._zoom);                 // no stretch left
    }
  };
  const wheelEnd = () => { SW.on = false; cancelAnimationFrame(SW.raf); m._moveEnd(true); };
  const zoomBy = (dz, pt) => {
    if (st.leaving || !Number.isFinite(dz) || !dz) return;
    if (!SW.on) { m._stop(); SW.on = true; SW.goal = m.getZoom(); SW.rz = m.getZoom(); SW.pt = pt; SW.ll = m.containerPointToLatLng(pt); m._moveStart(true, false); SW.raf = requestAnimationFrame(wheelFrame); }
    else if (pt.distanceTo(SW.pt) > 6) { SW.pt = pt; SW.ll = m.containerPointToLatLng(pt); }   // the pointer moved: zoom about where it is now
    SW.goal = Math.max(m.getMinZoom(), Math.min(m.getMaxZoom(), SW.goal + dz));
    clearTimeout(SW.end); SW.end = setTimeout(wheelEnd, 160);
    edge(dz, SW.goal);
  };
  mapEl.addEventListener("wheel", (e) => {
    e.preventDefault();
    const px = e.deltaY * (e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? 100 : 1);
    zoomBy(-px * (e.ctrlKey ? 0.011 : 0.0026), m.mouseEventToContainerPoint(e));   // a pinch arrives as small deltas with ctrlKey set
  }, { passive: false });
  let gz = null;   // Safari: a trackpad pinch is a gesture, not a wheel
  mapEl.addEventListener("gesturestart", (e) => { e.preventDefault(); gz = { s: 1 }; });
  mapEl.addEventListener("gesturechange", (e) => { e.preventDefault(); if (!gz) return; const dz = Math.log2(e.scale / gz.s); gz.s = e.scale; zoomBy(dz, m.mouseEventToContainerPoint(e)); });
  mapEl.addEventListener("gestureend", (e) => { e.preventDefault(); gz = null; });
  const ro = new ResizeObserver(() => { m.invalidateSize(); measure(); });
  ro.observe(mapEl);

  let ctx, grid, net;
  try {
    [ctx, grid, net] = await Promise.all([load(`ctx:${opt.kind}/${opt.id}`, `/api/grid/context/${enc(opt.kind)}/${enc(opt.id)}`), load("grid", "/api/grid/backbone"),
      load("net", "/api/grid/network")]);
  } catch (e) {
    const msg = e.status === 404 ? "This asset is not on the network model, so its supply path cannot be traced." : `The zoom out could not load: ${e.message}`;
    if (opt.hazed) {   // a 3D or LiDAR view is waiting under the haze: it takes the failure back (and comes back out of its haze)
      st.destroyed = true; ro.disconnect();
      try { m.remove(); } catch (x) { /* already gone */ }
      root.remove();
      throw Object.assign(new Error(msg), { status: e.status });
    }
    root.querySelector(".zm-wait").textContent = msg;
    return ctl();
  }
  if (st.destroyed) return ctl();
  st.ctx = ctx;
  NEED_AT = ctx.need_scale || NEED_AT;
  // the 3D or LiDAR view handing over adds its own site level: the footprint of what it showed
  st.levels = ctx.levels.slice();
  if (opt.footprint && st.levels[0]?.key !== "site") st.levels.unshift({ key: "site", label: "Site", veg_label: opt.kind === "span" ? "Span" : "Site", bounds: opt.footprint, caption: opt.caption || ctx.levels[0]?.caption, veg_caption: opt.caption || ctx.levels[0]?.veg_caption });
  else if (opt.footprint) st.levels[0] = { ...st.levels[0], bounds: opt.footprint };
  root.querySelector(".zm-wait")?.remove();
  title.replaceChildren(h("span", { class: "zm-kind" }, st.mode === "vegetation" ? "Vegetation, zoom out" : "Where it connects"), h("b", {}, ctx.origin.name));
  fill(seg, [["network", "Network"], ["vegetation", "Vegetation"]].map(([k, l]) => h("button", { type: "button", class: k === st.mode ? "on" : "", "data-k": k, onclick: () => setMode(k) }, l)));
  acts.append(h("button", { class: "behind-q", type: "button", title: "Behind the scenes: how the zoom out is built", onclick: (ev) => { ev.stopPropagation(); showBehind(ev.currentTarget, ZOOM_BEHIND); } }, "?"));
  if (opt.onBack) acts.append(h("button", { class: "btn small primary", type: "button", onclick: () => opt.onBack() }, opt.backLabel || "Back"));
  if (opt.onClose) acts.append(h("button", { class: "btn small", type: "button", onclick: () => opt.onClose() }, "Close"));

  build();
  measure();
  const first = st.levels[0];
  if (opt.handover && st.levels.length > 1) {   // from the 3D or LiDAR view: start where it was, then pull back to the level above
    m.fitBounds(first.bounds, { paddingTopLeft: pads(root).tl, paddingBottomRight: pads(root).br, animate: false, maxZoom: 18.5 });
    setTimeout(() => !st.destroyed && go(1, 1.6), 380);
  } else {
    m.fitBounds((st.levels[opt.level ? Math.max(0, st.levels.findIndex((l) => l.key === opt.level)) : 0] || first).bounds,
      { paddingTopLeft: pads(root).tl, paddingBottomRight: pads(root).br, animate: false, maxZoom: 18 });
  }
  if (opt.hazed) { root.classList.remove("hazed"); haze.note(null); haze.to(0, 950); }   // out of the haze the 3D or LiDAR view went into
  m.on("zoomend", () => { vis(); level(); });
  document.fonts?.ready.then(() => { if (!st.destroyed) declutter(); });
  m.on("moveend", level);
  vis(); level();
  window.__zoom = { map: m, st, root };   // test hook for headless checks (the map, its state, where the asset is)
  return ctl();

  function ctl() {
    return { root, map: m, setMode, go: (k) => go(st.levels.findIndex((l) => l.key === k)),
      flyIn() { const o = st.ctx?.origin; if (o) m.flyTo([o.lat, o.lon], Math.min(19, m.getZoom() + 1), { duration: 0.8 }); },
      hazeTo(p, ms) { root.classList.toggle("hazed", p > 0.5); return haze.to(p, ms); },
      destroy() {   // safe to call more than once (a hand-back and a route change can both take the view down)
        if (st.destroyed) return;
        st.destroyed = true; ro.disconnect();
        try { m.remove(); } catch (e) { /* already taken down with its container */ }
        root.remove();
      } };
  }

  // ---------------------------------------------------------------- layers
  // each layer has the zoom range it shows in and the modes it belongs to; vis() keeps the map to what the zoom asks for
  function add(layer, min, max, modes = ["network", "vegetation"], restyle = null) { st.layers.push({ layer, min, max, modes, restyle }); return layer; }

  function build() {
    const C = ctx.highlight, B = Object.fromEntries(grid.nodes.map((n) => [n.node_id, n]));
    const hl = { lines: new Set(C.grid_lines), nodes: new Set(C.grid_nodes), feeders: new Set(C.feeders), zones: new Set(C.zones), ts: new Set(C.ts), bsps: new Set(C.bsps) };
    // -- regions and the network's footprint, for the widest levels
    const regions = L.layerGroup();
    const SHORT = { SWIS: "South West WA", NWIS: "Pilbara", DKIS: "Darwin to Katherine", ASIS: "Alice Springs", TCIS: "Tennant Creek", NWQ: "Mount Isa",
      NSW1: "New South Wales and the ACT" };
    for (const r of grid.regions) {
      const nem = r.market === "NEM";
      L.marker([r.label_lat, r.label_lon], { pane: "zm-lbl", interactive: false, icon: L.divIcon({ className: `zm-region ${nem ? "" : "small"}`, iconSize: null,
        html: `${SHORT[r.region_id] || r.name}${nem ? "" : `<small>${r.region_id === "SWIS" ? "own market (WEM)" : "own system"}</small>`}` }) }).addTo(regions);
    }
    add(regions, 0, 6.2);
    const foot = L.layerGroup();
    for (const a of net.areas) {
      if (a.hull.length < 3) continue;
      L.polygon(a.hull, { pane: "zm-area", color: "#0c5a66", weight: 1.5, fillColor: "#0c5a66", fillOpacity: 0.16, dashArray: "4 3", interactive: false }).addTo(foot);
    }
    const allp = net.areas.flatMap((a) => a.hull);
    if (allp.length) {
      const c = [allp.reduce((s, p) => s + p[0], 0) / allp.length, allp.reduce((s, p) => s + p[1], 0) / allp.length];
      L.marker(c, { pane: "zm-lbl", interactive: false, icon: L.divIcon({ className: "zm-ours", iconSize: null, html: "<b>Our network</b>Metro West, Ranges and Coast" }) }).addTo(foot);
    }
    add(foot, 0, 9.25);
    // -- the national grid (network view: by voltage; the easements colour it in the vegetation view)
    const gl = L.layerGroup();
    for (const l of grid.lines) {
      if (!l.path?.length) continue;
      const [, col, w] = kvOf(l.kv), dc = l.current_type === "DC", future = l.status !== "Operational";
      const line = L.polyline(l.path, { renderer: R.grid, color: dc ? "#2b2b2b" : col, weight: w, opacity: future ? 0.55 : hl.lines.has(l.line_id) ? 1 : 0.9,
        dashArray: dc || future ? (future ? "3 6" : "7 5") : null, lineCap: "round", interactive: false });
      line._zw = w;
      line.addTo(gl);
      const hit = hitLine(l.path, R.grid); hit._hit = true;
      hit.bindTooltip(`${l.name}${future ? ` (${l.status.toLowerCase()})` : ""}`, { sticky: true, className: "zm-tip" }).on("click", (e) => linePopup(e, l, B)).addTo(gl);
    }
    add(gl, 0, 19, ["network"], (z) => gl.eachLayer((x) => !x._hit && x.setStyle({ weight: x._zw * (z <= 5 ? 0.62 : z <= 7 ? 0.85 : z >= 12 ? 1.5 : 1.1) })));
    const icCase = L.layerGroup();   // at the widest zoom the interconnectors stand out by a casing; their names come in one step closer
    for (const l of grid.lines) if (l.interconnector_id && l.path?.length && l.status === "Operational")
      L.polyline(l.path, { renderer: R.grid, color: "#ffffff", weight: 7, opacity: 0.9, interactive: false, lineCap: "round" }).addTo(icCase);
    add(icCase, 0, 5.75, ["network"]);
    const ics = L.layerGroup();
    for (const ic of grid.interconnectors) {
      const ls = grid.lines.filter((l) => ic.line_ids.includes(l.line_id) && l.path?.length);
      if (!ls.length) continue;
      const mid = ls[Math.floor(ls.length / 2)].path, p = mid[Math.floor(mid.length / 2)];
      L.marker(p, { pane: "zm-lbl", interactive: false, icon: L.divIcon({ className: `zm-ic ${ic.status !== "Operational" ? "future" : ""}`, iconSize: null,
        html: `<b>${ic.name.replace(/ \(.*\)$/, "")}</b>${ic.status !== "Operational" ? "planned" : `up to ${n0(Math.max(ic.nominal_from_to_mw, ic.nominal_to_from_mw))} MW`}` }) }).addTo(ics);
    }
    add(ics, 5.0, 7.4, ["network"]);
    // -- substations and converter stations (small squares), power stations (shape by fuel, size by capacity)
    const subs = L.layerGroup(), subsLbl = L.layerGroup(), gens = L.layerGroup(), gensLbl = L.layerGroup();
    for (const n of grid.nodes) {
      if (n.is_ours) continue;   // the bulk supply points are drawn with the distributor's network
      if (n.kind === "power_station") {
        const g = FUEL_GROUP[n.fuel] || "gas", s = Math.max(3.2, Math.min(8, Math.sqrt(n.capacity_mw || 50) / 6));
        L.marker([n.lat, n.lon], { pane: "zm-node", icon: L.divIcon({ className: `zm-gen ${n.status !== "Operational" ? "future" : ""}`, iconSize: [s * 3.2, s * 3.2], html: glyph(g, s) }) })
          .bindTooltip(`${n.name}: ${n0(n.capacity_mw)} MW, ${(n.fuel || "").toLowerCase()}`, { className: "zm-tip" }).on("click", (e) => nodePopup(e, n)).addTo(gens);
        if ((n.capacity_mw || 0) >= 1000) L.marker([n.lat, n.lon], { pane: "zm-lbl", interactive: false, icon: L.divIcon({ className: "zm-lbl gen", iconSize: null, html: n.name }) }).addTo(gensLbl);
      } else {
        L.circleMarker([n.lat, n.lon], { renderer: R.node, radius: (n.max_kv || 0) >= 330 ? 4.2 : 3.4, color: "#2b2b2b", weight: 1.4, fillColor: "#ffffff", fillOpacity: 1 })
          .bindTooltip(`${n.name} ${n.voltage_kv} kV${n.kind === "converter" ? ", HVDC converter station" : ""}`, { className: "zm-tip" }).on("click", (e) => nodePopup(e, n)).addTo(subs);
        if ((n.max_kv || 0) >= 330 || n.kind === "converter" || hl.nodes.has(n.node_id))
          L.marker([n.lat, n.lon], { pane: "zm-lbl", interactive: false, icon: L.divIcon({ className: `zm-lbl ${hl.nodes.has(n.node_id) ? "hl" : ""}`, iconSize: null, html: n.name }) }).addTo(subsLbl);
      }
    }
    add(subs, 6.0, 19, ["network"]); add(subsLbl, 8.5, 13, ["network"]); add(gens, 4.5, 19, ["network"]); add(gensLbl, 6.0, 12, ["network"]);
    // -- the distributor's network: bulk supply points, 132 kV circuits, transmission substations, sub-transmission, zones, feeders
    const tl = L.layerGroup();
    for (const l of net.lines_132) {
      L.geoJSON(l.geo, { renderer: R.net, style: { color: "#104281", weight: 2.6, opacity: 0.9 }, interactive: false }).addTo(tl);
      hitGeo(l.geo, R.net).bindTooltip(`132 kV circuit ${l.circuit}, ${n1(l.route_km)} km`, { sticky: true, className: "zm-tip" }).addTo(tl);
    }
    add(tl, 7.5, 19, ["network"]);
    const stx = L.layerGroup();
    for (const l of net.subtransmission) {
      L.geoJSON(l.geo, { renderer: R.net, style: { color: "#2a78d6", weight: 2, opacity: 0.9 }, interactive: false }).addTo(stx);
      hitGeo(l.geo, R.net).bindTooltip(`${l.kv} kV circuit ${l.circuit} to ${(net.zones.find((z) => z.zs_id === l.zs_id) || {}).name || l.zs_id}, ${n1(l.route_km)} km`, { sticky: true, className: "zm-tip" }).addTo(stx);
    }
    add(stx, 9.25, 19, ["network"]);
    const fd = L.layerGroup(), fdVeg = L.layerGroup();
    for (const f of net.feeders) {
      const mine = hl.feeders.has(f.feeder_id) || hl.zones.has(f.zs_id);
      L.geoJSON(f.geo, { renderer: R.net, style: { color: "#6da7ec", weight: mine ? 2.2 : 1.4, opacity: mine ? 1 : 0.75 }, interactive: false }).addTo(fd);
      hitGeo(f.geo, R.net).bindTooltip(`Feeder ${f.feeder_id} (${f.feeder_name}), ${n0(f.customers)} customers. Select to fly down to it.`, { sticky: true, className: "zm-tip" })
        .on("click", (e) => pick(e, `feeder/${enc(f.feeder_id)}`, e.latlng, `feeder ${f.feeder_id}`)).addTo(fd);
      L.geoJSON(f.geo, { renderer: R.net, style: { color: "#5d6b78", weight: 1, opacity: 0.45 }, interactive: false }).addTo(fdVeg);
    }
    add(fd, 10.75, 19, ["network"]); add(fdVeg, 11.5, 19, ["vegetation"]);
    const ties = L.layerGroup();
    for (const t of net.ties) L.circleMarker([t.lat, t.lon], { renderer: R.node, radius: 4, color: "#2a78d6", weight: 2, fillColor: "#fff", fillOpacity: 1, dashArray: "2 2" })
      .bindTooltip(`Normally open point ${t.nop}: ${t.feeder_id} to ${t.tie_feeder}${t.other_zone ? ` (${t.other_zone})` : ""}`, { className: "zm-tip" }).addTo(ties);
    add(ties, 12.75, 19, ["network"]);
    const ds = L.layerGroup();
    for (const d of ctx.ds || []) L.circleMarker([d.lat, d.lon], { renderer: R.node, radius: 3.2, color: "#3c4a57", weight: 1, fillColor: "#e8edf2", fillOpacity: 1 })
      .bindTooltip(`${d.ds_id}: ${n0(d.kva)} kVA ${lc(d.ds_type_label || "distribution")} substation, ${n0(d.customers)} customers. Select to fly down to its street.`, { className: "zm-tip" })
      .on("click", (e) => pick(e, `ds/${enc(d.ds_id)}`, [d.lat, d.lon], `substation ${d.ds_id}`)).addTo(ds);
    add(ds, 14, 19, ["network"]);
    const ours = L.layerGroup(), oursLbl = L.layerGroup();
    for (const z of net.zones) {
      L.circleMarker([z.lat, z.lon], { renderer: R.node, radius: hl.zones.has(z.zs_id) ? 6.5 : 5, color: "#ffffff", weight: 2, fillColor: "#2a78d6", fillOpacity: 1 })
        .bindTooltip(`${z.name}: ${n0(z.feeders)} feeders, ${n0(z.customers)} customers. Select to fly down to it.`, { className: "zm-tip" })
        .on("click", (e) => pick(e, `zone/${enc(z.zs_id)}`, [z.lat, z.lon], z.name)).addTo(ours);
      L.marker([z.lat, z.lon], { pane: "zm-lbl", interactive: false, icon: L.divIcon({ className: `zm-lbl ours ${hl.zones.has(z.zs_id) ? "hl" : ""}`, iconSize: null, html: z.name.replace(/ zone substation$/i, "") }) }).addTo(oursLbl);
    }
    const tsNodes = L.layerGroup(), tsLbl = L.layerGroup();
    for (const t of net.transmission) {
      L.circleMarker([t.lat, t.lon], { renderer: R.node, radius: hl.ts.has(t.ts_id) ? 7.5 : 6.5, color: "#ffffff", weight: 2.2, fillColor: "#104281", fillOpacity: 1 })
        .bindTooltip(`${t.name}: ${t.transformers} × ${t.transformer_mva} MVA, ${t.kv}/${t.secondary_kv} kV. Select to fly down to it.`, { className: "zm-tip" })
        .on("click", (e) => pick(e, `transmission/${enc(t.ts_id)}`, [t.lat, t.lon], t.name)).addTo(tsNodes);
      L.marker([t.lat, t.lon], { pane: "zm-lbl", interactive: false, icon: L.divIcon({ className: `zm-lbl ours ts ${hl.ts.has(t.ts_id) ? "hl" : ""}`, iconSize: null, html: t.name.replace(/ transmission substation$/i, "") }) }).addTo(tsLbl);
    }
    const bspNodes = L.layerGroup(), bspLbl = L.layerGroup();
    for (const b of net.bsps) {
      const c = grid.connections.find((x) => x.bsp_id === b.bsp_id);
      L.marker([b.lat, b.lon], { pane: "zm-node", icon: L.divIcon({ className: `zm-bsp ${hl.bsps.has(b.bsp_id) ? "hl" : ""}`, iconSize: [16, 16], html: "<i></i>" }) })
        .bindTooltip(`${b.name}${c ? `, connection point ${c.connection_point_id}, loss factor ${c.mlf.toFixed(4)}` : ""}. Select to fly down to it.`, { className: "zm-tip" })
        .on("click", (e) => pick(e, `bsp/${enc(b.bsp_id)}`, [b.lat, b.lon], b.name)).addTo(bspNodes);
      L.marker([b.lat, b.lon], { pane: "zm-lbl", interactive: false, icon: L.divIcon({ className: `zm-lbl bsp ${hl.bsps.has(b.bsp_id) ? "hl" : ""}`, iconSize: null, html: b.name.replace(/ bulk supply point$/i, " BSP") }) }).addTo(bspLbl);
    }
    add(ours, 9.25, 19); add(oursLbl, 10.5, 19); add(tsNodes, 7.75, 19); add(tsLbl, 9.0, 19, ["network"]); add(bspNodes, 6.5, 19); add(bspLbl, 7.5, 19);
    // -- the supply path, from the grid towards the asset: its own voltage, a glow, and current flowing along it
    const path = L.layerGroup();
    for (const s of ctx.path) {
      if (!s.path?.length) continue;
      const col = kvOf(s.kv)[1];
      L.polyline(s.path, { renderer: R.path, color: col, weight: 9, opacity: 0.22, className: "zm-glow", interactive: false }).addTo(path);
      L.polyline(s.path, { renderer: R.path, color: col, weight: 3.6, opacity: 1, interactive: false }).addTo(path);
      L.polyline(s.path, { renderer: R.path, color: "#ffffff", weight: 2.2, opacity: 0.95, dashArray: "2 16", className: "zm-flow", interactive: false }).addTo(path);
    }
    for (const fid of C.feeders) {
      const f = net.feeders.find((x) => x.feeder_id === fid);
      if (f) L.geoJSON(f.geo, { renderer: R.path, style: { color: "#2a78d6", weight: 4.2, opacity: 0.95 }, interactive: false }).addTo(path);
    }
    add(path, 0, 19, ["network"]);
    // -- the asset itself: a ring that pulses, and what the 3D or LiDAR view showed
    const me = L.layerGroup();
    const o = ctx.origin;
    if (opt.footprint) L.rectangle(opt.footprint, { pane: "zm-path", color: "#ffb000", weight: 2.5, dashArray: "5 4", fillOpacity: 0.06, interactive: false }).addTo(me);
    L.marker([o.lat, o.lon], { pane: "zm-node", icon: L.divIcon({ className: "zm-me", iconSize: [26, 26], html: "<i></i><i></i>" }) })
      .bindTooltip(sceneOf() ? `${o.name}: select to fly back down to it` : o.name, { className: "zm-tip" }).on("click", () => land()).addTo(me);
    add(me, 0, 19);
    if (o.kind !== "network") {
      const meLbl = L.marker([o.lat, o.lon], { pane: "zm-lbl", interactive: false, icon: L.divIcon({ className: "zm-me-lbl", iconSize: null, html: `<b>${o.name}</b>${opt.hereLabel || "you are here"}` }) });
      add(L.layerGroup([meLbl]), 6.5, 19);
    }
    if (st.mode === "vegetation") buildVeg();
  }

  async function buildVeg() {
    if (st.vegBuilt) return;
    st.vegBuilt = true;
    let v;
    try { v = await load("veg", "/api/grid/vegetation"); } catch (e) { toast(`The vegetation layers could not load: ${e.message}`, "red"); st.vegBuilt = false; return; }
    if (st.destroyed) return;
    NEED_AT = v.scale || NEED_AT;
    // H3 cells at four resolutions, each over the zoom its cells read best at
    const ranges = { 8: [10.25, 11.5], 7: [9, 10.25], 6: [7.5, 9], 5: [0, 7.5] };
    for (const [res, [lo, hi]] of Object.entries(ranges)) {
      const g = L.layerGroup();
      for (const c of v.hexes[res] || []) {
        L.polygon(c.ring, { renderer: R.veg, color: "#ffffff", weight: res >= 7 ? 1 : 1.5, fillColor: needCol(c.need_share), fillOpacity: 0.62 })
          .bindTooltip(`${pct(c.need_share)} of ${n0(c.bays)} spans need cutting${c.high_risk ? `, ${n0(c.high_risk)} at high risk` : ""}`, { sticky: true, className: "zm-tip" })
          .on("click", (e) => m.flyTo(e.latlng, Math.min(18, m.getZoom() + 1.6), { duration: 1.0 })).addTo(g);
      }
      add(g, lo, hi, ["vegetation"]);
    }
    // the transmission companies' easements, section by section (a dark casing keeps the lightest sections visible)
    const ease = L.layerGroup(), surveyed = new Set(v.easements.map((s) => s.line_id));
    for (const l of grid.lines) {   // one continuous dark casing per line, the sections coloured on top of it
      if (surveyed.has(l.line_id) && l.path?.length) L.polyline(l.path, { renderer: R.grid, color: "#3a332f", weight: 4.8, opacity: 0.5, interactive: false, lineCap: "round" }).addTo(ease);
    }
    const secs = v.easements.filter((s) => s.path?.length > 1);
    const sg = blends(secs.map((s) => ({ a: s.path[0], b: s.path.at(-1), colour: needCol(s.need_share), group: s.line_id })), 0.2);
    secs.forEach((s, i) => {   // each section blends into the next one's colour where they join, its own colour along its middle
      const line = gradLine(s.path, sg[i], { renderer: R.grid, color: needCol(s.need_share), weight: 3, opacity: 1, lineCap: "butt", interactive: false }).addTo(ease);
      hitLine(s.path, R.grid).bindTooltip(`${s.line_name}, section ${s.section_no}: ${pct(s.need_share)} of ${n0(s.spans)} spans need work`, { sticky: true, className: "zm-tip" })
        .on("mouseover", () => line.setStyle({ weight: 5.4 })).on("mouseout", () => line.setStyle({ weight: 3 }))
        .on("click", (e) => easePopup(e, s)).addTo(ease);
    });
    add(ease, 0, 19, ["vegetation"]);
    st.spansAt = 11.5;   // and every surveyed span by its tier, from the feeder level in: loaded the first time the view gets there (loadSpans)
    vis();
  }

  async function loadSpans() {
    if (st.spans) return;
    st.spans = L.layerGroup();
    const d = await api("/api/vegetation/map-spans").catch(() => null);
    if (!d || st.destroyed) return;
    const TIER = { high_risk: "#842c00", cut_required: "#e16a3d", planned: "#f49f80", no_action: "#8fb59b" }, mine = new Set(ctx.highlight.feeders);
    // every tier at one width; the asset's own feeder stands out by its full colour, the rest stay readable but quieter; each span blends
    // into its neighbours' colours at the poles it shares with them, its own colour along its middle (spanlines.js)
    const lines = d.spans.map(([, t, , a0, o0, a1, o1, fid]) => ({ a: [a0, o0], b: [a1, o1], colour: TIER[t] || "#9aa3ad", group: !mine.size || mine.has(fid) ? 1 : 0 }));
    const grads = blends(lines, 0.2);
    d.spans.forEach(([id, t, c, a0, o0, a1, o1], i) => {
      const own = lines[i].group === 1;
      hoverWide(L.polyline([[a0, o0], [a1, o1]], { renderer: R.spans, color: lines[i].colour, grad: grads[i], weight: 4.4, opacity: own ? 1 : 0.45, lineCap: own ? "round" : "butt" }))
        .bindTooltip(`${id}, ${d.tiers[t] || t}: ${n2(c)} m clearance`, { sticky: true, className: "zm-tip" })
        .on("click", () => descendTo(null, [(a0 + a1) / 2, (o0 + o1) / 2], id, `span ${id}`)).addTo(st.spans);   // down onto the span itself
    });
    add(st.spans, st.spansAt, 19, ["vegetation"]);
    vis();
  }

  function vis() {
    const z = m.getZoom();
    for (const x of st.layers) {
      const on = x.modes.includes(st.mode) && z >= x.min && (z < x.max || x.max >= 19);
      if (on && !m.hasLayer(x.layer)) x.layer.addTo(m);
      if (!on && m.hasLayer(x.layer)) m.removeLayer(x.layer);
      if (on && x.restyle) x.restyle(z);
    }
    if (st.mode === "vegetation" && z >= (st.spansAt || 99) && !st.spans) loadSpans();
    root.dataset.zoom = z.toFixed(2);
    declutter();
  }

  // Labels never sit on one another: in order of importance (the asset's own, our network's, those on the supply path, the
  // interconnectors, the regions, then bulk supply points, transmission substations, zones, other substations and power stations) each
  // takes its place; a site's label tries the other sides of its marker first, and one with no room left is hidden until the zoom gives
  // it room.
  function declutter() {
    const pane = m.getPane("zm-lbl");
    if (!pane) return;
    const els = [...pane.querySelectorAll(".zm-lbl, .zm-region, .zm-ours, .zm-ic, .zm-me-lbl")];
    for (const e of els) { e.style.visibility = ""; e.style.marginLeft = ""; e.style.marginTop = ""; }
    const rank = (c) => (c.contains("zm-me-lbl") ? 0 : c.contains("zm-ours") ? 1 : c.contains("hl") ? 2 : c.contains("zm-ic") ? 3 : c.contains("zm-region") ? 4
      : c.contains("bsp") ? 5 : c.contains("ts") ? 6 : c.contains("ours") ? 7 : c.contains("gen") ? 9 : 8);
    const items = els.map((e) => ({ e, k: rank(e.classList), r: e.getBoundingClientRect() })).filter((x) => x.r.width > 0).sort((a, b) => a.k - b.k);
    const taken = [], gap = 2;
    const clear = (l, t, r, b) => !taken.some((q) => l < q[2] + gap && r > q[0] - gap && t < q[3] + gap && b > q[1] - gap);
    for (const { e, r } of items) {
      const w = r.width, hh = r.height, site = e.classList.contains("zm-lbl");
      const tries = site ? [[0, 0], [-(w + 14), 0], [-(w / 2), -(hh + 8)], [-(w / 2), hh + 6]] : [[0, 0]];   // right, left, above, below
      const at = tries.find(([dx, dy]) => clear(r.left + dx, r.top + dy, r.right + dx, r.bottom + dy));
      if (!at) { e.style.visibility = "hidden"; continue; }
      if (at[0] || at[1]) { e.style.marginLeft = `${at[0]}px`; e.style.marginTop = `${at[1]}px`; }
      taken.push([r.left + at[0], r.top + at[1], r.right + at[0], r.bottom + at[1]]);
    }
  }

  // ---------------------------------------------------------------- landing: back down onto a site
  // Past the closest level, near the asset, the haze thickens as the map closes in; at the map's closest zoom a little more lands on the
  // asset (back into the view it came from, or down into its own 3D view). A site picked anywhere on the map flies down into its 3D view;
  // a span picked in the vegetation view flies down into its LiDAR view.
  function sceneOf() {
    const o = ctx.origin, f = ctx.highlight.feeders[0];
    return { zone: `zone/${enc(o.id)}`, ts: `transmission/${enc(o.id)}`, bsp: `bsp/${enc(o.id)}`, ds: `ds/${enc(o.id)}`, feeder: `feeder/${enc(o.id)}`, node: `grid/${enc(o.id)}`,
      nmi: o.ds_id ? `ds/${enc(o.ds_id)}` : null, span: f ? `feeder/${enc(f)}` : null, asset: f ? `feeder/${enc(f)}` : null }[o.kind] || null;
  }
  function nearOrigin() {
    const o = ctx.origin, pt = m.latLngToContainerPoint([o.lat, o.lon]), sz = m.getSize();
    return Math.abs(pt.x - sz.x / 2) < sz.x * 0.32 && Math.abs(pt.y - sz.y / 2) < sz.y * 0.32;
  }
  function edge(dz, goal) {
    if (st.leaving || !st.zl.length || !(opt.onBack || sceneOf() || ctx.origin.kind === "span")) return;
    if (!nearOrigin()) { if (haze.p) haze.set(0); st.landAcc = 0; hint.classList.remove("on"); return; }
    const site = Math.min(st.zl[0], 18.6), top = m.getMaxZoom();
    const p = Math.max(0, Math.min(1, (goal - site) / Math.max(0.3, top - site))) * 0.42;
    haze.set(p);
    hint.textContent = `Keep zooming in to land on ${ctx.origin.name}`;
    hint.classList.toggle("on", p > 0.12);
    if (dz > 0 && goal >= top - 0.02) { st.landAcc = (st.landAcc || 0) + dz; if (st.landAcc > 0.1) land(); }
    else if (dz < 0) st.landAcc = 0;
  }
  function land() {
    if (st.leaving) return;
    hint.classList.remove("on");
    if (opt.onBack) { st.leaving = true; opt.onBack({ p: haze.p }); return; }   // back into the 3D or LiDAR view it came from
    const o = ctx.origin;
    if (st.mode === "vegetation" && o.kind === "span") descendTo(null, [o.lat, o.lon], o.id, `span ${o.id}`);
    else if (sceneOf()) descendTo(sceneOf(), [o.lat, o.lon], null, o.name);
  }
  function pick(e, scene, latlng, label) {
    L.DomEvent.stopPropagation(e);
    if (opt.onBack && scene === sceneOf()) { land(); return; }   // its own site: back down into the 3D view it came from
    descendTo(scene, latlng, null, label);
  }
  // the drone comes down: the map flies in, the haze closes over it, and the new view opens under the haze (and comes out of it)
  function descendTo(scene, latlng, span = null, label = "") {
    if (st.leaving) return;
    // the 3D view the map was opened from (a feeder's street, say, whose map is centred on its substation): back down into it. Asking
    // for the address the page is already at would open nothing, and the view would stay paused under the haze
    if (!span && opt.onBack && opt.route && sameHash(`#/scene/${scene}`, opt.route)) { land(); return; }
    st.leaving = true;
    m.closePopup();
    if (SW.on) wheelEnd();   // a pinch still easing would fight the flight down
    // a 3D view opens in the page, so the haze covers the page; a LiDAR view opens in its own window, so it covers the whole window
    const cover = fog(span ? (root.closest(".modal") || document.body) : (document.getElementById("view") || root), { fixed: true, z: 3400, colour: opt.haze || HAZE });
    cover.set(haze.p);
    cover.note(label ? `Flying down to ${label}` : "Flying down");   // shows only if the view below takes a moment to open
    // the haze never strands the page: it clears if the view below fails to open, if the page moves on elsewhere first, or if the view
    // takes too long (its own loading note then shows)
    const clear = () => { if (!cover.el.isConnected) return; if (window.__descend?.haze === cover) window.__descend = null; cover.to(0, 380).then(() => cover.remove()); };
    document.addEventListener("route-failed", clear, { once: true });
    setTimeout(clear, 15000);
    const ll = L.latLng(latlng);
    m.flyTo(ll, Math.min(18.9, Math.max(m.getZoom() + 1.2, span ? 18.3 : 16.6)), { duration: 1.1 });
    setTimeout(() => cover.to(1, 700).then(() => {
      if (span) {
        if (opt.onSpan) { opt.onSpan(span, { haze: cover }); return; }   // inside the LiDAR window: it moves to the span itself
        import("./lidar.js").then((x) => x.openLidar(span, { descend: cover }));   // over this view: closing it comes back here
        st.leaving = false; haze.set(0);
        return;
      }
      window.__descend = { haze: cover, at: performance.now() };   // the 3D view picks it up when it is built, and comes down out of the haze
      opt.onLeave?.();
      const to = `#/scene/${scene}`;
      if (sameHash(to, location.hash)) document.dispatchEvent(new CustomEvent("route-again"));   // already the address: the page draws it again
      else location.hash = to;
      const away = () => { if (location.hash !== to) { window.removeEventListener("hashchange", away); clear(); } };
      window.addEventListener("hashchange", away);
    }), 380);
  }

  // ---------------------------------------------------------------- the ladder and the caption
  function measure() {
    if (!st.levels.length) return;
    const p = pads(root);
    st.zl = st.levels.map((l) => m.getBoundsZoom(L.latLngBounds(l.bounds), false, p.tl.add(p.br)));
    paintLadder();
  }
  function level() {
    if (!st.zl.length) return;
    const z = m.getZoom();
    let best = 0;
    st.zl.forEach((lz, i) => { if (Math.abs(z - lz) < Math.abs(z - st.zl[best])) best = i; });
    if (best !== st.cur) { st.cur = best; paintLadder(); }
    paintCard();
  }
  function go(i, dur = 1.25) {
    const l = st.levels[i];
    if (!l) return;
    const p = pads(root);
    m.flyToBounds(l.bounds, { paddingTopLeft: p.tl, paddingBottomRight: p.br, duration: dur, maxZoom: 18.5 });
  }
  function paintLadder() {
    const veg = st.mode === "vegetation";
    fill(ladder, h("div", { class: "zm-ladder-h" }, "Zoom out"), st.levels.map((l, i) =>
      h("button", { type: "button", class: `zm-step ${i === st.cur ? "on" : ""} ${i < st.cur ? "below" : ""}`, "data-k": l.key, title: veg ? l.veg_caption : l.caption, onclick: () => go(i) },
        h("i", {}), h("span", {}, veg ? l.veg_label : l.label))));
  }
  function paintCard() {
    const l = st.levels[st.cur];
    if (!l) return;
    const veg = st.mode === "vegetation";
    const legend = veg
      ? h("div", { class: "zm-legend" }, h("div", { class: "zm-legend-h" }, "Spans needing cutting now"),
        h("div", { class: "zm-ramp" }, NEED_LEGEND().map((t, i) => h("span", {}, h("i", { style: `background:${NEED[i]}` }), t))),
        h("p", { class: "zm-note" }, "Our network from its LiDAR campaign: spans close in, H3 cells as the view widens. The transmission easements from each company's survey (modelled for the demo)."))
      : h("div", { class: "zm-legend" }, h("div", { class: "zm-legend-h" }, "Voltage"),
        h("div", { class: "zm-kv" }, KV_LEGEND.filter(([t]) => (m.getZoom() >= 10.5 ? true : !/feeders/.test(t))).map(([t, c, w, dash]) =>
          h("span", { html: `<svg viewBox="0 0 26 8" width="26" height="8"><line x1="1" y1="4" x2="25" y2="4" stroke="${c}" stroke-width="${w}" ${dash ? `stroke-dasharray="${dash}"` : ""} stroke-linecap="round"/></svg>${t}` }))),
        m.getZoom() < 9 ? h("div", { class: "zm-fuels" }, FUEL_LEGEND.map(([g, t]) => h("span", { html: `${glyph(g, 4)}${t}` }))) : null);
    fill(card, h("div", { class: "zm-card-h" }, h("span", { class: "zm-lv" }, veg ? l.veg_label : l.label), h("span", { class: "zm-of" }, `${st.cur + 1} of ${st.levels.length}`)),
      h("p", { class: "zm-cap" }, veg ? l.veg_caption || l.caption : l.caption), legend);
  }

  function setMode(k) {
    if (k === st.mode) return;
    st.mode = k;
    root.classList.toggle("vegetation", k === "vegetation"); root.classList.toggle("network", k === "network");
    seg.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.k === k));
    title.firstChild.textContent = k === "vegetation" ? "Vegetation, zoom out" : "Where it connects";
    if (k === "vegetation") buildVeg();
    vis(); paintLadder(); paintCard();
    opt.onMode?.(k);
  }

  // ---------------------------------------------------------------- what a click tells
  function popup(e, ...kids) {
    const el = h("div", { class: "zm-pop" }, ...kids.filter(Boolean));
    L.popup({ className: "zm-popup", maxWidth: 340, autoPanPadding: [40, 40] }).setLatLng(e.latlng).setContent(el).openOn(m);
  }
  // (function declarations, not consts: everything below the view's return is reached only by hoisting, and a const there is never set)
  function kvRow(rows) { return h("dl", {}, rows.filter(([, v]) => v !== null && v !== undefined && v !== "").flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v)])); }
  function btn(t, f, cls = "") { return h("button", { type: "button", class: `btn small ${cls}`, onclick: f }, t); }
  function nodePopup(e, n) {
    const c = n.is_ours ? grid.connections.find((x) => x.bsp_id === n.bsp_id) : null;
    popup(e, h("b", {}, n.name), h("div", { class: "zm-pop-sub" }, n.kind === "power_station" ? `Power station, ${(n.fuel || "").toLowerCase()}` : n.class_label),
      kvRow([["Operator", n.operator], ["Region", n.region_name], ["Voltage", `${n.voltage_kv} kV`], ["Capacity", n.capacity_mw ? `${n0(n.capacity_mw)} MW` : null],
        ["Status", n.status !== "Operational" ? n.status : null], ["Connection point", c ? `${c.connection_point_id}, loss factor ${c.mlf.toFixed(4)}` : null]]),
      n.note ? h("p", { class: "zm-pop-note" }, n.note) : null,
      h("div", { class: "zm-pop-acts" }, btn("Fly down to it", () => { m.closePopup(); descendTo(`grid/${enc(n.node_id)}`, [n.lat, n.lon], null, n.name); }, "primary"),
        btn("Zoom the map in", () => m.flyTo([n.lat, n.lon], Math.min(17, Math.max(m.getZoom() + 2.5, 12)), { duration: 1 }))));
  }
  function linePopup(e, l, B) {
    const ic = l.interconnector_id ? grid.interconnectors.find((x) => x.interconnector_id === l.interconnector_id) : null;
    const into = l.into_bsp ? net.bsps.find((b) => b.bsp_id === l.into_bsp) : null;
    popup(e, h("b", {}, l.name), h("div", { class: "zm-pop-sub" }, `${l.operator}, ${l.class_label.toLowerCase()} ${l.current_type === "DC" ? "HVDC" : "AC"}`),
      kvRow([["Voltage", `${l.kv} kV`], ["Circuits", l.circuits], ["Route", `${n0(l.length_km)} km`], ["Status", l.status],
        ["Interconnector", ic ? `${ic.name} (${ic.interconnector_id}): about ${n0(ic.nominal_from_to_mw)} MW ${ic.region_from} to ${ic.region_to}, ${n0(ic.nominal_to_from_mw)} MW back` : null],
        ["Supplies", into ? `our ${into.name}` : null], ["Ends", `${(B[l.from_node] || {}).name || "-"} and ${(B[l.to_node] || {}).name || "-"}`]]),
      ic ? h("p", { class: "zm-pop-note" }, ic.description) : null);
  }
  function easePopup(e, s) {
    popup(e, h("b", {}, s.line_name), h("div", { class: "zm-pop-sub" }, `${s.operator} easement, section ${s.section_no} (${n1(s.length_km)} km)`),
      kvRow([["Spans needing work", `${n0(s.spans_needing_work)} of ${n0(s.spans)} (${pct(s.need_share)})`], ["Worst clearance", `${n2(s.worst_clearance_m)} m against ${n1(s.required_clearance_m)} m required`],
        ["Surveyed", s.survey_date ? new Date(s.survey_date).toLocaleDateString("en-AU", { day: "numeric", month: "short", year: "numeric" }) : null]]),
      h("p", { class: "zm-pop-note" }, "Easement survey modelled for the demo: transmission companies survey their own easements."));
  }
}

// the layers and an asset's context, loaded ahead (a 3D or LiDAR view calls this once it is built, so zooming out never waits on them)
export function prefetch(kind, id, veg = false) {
  if (!kind || !id) return;
  const go = () => {
    load("grid", "/api/grid/backbone").catch(() => {}); load("net", "/api/grid/network").catch(() => {});
    load(`ctx:${kind}/${id}`, `/api/grid/context/${enc(kind)}/${enc(id)}`).catch(() => {});
    if (veg) load("veg", "/api/grid/vegetation").catch(() => {});
  };
  (window.requestIdleCallback || ((f) => setTimeout(f, 400)))(go);
}

// two addresses that are the same once decoded
function sameHash(a, b) { try { return decodeURIComponent(a) === decodeURIComponent(b); } catch (e) { return a === b; } }

// ---------------------------------------------------------------- the full-screen route: #/zoom/<kind>/<id>[?mode=vegetation]
let SCREEN = null;
export async function zoomScreen(kind, rest) {
  const view = document.getElementById("view");
  SCREEN?.destroy(); SCREEN = null;
  const [id, q] = String(rest || "all").split("?");
  const p = new URLSearchParams(q || "");
  view.innerHTML = "";
  const host = h("div", { class: "zm-screen" });
  view.append(host);
  SCREEN = await mountZoom(host, { kind: kind || "network", id: id || "all", mode: p.get("mode") === "vegetation" ? "vegetation" : "network", level: p.get("level"),
    onClose: () => (history.length > 1 ? history.back() : (location.hash = "#/network/bulk_supply")), onMode: (k) => history.replaceState(null, "", `#/zoom/${kind}/${enc(id)}${k === "vegetation" ? "?mode=vegetation" : ""}`),
    onLeave: () => { SCREEN?.destroy(); SCREEN = null; } });
}

// open the zoom out of an asset from anywhere (drawers, Asset 360, the Network and Vegetation screens)
export function openZoom(kind, id, mode = "network") {
  document.querySelectorAll(".a3-bg, .modal-bg").forEach((x) => x.remove());
  document.getElementById("drawer")?.classList.remove("open");
  location.hash = `#/zoom/${kind}/${enc(id)}${mode === "vegetation" ? "?mode=vegetation" : ""}`;
}

// the national grid as a layer on another map (the hazard map's option): lines by voltage and the interconnectors' names
export async function gridLayer() {
  const grid = await load("grid", "/api/grid/backbone");
  const g = L.layerGroup(), r = L.canvas({ padding: 0.4 });
  for (const l of grid.lines) {
    if (!l.path?.length || l.kv < 220) continue;
    const [, col, w] = kvOf(l.kv), dc = l.current_type === "DC", future = l.status !== "Operational";
    L.polyline(l.path, { renderer: r, color: dc ? "#2b2b2b" : col, weight: w * 0.9, opacity: future ? 0.5 : 0.85, dashArray: dc || future ? "6 5" : null })
      .bindTooltip(`${l.name}${l.interconnector_id ? ` (part of ${(grid.interconnectors.find((i) => i.interconnector_id === l.interconnector_id) || {}).name || l.interconnector_id})` : ""}`, { sticky: true }).addTo(g);
  }
  return g;
}

// The live single line diagram of the Asset 360 window, drawn from the equipment register (not from the drawing): a zone or transmission
// substation's switchyard, left to right (the incoming lines, the HV bus, each transformer bay, the LV buses and bus section, the feeder and
// outgoing breakers, the capacitor bank and station services), or a feeder in trunk order from its breaker. Every symbol is coloured by its
// condition and opens that equipment's own 360 view; the asset in view is ringed.
const NS = "http://www.w3.org/2000/svg";
const COL = { red: "#d2462f", amber: "#c98a1e", green: "#2e9c6a", ink: "#1c2b3a", mute: "#8796a8", hv: "#b23a2a", lv: "#1f5fa8", sub: "#6a4fb0" };
const el = (n, a = {}, ...kids) => {
  const e = document.createElementNS(NS, n);
  for (const [k, v] of Object.entries(a)) if (v !== null && v !== undefined) e.setAttribute(k, v);
  for (const k of kids.flat()) if (k) e.append(k.nodeType ? k : document.createTextNode(String(k)));
  return e;
};
const kvColour = (kv) => (kv >= 66 ? COL.hv : kv >= 30 ? COL.sub : COL.lv);

function symbol(kind, x, y, { status = "green", open = false, label = "", sub = "", vertical = false, id = null, hl = false, onPick } = {}) {
  const s = COL[status] || COL.green, g = el("g", { class: `sld-el ${hl ? "hl" : ""} ${id ? "click" : ""}`, transform: `translate(${x},${y})` });
  if (hl) g.append(el("circle", { r: 19, class: "sld-ring" }));
  if (kind === "cb" || kind === "recloser") {
    g.append(el("rect", { x: -8, y: -8, width: 16, height: 16, rx: 1.5, fill: open ? "#fff" : "#fff", stroke: s, "stroke-width": 2.2 }));
    if (kind === "cb") g.append(el("line", { x1: -8, y1: 8, x2: 8, y2: -8, stroke: s, "stroke-width": 1.6 }));
    else g.append(el("text", { x: 0, y: 4.5, "text-anchor": "middle", class: "sld-r", fill: s }, "R"));
  } else if (kind === "isolator" || kind === "switch" || kind === "nop") {
    const o = open || kind === "nop";
    g.append(el("line", { x1: vertical ? 0 : -12, y1: vertical ? -12 : 0, x2: vertical ? 0 : -5, y2: vertical ? -5 : 0, stroke: s, "stroke-width": 2 }));
    g.append(el("line", { x1: vertical ? 0 : 5, y1: vertical ? 5 : 0, x2: vertical ? 0 : 12, y2: vertical ? 12 : 0, stroke: s, "stroke-width": 2 }));
    g.append(el("line", { x1: vertical ? 0 : -5, y1: vertical ? -5 : 0, x2: vertical ? (o ? 7 : 0) : 5, y2: vertical ? 5 : (o ? -7 : 0), stroke: s, "stroke-width": 2.4,
      "stroke-dasharray": kind === "nop" ? "3 2" : null }));
    g.append(el("circle", { r: 1.8, cx: vertical ? 0 : -5, cy: vertical ? -5 : 0, fill: s }));
  } else if (kind === "fuse") {
    g.append(el("rect", { x: -7, y: -3.5, width: 14, height: 7, fill: "#fff", stroke: s, "stroke-width": 1.8 }), el("line", { x1: -7, y1: 0, x2: 7, y2: 0, stroke: s, "stroke-width": 1 }));
  } else if (kind === "transformer") {
    g.append(el("circle", { cx: -7, r: 11, fill: "none", stroke: s, "stroke-width": 2.2 }), el("circle", { cx: 7, r: 11, fill: "none", stroke: s, "stroke-width": 2.2 }));
  } else if (kind === "capacitor") {
    g.append(el("line", { x1: -10, y1: -3, x2: 10, y2: -3, stroke: s, "stroke-width": 2.4 }), el("path", { d: "M-10 4 Q0 9 10 4", fill: "none", stroke: s, "stroke-width": 2.4 }),
      el("line", { x1: 0, y1: -14, x2: 0, y2: -3, stroke: s, "stroke-width": 1.6 }));
  } else if (kind === "ds") {
    g.append(el("circle", { cx: -4, r: 6, fill: "#fff", stroke: s, "stroke-width": 1.6 }), el("circle", { cx: 4, r: 6, fill: "#fff", stroke: s, "stroke-width": 1.6 }));
  } else if (kind === "station") {
    g.append(el("circle", { cx: 0, cy: -5, r: 6.5, fill: "none", stroke: s, "stroke-width": 1.8 }), el("circle", { cx: 0, cy: 5, r: 6.5, fill: "none", stroke: s, "stroke-width": 1.8 }));
  }
  if (label) g.append(el("text", { x: vertical ? 14 : 0, y: vertical ? 4 : hl ? -24 : -15, "text-anchor": vertical ? "start" : "middle", class: "sld-tag" }, label));   // above the ring
  if (sub) g.append(el("text", { x: vertical ? 14 : 0, y: vertical ? 16 : hl ? 32 : 26, "text-anchor": vertical ? "start" : "middle", class: "sld-sub" }, sub));
  if (id && onPick) {
    g.append(el("title", {}, `${label || id}: open its 360 view`));
    g.addEventListener("click", () => onPick(id));
  }
  return g;
}
const wire = (pts, kv, extra = {}) => el("polyline", { points: pts.map((p) => p.join(",")).join(" "), fill: "none", stroke: kvColour(kv), "stroke-width": extra.w || 2,
  "stroke-dasharray": extra.dash || null, class: "sld-wire" });
const text = (x, y, t, cls = "sld-sub", anchor = "start") => el("text", { x, y, "text-anchor": anchor, class: cls }, t);

// ---------------------------------------------------------------- a zone or transmission substation
export function siteDiagram(d, onPick) {
  const E = d.equipment || [], hl = d.focus, by = (f) => E.filter(f);
  const bayOf = (b) => by((e) => e.bay === b);
  const one = (b, cls) => bayOf(b).find((e) => e.eq_class === cls);
  const ins = [...new Set(E.map((e) => e.bay).filter((b) => /^IN\d$/.test(b || "")))].sort();
  const txs = [...new Set(E.map((e) => e.bay).filter((b) => /^TX\d$/.test(b || "")))].sort();
  const fdr = by((e) => /^F\d+$/.test(e.bay || "") && e.eq_class === "CIRCUIT_BREAKER").sort((a, b) => a.bay.localeCompare(b.bay));
  const outs = by((e) => /^OUT\d+$/.test(e.bay || "") && e.eq_class === "CIRCUIT_BREAKER").sort((a, b) => a.bay.localeCompare(b.bay));
  const right = fdr.length ? fdr : outs;
  const busA = one("BUSA", "BUSBAR"), busB = one("BUSB", "BUSBAR"), bs = one("BS", "CIRCUIT_BREAKER"), hvbt = one("HVBT", "ISOLATOR");
  const cap = one("CAP1", "CAPACITOR_BANK"), capcb = one("CAP1", "CIRCUIT_BREAKER"), stx = by((e) => e.eq_class === "STATION_TRANSFORMER")[0];
  const kvHV = (E.find((e) => /^IN/.test(e.bay || ""))?.rated_kv) || 66, kvLV = busA?.rated_kv || 22;
  const nA = Math.ceil(right.length / 2), rowsA = right.slice(0, nA), rowsB = right.slice(nA);
  const H = Math.max(420, 110 + Math.max(rowsA.length, rowsB.length) * 2 * 46 + 60), W = 1040;
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, class: "sld", role: "img", "aria-label": "Single line diagram" });
  const xIn = 60, xHV = 300, xTx = 470, xLV = 690, xOut = 820;
  const mid = H / 2, yBusTop = 70, yBusBot = H - 60;
  svg.append(text(16, 26, `${d.site?.name || ""}`, "sld-title"), text(16, 44, `${kvHV} kV / ${kvLV} kV, as the register holds it today`, "sld-sub"));
  // incomers
  const yIn = ins.map((_, i) => ins.length === 1 ? mid : yBusTop + 50 + i * (yBusBot - yBusTop - 100) / Math.max(1, ins.length - 1));
  ins.forEach((b, i) => {
    const y = yIn[i], qs = one(b, "ISOLATOR"), cb = one(b, "CIRCUIT_BREAKER");
    svg.append(wire([[xIn - 40, y], [xHV, y]], kvHV), el("path", { d: `M${xIn - 40} ${y} l10 -6 v12 z`, fill: kvColour(kvHV) }));
    svg.append(text(xIn - 40, y - 12, `From ${(qs?.name || "").match(/\(([^)]+)\)/)?.[1] || `incomer ${i + 1}`}`, "sld-sub"));
    if (qs) svg.append(symbol("isolator", xIn + 60, y, { status: qs.status, label: qs.designation, id: qs.equipment_id, hl: hl === qs.equipment_id, onPick }));
    if (cb) svg.append(symbol("cb", xIn + 150, y, { status: cb.status, label: cb.designation, id: cb.equipment_id, hl: hl === cb.equipment_id, onPick }));
  });
  // the HV bus, split by the bus tie where there is one
  if (hvbt) {
    svg.append(wire([[xHV, yBusTop], [xHV, mid - 18]], kvHV, { w: 5 }), wire([[xHV, mid + 18], [xHV, yBusBot]], kvHV, { w: 5 }));
    svg.append(symbol("isolator", xHV, mid, { status: hvbt.status, open: hvbt.normally_open, vertical: true, label: hvbt.designation, sub: hvbt.normally_open ? "normally open" : "",
      id: hvbt.equipment_id, hl: hl === hvbt.equipment_id, onPick }));
  } else svg.append(wire([[xHV, yBusTop], [xHV, yBusBot]], kvHV, { w: 5 }));
  svg.append(text(xHV + 8, yBusTop - 6, `${kvHV} kV bus`, "sld-sub"));
  // transformer bays
  const yTx = txs.map((_, i) => txs.length === 1 ? mid : yBusTop + 40 + i * (yBusBot - yBusTop - 80) / Math.max(1, txs.length - 1));
  const lvBusOf = (i) => (txs.length > 1 && i === txs.length - 1 && busB ? "B" : "A");
  txs.forEach((b, i) => {
    const y = yTx[i], hv = one(b, "CIRCUIT_BREAKER") && bayOf(b).filter((e) => e.eq_class === "CIRCUIT_BREAKER").sort((p, q) => (q.rated_kv || 0) - (p.rated_kv || 0));
    const t = one(b, "TRANSFORMER"), hvcb = hv?.[0], lvcb = hv?.[1];
    const yL = lvBusOf(i) === "A" ? Math.min(y, mid - 30) : Math.max(y, mid + 30);
    svg.append(wire([[xHV, y], [xTx - 22, y]], kvHV), wire([[xTx + 22, y], [xTx + 90, y], [xTx + 90, yL], [xLV, yL]], kvLV));
    if (hvcb) svg.append(symbol("cb", xHV + 80, y, { status: hvcb.status, label: hvcb.designation, id: hvcb.equipment_id, hl: hl === hvcb.equipment_id, onPick }));
    if (t) svg.append(symbol("transformer", xTx, y, { status: t.status, label: t.designation, sub: t.name.replace(/^T\d+\s*/, "").replace(/power transformer/i, "").trim(),
      id: t.equipment_id, hl: hl === t.equipment_id, onPick }));
    if (lvcb) svg.append(symbol("cb", xTx + 150, yL, { status: lvcb.status, label: lvcb.designation, id: lvcb.equipment_id, hl: hl === lvcb.equipment_id, onPick }));
  });
  // LV buses A and B with the bus section between
  const yA0 = yBusTop, yA1 = busB ? mid - 22 : yBusBot, yB0 = mid + 22, yB1 = yBusBot;
  const busG = (bus, y0, y1, name, below = false) => {   // the name at the top of bus A and the foot of bus B, clear of the bus section
    const g = el("g", { class: `sld-bus ${bus && hl === bus.equipment_id ? "hl" : ""} ${bus ? "click" : ""}` }, wire([[xLV, y0], [xLV, y1]], kvLV, { w: 6 }));
    g.append(text(xLV + 8, below ? y1 + 16 : y0 - 6, name, "sld-sub"));
    if (bus) { g.append(el("title", {}, `${bus.designation || name}: open its 360 view`)); g.addEventListener("click", () => onPick(bus.equipment_id)); }
    return g;
  };
  svg.append(busG(busA, yA0, yA1, busA?.designation || `${kvLV} kV bus A`));
  if (busB) {
    svg.append(busG(busB, yB0, yB1, busB.designation || `${kvLV} kV bus B`, true));
    if (bs) svg.append(symbol("cb", xLV, mid, { status: bs.status, open: false, label: bs.designation, sub: "bus section", vertical: true, id: bs.equipment_id, hl: hl === bs.equipment_id, onPick }));
  }
  // feeder (or outgoing) breakers on each bus
  const place = (rows, y0, y1) => rows.forEach((f, k) => {
    const y = y0 + 30 + k * Math.max(40, (y1 - y0 - 50) / Math.max(1, rows.length - 1 || 1));
    const to = f.feeder_id || (f.name.match(/to (ZS-[A-Z]{3})/) || [])[1] || "";
    svg.append(wire([[xLV, y], [W - 80, y]], kvLV), el("path", { d: `M${W - 80} ${y} l-10 -6 v12 z`, fill: kvColour(kvLV) }));
    svg.append(symbol("cb", xOut, y, { status: f.status, label: f.designation, id: f.equipment_id, hl: hl === f.equipment_id, onPick }));
    svg.append(text(xOut + 26, y - 6, to ? (f.feeder_id ? `Feeder ${to}` : `To ${to}`) : "", "sld-sub"));
  });
  place(rowsA, yA0, yA1);
  place(busB ? rowsB : rowsB, busB ? yB0 : yA0 + (yA1 - yA0) / 2, busB ? yB1 : yA1);
  // capacitor bank on bus B, station services off bus A
  if (cap || capcb) {
    const y = yB1 - 14, x = xLV - 70;
    svg.append(wire([[xLV, y], [x, y], [x, y + 18]], kvLV));
    if (capcb) svg.append(symbol("cb", x + 34, y, { status: capcb.status, label: capcb.designation, id: capcb.equipment_id, hl: hl === capcb.equipment_id, onPick }));
    if (cap) svg.append(symbol("capacitor", x, y + 34, { status: cap.status, label: "", sub: cap.designation || "Capacitor bank", id: cap.equipment_id, hl: hl === cap.equipment_id, onPick }));
  }
  if (stx) {   // station services hang off bus A below the transformer's connection, above the bus section
    const y = (busB ? yA1 : yA0 + (yA1 - yA0) * 0.75) - 34, x = xLV - 62;
    svg.append(wire([[xLV, y], [x, y], [x, y + 10]], kvLV));
    svg.append(symbol("station", x, y + 24, { status: stx.status, sub: stx.designation || "Station transformer", id: stx.equipment_id, hl: hl === stx.equipment_id, onPick }));
  }
  legend(svg, W, H);
  return svg;
}

// ---------------------------------------------------------------- a feeder, from its breaker along the trunk
export function feederDiagram(d, onPick) {
  const dev = (d.devices || []).filter((x) => ["CIRCUIT_BREAKER", "RECLOSER", "GAS_SWITCH", "NOP", "SWER_ISOLATOR"].includes(x.eq_class));
  const fuses = (d.devices || []).filter((x) => x.eq_class === "FUSE");
  const W = Math.max(900, 160 + dev.length * 110), H = 300, y = 140, hl = d.focus;
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, class: "sld", role: "img", "aria-label": "Feeder single line diagram" });
  svg.append(text(16, 26, `Feeder ${d.feeder_id}`, "sld-title"), text(16, 44, `From ${d.site?.name || "the zone substation"}, in trunk order as the network model traces it`, "sld-sub"));
  svg.append(el("line", { x1: 40, y1: y - 40, x2: 40, y2: y + 40, stroke: COL.lv, "stroke-width": 6 }), text(48, y - 46, "Zone bus", "sld-sub"));
  svg.append(wire([[40, y], [W - 40, y]], 11));
  const step = (W - 140) / Math.max(1, dev.length);
  const kind = { CIRCUIT_BREAKER: "cb", RECLOSER: "recloser", GAS_SWITCH: "switch", NOP: "nop", SWER_ISOLATOR: "isolator" };
  dev.forEach((x, i) => {
    const cx = 90 + i * step + step / 2;
    svg.append(symbol(kind[x.eq_class] || "switch", cx, y, { status: x.status_hint || "green", open: x.normally_open, label: x.designation || x.device_id.split("-").pop(),
      sub: x.customers_downstream != null && !x.normally_open ? `${Number(x.customers_downstream).toLocaleString("en-AU")} behind` : x.normally_open ? "normally open" : "",
      id: x.device_id, hl: hl === x.device_id, onPick }));
  });
  // fused spurs, counted between the trunk devices
  if (fuses.length) {
    const g = el("g", { class: "sld-spurs" });
    const per = Math.max(1, Math.round(fuses.length / Math.max(1, dev.length)));
    dev.forEach((_, i) => {
      const cx = 90 + i * step + step * 0.95;
      g.append(wire([[cx, y], [cx, y + 46]], 11, { dash: "4 3" }), symbol("fuse", cx, y + 56, { status: "green" }), text(cx + 10, y + 78, `${per} fused spur${per === 1 ? "" : "s"}`, "sld-tiny"));
    });
    svg.append(g);
  }
  svg.append(text(16, 60, `${Number(d.ds_count || 0).toLocaleString("en-AU")} distribution substations along the feeder; fused spurs are counted between the trunk devices.`, "sld-sub"));
  legend(svg, W, H);
  return svg;
}

function legend(svg, W, H) {
  const g = el("g", { transform: `translate(${W - 300},${H - 22})`, class: "sld-legend" });
  [["green", "Normal"], ["amber", "Watch: open defect or finding"], ["red", "Act: priority finding"]].forEach(([s, t], i) => {
    g.append(el("rect", { x: i * 92 - (i ? 0 : 0), y: -8, width: 10, height: 10, fill: COL[s], rx: 2 }), el("text", { x: i * 92 + 14, y: 1, class: "sld-tiny" }, i === 1 ? "Watch" : t));
  });
  svg.append(g);
}

// ---------------------------------------------------------------- a piece of plant: its bay, from what feeds it to what it feeds
const KIND = { CIRCUIT_BREAKER: "cb", ISOLATOR: "isolator", TRANSFORMER: "transformer", CAPACITOR_BANK: "capacitor", STATION_TRANSFORMER: "station",
  RECLOSER: "recloser", GAS_SWITCH: "switch", NOP: "nop", FUSE: "fuse", SWER_ISOLATOR: "isolator" };
export function bayDiagram(b, focus, onPick) {
  if (!b) return null;
  if (b.type === "star") return busStar(b, focus, onPick);
  if (b.type === "group") return plantGroup(b, focus, onPick);
  const nodes = b.nodes || [], W = 900, H = 190, y = 100, x0 = 150, x1 = b.to ? W - 150 : W - 90;
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, class: "sld bay", role: "img", "aria-label": "Bay diagram" });
  const xs = nodes.map((_, i) => (nodes.length === 1 ? (x0 + x1) / 2 : x0 + ((x1 - x0) * i) / (nodes.length - 1)));
  const tx = nodes.findIndex((n) => n.eq_class === "TRANSFORMER");
  const kvAt = (x) => (tx >= 0 ? (x <= xs[tx] ? Math.max(...nodes.map((n) => n.rated_kv || 0)) : Math.min(...nodes.filter((n) => n.rated_kv).map((n) => n.rated_kv))) : nodes[0]?.rated_kv || 11);
  const left = b.frm?.kind === "bus" ? 70 : 30, right = b.to ? (b.to.kind === "bus" ? W - 70 : W - 30) : xs[xs.length - 1];
  const pts = [left, ...xs, right];
  for (let i = 0; i + 1 < pts.length; i++) svg.append(wire([[pts[i], y], [pts[i + 1], y]], kvAt((pts[i] + pts[i + 1]) / 2), { w: 2.4 }));
  const endG = (en, x, side) => {
    if (!en) return;
    const g = el("g", { class: en.equipment_id ? "sld-bus click" : "sld-bus" });
    if (en.kind === "bus") g.append(el("line", { x1: x, y1: y - 46, x2: x, y2: y + 46, stroke: kvColour(kvAt(side === "l" ? x0 : x1)), "stroke-width": 7 }));
    else g.append(el("path", { d: side === "l" ? `M${x} ${y} l12 -7 v14 z` : `M${x} ${y} l-12 -7 v14 z`, fill: kvColour(kvAt(side === "l" ? x0 : x1)) }));
    g.append(text(side === "l" ? x - 8 : x + 8, y - 54, en.label, "sld-sub", side === "l" ? "start" : "end"));
    if (en.equipment_id) { g.append(el("title", {}, `${en.label}: open its 360 view`)); g.addEventListener("click", () => onPick(en.equipment_id)); }
    svg.append(g);
  };
  endG(b.frm, left, "l"); endG(b.to, right, "r");
  nodes.forEach((n, i) => svg.append(symbol(KIND[n.eq_class] || "cb", xs[i], y, { status: n.status, open: n.normally_open, label: n.designation || n.eq_class_label,
    sub: n.equipment_id === focus ? "this asset" : n.eq_class_label, id: n.equipment_id === focus ? null : n.equipment_id, hl: n.equipment_id === focus, onPick })));
  return svg;
}
function busStar(b, focus, onPick) {
  const nodes = b.nodes || [], W = 900, H = Math.max(170, 70 + nodes.length * 46), xb = 220;
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, class: "sld bay", role: "img", "aria-label": "Busbar and the breakers on it" });
  const kv = nodes[0]?.rated_kv || 22;
  svg.append(el("line", { x1: xb, y1: 30, x2: xb, y2: H - 20, stroke: kvColour(kv), "stroke-width": 8, class: "sld-hlbus" }), text(xb - 12, 24, `${b.bus.label} (this asset)`, "sld-tag", "end"));
  nodes.forEach((n, i) => {
    const y = 55 + i * 46;
    svg.append(wire([[xb, y], [W - 120, y]], n.rated_kv || kv));
    svg.append(symbol(KIND[n.eq_class] || "cb", 340, y, { status: n.status, label: n.designation || "", id: n.equipment_id, onPick }), text(380, y + 4, n.name, "sld-sub"));
  });
  return svg;
}
function plantGroup(b, focus, onPick) {
  const nodes = b.nodes || [], W = 900, H = 160, step = W / Math.max(1, nodes.length);
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, class: "sld bay", role: "img", "aria-label": "Station services" });
  nodes.forEach((n, i) => {
    const x = step * i + step / 2;
    svg.append(symbol(KIND[n.eq_class] || "station", x, 70, { status: n.status, label: n.designation || "", sub: n.eq_class_label, id: n.equipment_id === focus ? null : n.equipment_id,
      hl: n.equipment_id === focus, onPick }));
  });
  return svg;
}

// ---------------------------------------------------------------- a piece of plant's components, around it
// Where each component sits on the map, by the end of its equipment id: on a transformer the oil and gas protection across the top, the
// tap changer and protection to the left, the bushings and radiators to the right, temperatures and fans below.
const TWIN = { "BSH-HV": "HV bushings", "BSH-LV": "LV bushings", FAN1: "Cooling fan 1", FAN2: "Cooling fan 2", OTI: "Top oil temperature",
  WTI: "Winding temperature", "87T": "Differential relay", DGA: "Online gas monitor" };
const LAYOUT = {
  TRANSFORMER: { top: ["BRTH", "CONS", "OLI", "BUCH", "PRD"], left: ["OLTC", "87T", "DGA"], right: ["BSH-HV", "BSH-LV", "RAD"], bottom: ["OTI", "WTI", "FAN1", "FAN2"] },
  CIRCUIT_BREAKER: { left: ["REL"], right: ["CT"], bottom: ["MECH"] },
  RECLOSER: { left: ["CTRL", "BATT"], right: ["CT", "SA"] },
  CAPACITOR_BANK: { left: ["REL"], right: ["CANS"] },
  GAS_SWITCH: { bottom: ["ACT"] },
};
const SLOTS = { top: [[45, 22], [205, 22], [365, 22], [525, 22], [685, 22]], left: [[12, 104], [12, 162], [12, 220]],
  right: [[738, 104], [738, 162], [738, 220]], bottom: [[125, 292], [285, 292], [445, 292], [605, 292]] };
export const componentLabel = (k) => TWIN[k.equipment_id.split("-").slice(-2).join("-")] || TWIN[k.equipment_id.split("-").pop()] || k.eq_class_label;
// an asset's name to show: a component by what it is on its parent ("HV bushings", "Cooling fan 1"; the register's component names repeat
// and start in lower case), anything else by its register name with a capital first letter
const cap = (t) => (t ? t[0].toUpperCase() + t.slice(1) : t);
export const assetName = (e) => cap(e?.parent_id ? componentLabel(e) : e?.name);
export function componentDiagram(parent, kids, onPick, focus = null) {
  if (!kids?.length) return null;
  const W = 900, H = 340, BW = 150, BH = 34, body = [330, 110, 570, 250];
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, class: "sld comp", role: "img", "aria-label": "Components" });
  svg.append(el("rect", { x: body[0], y: body[1], width: body[2] - body[0], height: body[3] - body[1], rx: 10, class: "cmp-body" }),
    text((body[0] + body[2]) / 2, (body[1] + body[3]) / 2 - 6, parent.designation || parent.name, "sld-title", "middle"),
    text((body[0] + body[2]) / 2, (body[1] + body[3]) / 2 + 14, `${parent.eq_class_label}, this asset`, "sld-sub", "middle"));
  const lay = LAYOUT[parent.eq_class] || {}, free = { top: [...SLOTS.top], left: [...SLOTS.left], right: [...SLOTS.right], bottom: [...SLOTS.bottom] };
  const placed = new Map();
  for (const [side, keys] of Object.entries(lay)) {
    keys.forEach((key) => { const k = kids.find((c) => c.equipment_id.endsWith(`-${key}`)); if (k && free[side].length) placed.set(k, [side, free[side].shift()]); });
  }
  for (const k of kids) if (!placed.has(k)) { const side = ["right", "bottom", "left", "top"].find((s) => free[s].length); if (side) placed.set(k, [side, free[side].shift()]); }
  for (const [k, [side, [x, y]]] of placed) {
    const cx = x + BW / 2, cy = y + BH / 2;   // a leader from the box to the body's nearest edge
    const ex = Math.min(Math.max(cx, body[0]), body[2]), ey = Math.min(Math.max(cy, body[1]), body[3]);
    const lx = side === "left" ? x + BW : side === "right" ? x : cx, ly = side === "top" ? y + BH : side === "bottom" ? y : cy;
    svg.append(el("line", { x1: lx, y1: ly, x2: side === "left" || side === "right" ? (side === "left" ? body[0] : body[2]) : ex, y2: side === "top" || side === "bottom" ? (side === "top" ? body[1] : body[3]) : ey, class: "cmp-lead" }));
    const g = el("g", { class: `cmp click${k.equipment_id === focus ? " hl" : ""}`, transform: `translate(${x},${y})` });   // ringed: the one come up from
    g.append(el("rect", { width: BW, height: BH, rx: 7, class: `cmp-box ${k.status || "green"}` }), el("circle", { cx: 12, cy: BH / 2, r: 4.5, class: `cmp-dot ${k.status || "green"}` }),
      el("text", { x: 22, y: BH / 2 + 4, class: "cmp-text" }, componentLabel(k)), el("title", {}, `${componentLabel(k)}: open its details`));
    g.addEventListener("click", () => onPick(k.equipment_id));
    svg.append(g);
  }
  return svg;
}

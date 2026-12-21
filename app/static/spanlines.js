// Lines on the maps that are easy to read and easy to pick.
// - The vegetation spans: one canvas for all 20,000 of them (they draw quickly), every tier at one width, each span blending into its
//   neighbours' colours over the ends of its length, so a feeder reads as one line whose colour changes gently from span to span rather
//   than a row of hard-edged dashes; the middle of each span keeps its own colour, so its tier still reads.
// - Picking: a click or a hover takes the nearest line within a few pixels of the pointer (no need to land on a thin line exactly), and
//   the line under the pointer thickens, so it is clear which one a click will take.
// - The SVG lines (the transmission easements, the network's circuits and feeders) get the same blend where they are coloured section by
//   section, and an invisible wider line over each that takes the pointer.
const L = window.L;

// ---------------------------------------------------------------- colour: blends in OKLab (even to the eye), as #rrggbb
const lin = (c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
const srgb = (c) => (c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055);
const LAB = new Map();
function lab(hex) {
  if (LAB.has(hex)) return LAB.get(hex);
  const n = parseInt(hex.slice(1), 16), r = lin(((n >> 16) & 255) / 255), g = lin(((n >> 8) & 255) / 255), b = lin((n & 255) / 255);
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b), m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b),
    s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  const v = [0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s, 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s, 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s];
  LAB.set(hex, v);
  return v;
}
function hex([Lk, a, b]) {
  const l = (Lk + 0.3963377774 * a + 0.2158037573 * b) ** 3, m = (Lk - 0.1055613458 * a - 0.0638541728 * b) ** 3, s = (Lk - 0.0894841775 * a - 1.291485548 * b) ** 3;
  return "#" + [4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s, -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s]
    .map((c) => Math.round(Math.max(0, Math.min(1, srgb(c))) * 255).toString(16).padStart(2, "0")).join("");
}
const mix = (p, q, t) => [p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t, p[2] + (q[2] - p[2]) * t];

// The colour stops along each line, start to end. lines: [{ a: [lat, lon], b: [lat, lon], colour: "#rrggbb", group }]. At a point two or more
// lines of one group share (a pole between two spans, the join of two easement sections), each line ends in the mean of their colours;
// at a line's free end, in its own. Each line blends from that over the first and last `f` of its length, its own colour between.
// Returns, per line, its stops (null when both of its ends are its own colour). f 0.2: a soft join, each span still its own colour along
// most of its length.
export function blends(lines, f = 0.2) {
  const at = new Map(), key = (p, g) => `${p[0]},${p[1]}|${g ?? ""}`;
  for (const ln of lines) for (const p of [ln.a, ln.b]) { const k = key(p, ln.group); const v = at.get(k) || []; v.push(lab(ln.colour)); at.set(k, v); }
  const end = (p, g) => { const v = at.get(key(p, g)); return v.length < 2 ? null : v.reduce((s, c) => [s[0] + c[0] / v.length, s[1] + c[1] / v.length, s[2] + c[2] / v.length], [0, 0, 0]); };
  return lines.map((ln) => {
    const own = lab(ln.colour), e0 = end(ln.a, ln.group), e1 = end(ln.b, ln.group);
    if (!e0 && !e1) return null;
    const s0 = e0 || own, s1 = e1 || own, h0 = hex(s0), h1 = hex(s1);
    if (h0 === hex(own) && h1 === hex(own)) return null;   // its neighbours are its own colour: nothing to blend
    return [[0, h0], [f * 0.5, hex(mix(s0, own, 0.5))], [f, ln.colour], [1 - f, ln.colour], [1 - f * 0.5, hex(mix(s1, own, 0.5))], [1, h1]];
  });
}

// ---------------------------------------------------------------- the canvas: gradient strokes, the nearest line picked, the picked one thicker
const near = (l, p) => {
  let d = Infinity;
  for (const part of l._parts) for (let j = 1; j < part.length; j++) d = Math.min(d, L.LineUtil.pointToSegmentDistance(p, part[j - 1], part[j]));
  return d;
};
export const SpanCanvas = L.Canvas.extend({
  options: { tolerance: 9, padding: 0.4 },   // tolerance: how far off a line (px, beyond its half width) a click or a hover still takes it
  // a line with options.grad is stroked with that gradient, start to end (lines a few pixels long on the screen keep their own colour)
  _fillStroke(ctx, layer) {
    const g = layer.options.grad, r = layer._rings && layer._rings[0];
    if (g && r && r.length > 1) {
      const a = r[0], b = r[r.length - 1];
      if (Math.abs(b.x - a.x) + Math.abs(b.y - a.y) > 8) {
        const lg = ctx.createLinearGradient(a.x, a.y, b.x, b.y);
        for (const [o, c] of g) lg.addColorStop(o, c);
        const own = layer.options.color;
        layer.options.color = lg;
        L.Canvas.prototype._fillStroke.call(this, ctx, layer);
        layer.options.color = own;
        return;
      }
    }
    L.Canvas.prototype._fillStroke.call(this, ctx, layer);
  },
  _nearest(p) {
    let best = null, bd = Infinity;
    for (let o = this._drawFirst; o; o = o.next) {
      const l = o.layer;
      if (!l.options.interactive || !l._containsPoint(p)) continue;
      const d = near(l, p);
      if (d <= bd) { bd = d; best = l; }
    }
    return best;
  },
  _onClick(e) {
    const l = this._nearest(this._map.mouseEventToLayerPoint(e));
    const ok = l && !((e.type === "click" || e.type === "preclick") && this._map._draggableMoved(l));
    this._fireEvent(ok ? [l] : false, e);
  },
  _handleMouseHover(e, point) {
    if (this._mouseHoverThrottled) return;
    const l = this._nearest(point);
    if (l !== this._hoveredLayer) {
      this._handleMouseOut(e);
      if (l) { L.DomUtil.addClass(this._container, "leaflet-interactive"); this._fireEvent([l], e, "mouseover"); this._hoveredLayer = l; }
    }
    this._fireEvent(this._hoveredLayer ? [this._hoveredLayer] : false, e);
    this._mouseHoverThrottled = true;
    setTimeout(() => { this._mouseHoverThrottled = false; }, 32);
  },
});
export const spanCanvas = (opt) => new SpanCanvas(opt);

// the line under the pointer thickens (and comes to the front) while the pointer is on it
export function hoverWide(line, by = 2.6) {
  return line.on("mouseover", () => { const w = line.options.weight; line._restW = w; line.setStyle({ weight: w + by }); line.bringToFront(); })
    .on("mouseout", () => { if (line._restW != null) line.setStyle({ weight: line._restW }); line._restW = null; });
}

// ---------------------------------------------------------------- SVG lines: a gradient along the line, and a wider invisible line to pick
const NS = "http://www.w3.org/2000/svg";
let gid = 0;
// a polyline (SVG renderer) stroked with a gradient along it, start to end: the gradient sits in the renderer's own defs, in its user
// space (the map's layer points), and follows the line as the map moves and zooms
export function gradLine(path, stops, opt) {
  if (!stops) return L.polyline(path, opt);
  const id = `zgr${++gid}`, line = L.polyline(path, { ...opt, color: `url(#${id})` });
  const g = document.createElementNS(NS, "linearGradient");
  g.id = id; g.setAttribute("gradientUnits", "userSpaceOnUse");
  for (const [o, c] of stops) { const st = document.createElementNS(NS, "stop"); st.setAttribute("offset", String(o)); st.setAttribute("stop-color", c); g.append(st); }
  const place = () => {
    const r = line._rings && line._rings[0];
    if (!r || r.length < 2) return;
    const a = r[0], b = r[r.length - 1];
    g.setAttribute("x1", a.x); g.setAttribute("y1", a.y); g.setAttribute("x2", b.x); g.setAttribute("y2", b.y);
  };
  line.on("add", () => {
    const svg = line._renderer && line._renderer._container;
    if (!svg) return;
    let defs = svg.querySelector(":scope > defs");
    if (!defs) { defs = document.createElementNS(NS, "defs"); svg.insertBefore(defs, svg.firstChild); }
    defs.append(g); place();
  });
  line.on("remove", () => g.remove());
  const up = line._updatePath;
  line._updatePath = function () { up.call(this); place(); };
  return line;
}
// an invisible line over a thin one that takes the pointer for it, w px wide (an SVG stroke at no opacity is still a stroke to the pointer)
export const hitLine = (path, renderer, w = 14) => L.polyline(path, { renderer, color: "#000", weight: w, opacity: 0, lineCap: "round", lineJoin: "round" });
export const hitGeo = (geo, renderer, w = 14) => L.geoJSON(geo, { renderer, style: { color: "#000", weight: w, opacity: 0, lineCap: "round", lineJoin: "round" } });

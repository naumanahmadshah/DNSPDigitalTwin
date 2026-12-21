// Asset 360: the engineering view of any equipment or site, in one window. The header says what it is and where it sits, with the few
// things an experienced engineer would point out first; everything else waits behind its button (the diagram, the source drawing, details,
// condition, work and faults, safety, pictures, documents, the site, finance and risk, protection, a job package and the sources; the
// asset's summary is in its drawer, beside Asset 360),
// one panel open at a time. Every component on the diagram or the drawing opens its own 360 view in the same window, with a way back.
import { api, post, h, n0, n1, money, pct, chart, chartBox, axis, mapIn, toast, loading } from "./ui.js";
import { siteDiagram, feederDiagram, bayDiagram, componentDiagram, componentLabel, assetName } from "./sld.js";
import { showBehind, A360_BEHIND } from "./behind.js";

const enc = encodeURIComponent;
const fileUrl = (p) => `/api/file?path=${enc(p)}`;
const D = (s) => (s ? new Date(s).toLocaleDateString("en-AU", { day: "numeric", month: "short", year: "numeric" }) : "-");
const METHOD = { key: ["Key", "Matched on an id both systems hold"], rule: ["Rule", "Matched by a pattern in the text (site and designation)"],
  agent: ["Agent", "Linked by the fusion agent (Foundation Model)"], manual: ["Reviewer", "Linked or confirmed by a reviewer"] };
const badge = (m, conf) => { const [l, t] = METHOD[m] || [m || "", ""]; return m ? h("span", { class: `a3-link ${m}`, title: `${t}${conf != null ? `, confidence ${Math.round(conf * 100)}%` : ""}` }, l) : null; };
const dot = (s) => h("i", { class: `a3-dot ${s || "green"}` });
// who decided, as the screen says it: a link the AI made on demand is recorded as "<endpoint> for <person>" (the endpoint stays in the
// record); on screen it is the AI, never the model
const byWhom = (s) => { const m = /^databricks-[\w.-]+(?: for (.+))?$/.exec(s || ""); return m ? `the AI${m[1] ? ` for ${m[1]}` : ""}` : s || ""; };
// replaceChildren turns null into the text "null": the parts a panel leaves out are dropped first
const fill = (el, ...kids) => el.replaceChildren(...kids.flat().filter((k) => k !== null && k !== undefined && k !== false));

let W = null;   // the open window: { bg, body, stack, id, sum }

export async function openAsset360(id, panel = null, from = null) {
  if (W && !W.bg.isConnected) { document.removeEventListener("keydown", esc); W = null; }   // taken down from outside (a move to the zoom out): start afresh
  if (!W) {
    const body = h("div", { class: "a3-body" });
    const bg = h("div", { class: "a3-bg", onclick: (e) => { if (e.target === bg) close(); } }, h("div", { class: "a3", role: "dialog", "aria-label": "Asset 360" }, body));
    document.body.append(bg);
    W = { bg, body, stack: [] };
    document.addEventListener("keydown", esc);
  }
  if (W.id && W.id !== id) W.stack.push(W.id);
  W.from = from;
  await show(id, panel);
}
function esc(e) { if (e.key === "Escape" && W && !document.querySelector(".a3-viewer")) close(); }
function close() { W?.bg.remove(); W = null; document.removeEventListener("keydown", esc); }
function back() { const prev = W.stack.pop(); if (prev) { W.id = null; W.from = null; show(prev); } }

async function show(id, panel = null) {
  W.id = id;
  fill(W.body, h("div", { class: "a3-wait" }, loading("Gathering the asset's records from every system")));
  let s;
  try { s = await api(`/api/a360/${enc(id)}`); } catch (e) {
    fill(W.body, head(null, id), h("p", { class: "a3-empty" }, e.status === 404 ? "This asset is not in the engineering register (the switchyard plant, its components, the feeder devices and the distribution substations are)."
      : e.status === 409 ? e.message : "The asset's records could not be loaded. Please try again."));
    return;
  }
  W.sum = s;
  const bar = h("div", { class: "a3-bar", role: "tablist" });
  const pane = h("div", { class: "a3-pane" });
  const open = async (key) => {
    bar.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.k === key));
    fill(pane, h("div", { class: "a3-wait small" }, "Loading."));
    try { await (PANEL[key] || (() => {}))(pane, s); } catch (e) { fill(pane, h("p", { class: "a3-empty" }, e.status === 409 ? e.message : `This panel could not be loaded: ${e.message}`)); }
  };
  for (const p of s.panels.filter((x) => x.available)) {
    bar.append(h("button", { type: "button", class: `a3-btn ${p.key === "job" ? "ai" : ""}`, "data-k": p.key, role: "tab", onclick: () => open(p.key) },
      p.label, p.count ? h("span", { class: "a3-n" }, n0(p.count)) : null));
  }
  fill(W.body, head(s, id), insightStrip(s), bar, pane);
  open(panel || s.default_panel || "diagram");
}

function head(s, id) {
  const e = s?.equipment || { name: id }, site = s?.site;
  const crumbs = s ? [site && site.site_id !== e.equipment_id ? [site.site_id, site.name] : null, ...(s.chain || []).map((c) => [c.equipment_id, assetName(c)])].filter(Boolean) : [];
  // a breadcrumb goes up the hierarchy; the step below it on the way down (or this asset) is ringed on the diagram it opens
  const path = [...crumbs.map(([cid]) => cid), id];
  return h("div", { class: "a3-head" },
    W.stack.length ? h("button", { class: "a3-back", type: "button", title: "Back", onclick: back }, "‹") : null,
    h("div", { class: "a3-t" },
      h("div", { class: "a3-crumbs" }, h("span", { class: "a3-kind" }, "Asset 360"),
        crumbs.flatMap(([cid, n], i) => [h("a", { href: "#", onclick: (ev) => { ev.preventDefault(); openAsset360(cid, null, path[i + 1]); } }, n), h("span", {}, "›")])),
      h("h2", {}, s ? dot(s.status) : null, assetName(e) || id),
      // the class unless the heading already says it; the maker once ("MR OILTAP V", not "MR MR OILTAP V")
      s ? h("div", { class: "a3-sub" }, [e.eq_class_label !== assetName(e) ? e.eq_class_label : null, e.designation && `designation ${e.designation}`, e.bay_label,
        e.site_name && e.site_id !== e.equipment_id ? e.site_name : null,
        e.model && e.manufacturer && e.model.startsWith(e.manufacturer) ? e.model : [e.manufacturer, e.model].filter(Boolean).join(" "), e.install_year && `installed ${e.install_year}`].filter(Boolean).join(" · ")) : null),
    s ? h("button", { class: "a3-genie", type: "button", title: "Zoom out from here to see how it connects into the network, up to the national grid",
      onclick: () => import("./zoom.js").then((m) => m.openZoom("any", e.feeder_id && !s.site?.site_id?.startsWith("TS-") ? e.feeder_id : (site?.site_id || e.equipment_id))) }, "Where it connects") : null,
    h("button", { class: "a3-genie", type: "button", title: "Ask Genie about the engineering records of every asset", onclick: async () => {
      const m = await api("/api/meta").catch(() => ({}));
      if (m.genie_engineering) window.open(m.genie_engineering, "_blank"); else toast("The engineering Genie space is not ready yet.");
    } }, "Ask Genie"),
    h("button", { class: "behind-q a3-q", type: "button", title: "Behind the scenes: how this view is built", onclick: (ev) => { ev.stopPropagation(); showBehind(ev.currentTarget, A360_BEHIND); } }, "?"),
    h("button", { class: "a3-x", type: "button", title: "Close", onclick: close }, "×"));
}

function insightStrip(s) {
  const ins = s.insights || [];
  if (!ins.length) return h("div", { class: "a3-ins none" }, "Nothing on record needs attention.");
  const more = ins.length > 3;
  const box = h("div", { class: "a3-ins" }, ins.slice(0, 3).map((i) => h("div", { class: `a3-i lv-${i.level}` }, dot(i.level === "info" ? "blue" : i.level), h("span", {}, i.text))));
  if (more) {
    const rest = ins.slice(3).map((i) => h("div", { class: `a3-i lv-${i.level} extra` }, dot(i.level === "info" ? "blue" : i.level), h("span", {}, i.text)));
    const b = h("button", { class: "a3-more", type: "button", onclick: () => { rest.forEach((r) => box.insertBefore(r, b)); b.remove(); } }, `${ins.length - 3} more`);
    box.append(b);
  }
  return box;
}

// ---------------------------------------------------------------- panels
const recs = (id, types) => api(`/api/a360/${enc(id)}/records?types=${types.join(",")}`).then((r) => r.records);
const sec = (t, ...b) => h("div", { class: "a3-sec" }, h("h4", {}, t), ...b);
const kv = (rows) => h("div", { class: "kv" }, rows.filter(([, v]) => v !== null && v !== undefined && v !== "").flatMap(([k, v]) => [h("div", { class: "k" }, k), h("div", {}, v)]));
const tbl = (cols, rows, onRow) => {
  const t = h("table", { class: "t a3-t" }, h("thead", {}, h("tr", {}, cols.map((c) => h("th", { class: c.r ? "r" : "" }, c.l)))));
  const tb = h("tbody");
  rows.forEach((r) => { const tr = h("tr", { class: onRow ? "click" : "" }, cols.map((c) => h("td", { class: c.r ? "r num" : "" }, c.f ? c.f(r) : (r[c.k] ?? "-")))); if (onRow) tr.onclick = () => onRow(r); tb.append(tr); });
  t.append(tb);
  return t;
};
const none = (t) => h("p", { class: "a3-empty" }, t);

const PANEL = {
  async diagram(pane, s) {
    const d = await api(`/api/a360/${enc(W.id)}/diagram`);
    const pick = (x) => openAsset360(x);
    if (d.kind === "none") { fill(pane, none("A component has no diagram of its own: see its Details and the P&ID it is on (Source drawing).")); return; }
    if (d.kind === "bay" || d.kind === "feeder") {
      if (d.kind === "feeder" && W.from && (d.devices || []).some((v) => v.device_id === W.from)) d.focus = W.from;   // up from a device: it stays ringed
      const top = d.kind === "bay" ? bayDiagram(d.bay, d.focus, pick) : feederDiagram(d, pick);
      const map = componentDiagram(d.equipment, d.components, pick, W.from);
      const fd = d.feeder;   // a feeder breaker: the feeder it protects, with the device come up from ringed
      if (fd && W.from && (fd.devices || []).some((v) => v.device_id === W.from)) fd.focus = W.from;
      fill(pane,
        h("div", { class: "a3-note" }, d.kind === "bay" ? "Its bay as the equipment register holds it: what feeds it, this asset, and what it feeds. " : "Its feeder as the network model traces it, from the breaker along the trunk. ",
          "Select a symbol to open it."),
        h("div", { class: "a3-sld" }, top),
        fd ? h("div", { class: "a3-sec" }, h("h4", {}, `The feeder it protects: ${fd.feeder_id}`), h("div", { class: "a3-sld" }, feederDiagram(fd, pick))) : null,
        map ? h("div", { class: "a3-sec" }, h("h4", {}, `Components of ${assetName(s.equipment)}`), h("div", { class: "a3-note" }, "Select a component to open its details."),
          h("div", { class: "a3-sld" }, map)) : null);
      return;
    }
    if (W.from && (d.equipment || []).some((x) => x.equipment_id === W.from)) d.focus = W.from;   // coming up from an asset: it stays ringed
    fill(pane,
      h("div", { class: "a3-note" }, "The switchyard as the equipment register holds it today. Select any symbol to open its own 360 view."),
      h("div", { class: "a3-sld" }, siteDiagram(d, pick)));
  },

  async drawing(pane, s) {
    const { drawings } = await api(`/api/a360/${enc(W.id)}/drawings`);
    if (!drawings.length) { fill(pane, none("No drawing in the register shows this asset.")); return; }
    const view = h("div"), picker = h("div", { class: "a3-dwg-pick" });
    const showD = async (d, btn) => {
      picker.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b === btn));
      fill(view, h("div", { class: "a3-wait small" }, loading("Opening the drawing")));
      await drawingView(view, d.current.document_number, d.current.revision, d.superseded || [], W.id);
    };
    if (drawings.length > 1) drawings.forEach((d, i) => picker.append(h("button", { class: `a3-btn ${i ? "" : "on"}`, type: "button", onclick: (e) => showD(d, e.currentTarget) },
      d.label || d.current.title, h("span", { class: "a3-n" }, d.current.document_number))));
    fill(pane, drawings.length > 1 ? picker : null, view);
    await showD(drawings[0], picker.querySelector("button"));
    void s;
  },

  async details(pane, s) {
    // one panel for everything about the item itself: its register entry, its pictures, its documents and where its records came from
    const tabs = [["register", "Register", null], ["pictures", "Pictures", s.details?.pictures], ["documents", "Documents", s.details?.documents],
      ["sources", "Sources", null]].filter(([k, , n]) => k === "register" || k === "sources" || n);
    const bar = h("div", { class: "a3-sub-tabs", role: "tablist" }), body = h("div");
    const openT = async (k) => {
      bar.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.k === k));
      fill(body, h("div", { class: "a3-wait small" }, loading("Loading")));
      try { await DETAIL[k](body, s); } catch (e) { fill(body, none(`This could not be loaded: ${e.message}`)); }
    };
    tabs.forEach(([k, l, n]) => bar.append(h("button", { type: "button", "data-k": k, onclick: () => openT(k) }, l, n ? h("span", { class: "a3-n" }, n0(n)) : null)));
    fill(pane, bar, body);
    await openT("register");
  },

  async condition(pane, s) {
    const r = await recs(W.id, ["oil_sample", "thermal_finding"]);
    const oil = r.filter((x) => x.record_type === "oil_sample").sort((a, b) => (a.record_date > b.record_date ? 1 : -1));
    const th = r.filter((x) => x.record_type === "thermal_finding").sort((a, b) => (a.record_date < b.record_date ? 1 : -1));
    const out = [];
    if (oil.length) {
      const c = chartBox("a3-chart");
      out.push(sec(`Dissolved gas analysis (${oil.length} samples, oil laboratory)`, c,
        tbl([{ l: "Sampled", f: (x) => D(x.record_date) }, { l: "TDCG ppm", f: (x) => n0(x.value_num), r: 1 }, { l: "Acetylene", f: (x) => n1(x.detail.c2h2), r: 1 },
          { l: "Moisture", f: (x) => n0(x.detail.moisture), r: 1 }, { l: "Condition", k: "status" }, { l: "Laboratory", f: (x) => x.detail.interpretation },
          { l: "Linked", f: (x) => h("span", {}, badge(x.link_method, x.link_confidence), x.link_method !== "key" ? h("span", { class: "a3-small" }, ` serial written ${x.detail.serial_as_written}`) : "") }],
          oil.slice().reverse().slice(0, 14))));
      requestAnimationFrame(() => chart(c, { legend: { top: 0 }, xAxis: axis({ type: "time" }), yAxis: axis({ type: "value", name: "ppm" }),
        series: [["TDCG", (x) => x.value_num], ["Hydrogen", (x) => x.detail.h2], ["Ethylene", (x) => x.detail.c2h4], ["Acetylene", (x) => x.detail.c2h2]].map(([n, f]) => ({
          type: "line", name: n, showSymbol: true, symbolSize: 5, data: oil.map((x) => [x.record_date, f(x)]) })) }));
    }
    if (th.length) {
      out.push(sec(`Thermography (${th.length} findings)`, h("div", { class: "a3-thermal" }, th.map((x) => h("figure", { class: "a3-th", onclick: () => viewer(th.map(thermalSlide), th.indexOf(x)) },
        h("div", { class: "a3-th-imgs" }, h("img", { src: fileUrl(x.file), loading: "lazy", alt: "Infrared image" }), x.detail.visible_image ? h("img", { src: fileUrl(x.detail.visible_image), loading: "lazy", alt: "Visible photo" }) : null),
        h("figcaption", {}, h("b", {}, `${D(x.record_date)}: rise ${n1(x.value_num)} °C`), h("span", { class: `a3-sev p${(x.severity || "").slice(-1)}` }, x.severity), h("br"), x.title, " ", badge(x.link_method, x.link_confidence)))))));
    }
    const e = s.equipment;
    if (e.eq_class === "TRANSFORMER") {   // condition monitoring: the historian's load and top oil, 14 days, and the live readings
      const c = chartBox("a3-chart");
      out.unshift(sec("Condition monitoring (historian, last 14 days)", c));
      api(`/api/series/transformer/${enc(e.equipment_id)}`).then((d) => {
        const pts = (a) => [...(d.history || []).filter((x) => x.attribute === a), ...(d.live || []).filter((x) => x.attribute === a)].map((x) => [x.t, +x.v]);
        if (!pts("MW").length && !pts("TOP_OIL_TEMP").length) { c.replaceWith(none("The historian holds no recent readings for this transformer.")); return; }
        chart(c, { legend: { top: 0 }, xAxis: axis({ type: "time" }), yAxis: [axis({ type: "value", name: "MW" }), axis({ type: "value", name: "°C", splitLine: { show: false } })],
          series: [{ type: "line", name: "Load (MW)", showSymbol: false, data: pts("MW") }, { type: "line", name: "Top oil (°C)", yAxisIndex: 1, showSymbol: false, data: pts("TOP_OIL_TEMP") }] });
      }).catch(() => c.replaceWith(none("The historian readings could not be loaded.")));
    }
    out.push(sec("Health and risk", kv([["Failure probability, 12 months", e.failure_probability != null ? pct(e.failure_probability * 100) : null],
      ["Cost of a failure", e.consequence_aud != null ? money(e.consequence_aud) : null], ["Annual risk", e.risk_aud != null ? money(e.risk_aud) : null],
      ["Customers supplied through it", e.customers_at_risk != null ? n0(e.customers_at_risk) : null]]),
      h("p", { class: "a3-small" }, "Risk: the class's failure rate, raised for age, open defects, thermal and oil condition; times the repair and the customers' outage.")));
    fill(pane, ...(oil.length || th.length ? out : [none("No oil samples or thermography findings are on record for this asset."), ...out]));
  },

  async work(pane, s) {
    const r = await recs(W.id, ["work_order", "notification", "maintenance_call"]);
    const open = r.filter((x) => x.record_type === "work_order" && x.status !== "Complete");
    const due = r.filter((x) => x.record_type === "maintenance_call").sort((a, b) => (a.record_date > b.record_date ? 1 : -1));
    const faults = r.filter((x) => x.record_type === "notification");
    const done = r.filter((x) => x.record_type === "work_order" && x.status === "Complete");
    const on = (x) => x.equipment_id !== W.id ? h("a", { href: "#", onclick: (e) => { e.preventDefault(); openAsset360(x.equipment_id); } }, x.equipment_name || x.equipment_id) : "This asset";
    const e = s.equipment, spent = done.reduce((a, x) => a + (x.cost_aud || 0), 0);
    // compliance with the maintenance plan: when each kind of planned work was last done, and when it is next due
    const kinds = [["PM05", "Preventive maintenance"], ["PM06", "Condition monitoring"], ["PM08", "Protection test"]];
    const comp = kinds.map(([code, label]) => {
      const last = done.filter((x) => (x.detail.order_type || "") === code).sort((a, b) => (a.record_date < b.record_date ? 1 : -1))[0];
      const next = due.find((x) => (x.detail.order_type || "") === code);
      return last || next ? [label, `${last ? `last done ${D(last.detail.completed || last.record_date)}` : "not done on record"}${next ? `; next due ${D(next.record_date)}` : ""}`] : null;
    }).filter(Boolean);
    fill(pane, 
      h("div", { class: "a3-tiles" }, tileS("Open work", n0(open.length)), tileS("Planned in 12 months", n0(due.length)), tileS("Faults and defects on record", n0(faults.length)),
        tileS("Spent on it so far", money(spent)), tileS("Cost of a failure", e.consequence_aud != null ? money(e.consequence_aud) : "-"), tileS("Replacement cost", e.replacement_cost_aud ? money(e.replacement_cost_aud) : "-")),
      comp.length ? sec("Compliance with the maintenance plan", kv(comp)) : null,
      open.length ? sec("Work in progress", tbl([{ l: "Order", k: "record_id" }, { l: "On", f: on }, { l: "Type", k: "severity" }, { l: "What", k: "title" }, { l: "Raised", f: (x) => D(x.record_date) }, { l: "Cost", f: (x) => money(x.cost_aud), r: 1 }], open)) : null,
      due.length ? sec("Planned (maintenance plan calls)", tbl([{ l: "Due", f: (x) => D(x.record_date) }, { l: "On", f: on }, { l: "Task", k: "title" }, { l: "Type", k: "severity" }, { l: "Estimate", f: (x) => money(x.cost_aud), r: 1 }], due.slice(0, 12))) : null,
      faults.length ? sec("Faults, failures and defects (notifications)", tbl([{ l: "Raised", f: (x) => D(x.record_date) }, { l: "On", f: on }, { l: "What", k: "title" }, { l: "Priority", k: "severity" }, { l: "Status", k: "status" }], faults.slice(0, 40))) : null,
      done.length ? sec(`Work history (${n0(done.length)} orders, ${money(spent)})`, tbl([{ l: "Order", k: "record_id" }, { l: "On", f: on }, { l: "Type", k: "severity" }, { l: "What", k: "title" }, { l: "Raised", f: (x) => D(x.record_date) }, { l: "Cost", f: (x) => money(x.cost_aud), r: 1 }], done.slice(0, 60))) : null,
      !r.length ? none("No work orders, notifications or plan calls are on record for this asset.") : null);
  },

  async safety(pane, s) {
    const r = await recs(W.id, ["incident"]);
    const ls = s.lessons || [];
    fill(pane, 
      r.length ? sec("Safety incidents", ...r.map((x) => h("div", { class: "a3-inc" }, h("div", {}, h("b", {}, `${x.record_id}, ${D(x.record_date)}`), " ", h("span", { class: `a3-sev ${x.severity === "High" ? "p1" : "p3"}` }, x.severity), " ", badge(x.link_method, x.link_confidence)),
        h("div", {}, x.title), h("div", { class: "a3-small" }, `Cause: ${x.detail.cause || "-"}. Controls since: ${x.detail.controls || "-"}.${x.detail.lesson ? ` Lesson ${x.detail.lesson}.` : ""}`),
        x.detail.asset_as_written !== undefined ? h("div", { class: "a3-small" }, `As reported: "${x.detail.location || ""}"${x.detail.asset_as_written ? `, asset "${x.detail.asset_as_written}"` : ", no asset given"}.`) : null)))
        : none("No safety incidents are linked to this asset."),
      ls.length ? sec("Lessons that apply to this kind of plant", ...ls.map((l) => h("div", { class: "a3-inc" }, h("b", {}, `${l.lesson_no}: ${l.title}`), h("div", {}, l.summary), h("div", { class: "a3-small" }, `Standard ${l.standard}. Applies to ${l.applies_to_job.toLowerCase()}.`)))) : null);
  },

  async site(pane, s) {
    const d = await api(`/api/a360/${enc(W.id)}/site`);
    const st = d.site, m = h("div", { class: "a3-map" });
    fill(pane, h("div", { class: "a3-cols" },
      sec("Site", kv([["Site", st.name], ["Address", [st.street_address, st.suburb, st.state, st.postcode].filter(Boolean).join(", ")], ["Title", st.lot_plan], ["Land area", st.land_area_m2 ? `${n0(st.land_area_m2)} m²` : null],
        ["Zoning", st.zoning], ["Tenure", st.tenure], ["Acquired", D(st.acquired_on)], ["Plant on record", n0(st.equipment)], ["Location", st.lat ? `${(+st.lat).toFixed(5)}, ${(+st.lon).toFixed(5)}` : null]]),
        (st.constraints || []).length ? h("div", {}, h("h4", {}, "Environment and approvals"), ...st.constraints.map((c) => h("div", { class: "a3-inc" }, h("b", {}, c.type), " ", c.detail,
          h("div", { class: "a3-small" }, [c.reference, c.status, c.valid_until ? `valid until ${D(c.valid_until)}` : null].filter(Boolean).join(" · "))))) : null),
      h("div", {}, m, (st.feature_notes || []).length ? h("ul", { class: "a3-list" }, st.feature_notes.map((t) => h("li", {}, t))) : null)),
      d.pictures?.length ? sec("Site and drone pictures", h("div", { class: "a3-gallery" }, d.pictures.map((p, i) => h("figure", { onclick: () => viewer(d.pictures.map((x) => ({ src: fileUrl(x.file), cap: `${x.title}. ${D(x.record_date)}.` })), i) },
        h("img", { src: fileUrl(p.file), loading: "lazy", alt: p.title }), h("figcaption", {}, D(p.record_date)))))) : null);
    if (st.lat) requestAnimationFrame(() => {
      const map = mapIn(m, [+st.lat, +st.lon], 16);
      L.circleMarker([+st.lat, +st.lon], { radius: 9, color: "#0c5a66", fillColor: "#2f7dc4", fillOpacity: 0.9 }).addTo(map).bindTooltip(st.name);
      if (d.features) L.geoJSON(d.features, { style: (f) => ({ color: { watercourse: "#2f7dc4", access_route: "#c98a1e", habitat: "#2e9c6a", road_works: "#d2462f" }[f.properties.kind] || "#555", weight: 3 }),
        onEachFeature: (f, l) => l.bindTooltip(`${f.properties.name} (${f.properties.kind.replace(/_/g, " ")})`) }).addTo(map);
    });
  },

  async finance(pane, s) {
    const r = await recs(W.id, ["fixed_asset"]), e = s.equipment;
    fill(pane, 
      h("div", { class: "a3-tiles" }, tileS("Replacement cost", e.replacement_cost_aud ? money(e.replacement_cost_aud) : "-"), tileS("Written down value", e.written_down_value_aud != null ? money(e.written_down_value_aud) : "-"),
        tileS("Remaining life (finance)", e.remaining_life_years != null ? `${e.remaining_life_years} years` : "-"), tileS("Planned replacement", e.next_replacement || "-"),
        tileS("Annual risk", e.risk_aud != null ? money(e.risk_aud) : "-")),
      r.length ? sec("Fixed assets (SAP FI-AA)", tbl([{ l: "Asset", k: "record_id" }, { l: "Class", k: "severity" }, { l: "Text", k: "title" }, { l: "Capitalised", f: (x) => D(x.record_date) },
        { l: "Replacement", f: (x) => money(x.cost_aud), r: 1 }, { l: "WDV", f: (x) => money(x.value_num), r: 1 }, { l: "Investment", f: (x) => x.detail.investment || "-" }, { l: "Linked", f: (x) => badge(x.link_method, x.link_confidence) }], r))
        : none("No fixed asset record is linked to this asset; it may be held in a group asset of its site."));
  },

  async automation(pane) {
    const r = await recs(W.id, ["protection_setting", "automation", "study_result"]);
    const ps = r.filter((x) => x.record_type === "protection_setting"), au = r.filter((x) => x.record_type === "automation"), stdy = r.filter((x) => x.record_type === "study_result");
    fill(pane, 
      ps.length ? sec("Protection settings (as applied)", tbl([{ l: "Relay", f: (x) => x.detail.relay }, { l: "Model", k: "severity" }, { l: "Function", k: "title" }, { l: "Setting", f: (x) => x.detail.setting }, { l: "Version", k: "status" }, { l: "Applied", f: (x) => D(x.record_date) }], ps)) : null,
      au.length ? sec("Substation automation (IEC 61850 configuration)", tbl([{ l: "Bay", f: (x) => x.record_id.split("/")[1] }, { l: "Voltage level", k: "status" }, { l: "Bound to", k: "title" }, { l: "Logical nodes", f: (x) => (x.detail.logical_nodes || []).join(", ") }], au)) : null,
      stdy.length ? sec("Power system studies", tbl([{ l: "Scenario", k: "title" }, { l: "Fault 3 ph kA", f: (x) => n1(x.detail.fault_3ph_ka), r: 1 }, { l: "Rating kA", f: (x) => n1(x.detail.rating_ka), r: 1 }, { l: "Voltage pu", f: (x) => x.detail.voltage_pu, r: 1 }, { l: "Rise %", f: (x) => n1(x.detail.voltage_rise_pct), r: 1 }, { l: "Study", k: "status" }], stdy)) : null,
      !r.length ? none("No relay settings, automation configuration or study results are linked to this asset.") : null);
  },

  async job(pane, s) {
    const iso = await api(`/api/a360/${enc(W.id)}/isolation`).catch(() => ({ points: [] }));
    const go = h("button", { class: "btn primary", type: "button" }, "Draft the job package");
    const out = h("div");
    go.onclick = async () => {
      go.disabled = true; go.textContent = "Drafting from the asset's records (about half a minute)";
      try { renderJob(out, await post(`/api/a360/${enc(W.id)}/job-package`), s); go.textContent = "Draft again"; } catch (e) { fill(out, none(`The package could not be drafted: ${e.message}`)); go.textContent = "Draft the job package"; }
      go.disabled = false;
    };
    fill(pane, h("p", { class: "a3-note" }, "A Foundation Model drafts the package from this asset's fused records: its open work and condition, the isolation points from the single line diagram, the lessons and standards that apply, the site's constraints, the crews with the skills in its region, and stock on hand. A planner checks it, then raises it as a job."),
      iso.points?.length ? sec("Isolation points (from the single line diagram)", h("div", { class: "a3-chips" }, iso.points.map((p) => h("button", { type: "button", class: "a3-chip", onclick: () => openAsset360(p.equipment_id) }, `${p.designation || p.equipment_id}: ${p.role}`)))) : null,
      go, out);
  },


};


// Details' sub-tabs: the register entry, the pictures, the documents and the sources of the item itself
const DETAIL = {
  async register(pane, s) {
    const e = s.equipment;
    if (s.level === "site") {
      const st = s.site || {};
      fill(pane, h("div", { class: "a3-cols" },
        sec("Site", kv([["Site", st.name], ["Kind", (st.site_kind || "").replace(/_/g, " ")], ["Code", st.site_code], ["Region", st.area], ["Address", [st.street_address, st.suburb, st.postcode].filter(Boolean).join(", ")],
          ["Title", st.lot_plan]])),
        (s.plant || []).length ? sec("Plant on the site", kv(s.plant.map((p) => [p.eq_class_label, `${n0(p.n)}${p.open_defects ? `, ${n0(p.open_defects)} with open defects` : ""}`]))) : null));
      return;
    }
    let ch = {};
    try { ch = JSON.parse(e.characteristics || "{}"); } catch (x) { ch = {}; }
    fill(pane,
      h("div", { class: "a3-cols" },
        sec("Nameplate", kv([["Class", e.eq_class_label], ["Manufacturer", e.manufacturer], ["Model", e.model], ["Serial number", e.serial_number], ["Installed", e.install_year],
          ["Age", e.age_years != null ? `${e.age_years} years` : null], ["Rated voltage", e.rated_kv ? `${e.rated_kv} kV` : null], ["Criticality", e.criticality],
          ["Normally open", e.normally_open ? "Yes" : null]])),
        sec("One asset, every system", kv([["SAP equipment number", e.sap_equnr], ["Functional location", e.floc], ["Operating designation", e.designation ? `${e.designation} (${e.designation_source})` : null],
          ["Pre-2015 tag", e.legacy_tag], ["Twin and GIS id", e.equipment_id], ["Feeder", e.feeder_id], ["Bay", e.bay_label]]))),
      Object.keys(ch).length ? sec("Classification (SAP characteristics)", kv(Object.entries(ch).map(([k, v]) => [k.toLowerCase().replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase()), v]))) : null,
      (s.children || []).length ? sec("Components", h("div", { class: "a3-chips" }, s.children.map((k) => h("button", { type: "button", class: "a3-chip", onclick: () => openAsset360(k.equipment_id) },
        dot(k.status), componentLabel(k))))) : null);
  },
  async pictures(pane) {
    const r = await recs(W.id, ["picture"]);
    if (!r.length) { fill(pane, none("No pictures are linked to this asset.")); return; }
    const groups = [["site_photo", "Site photos"], ["asset_photo", "Asset photos"], ["drone_oblique", "Drone survey"], ["drone_orthomosaic", "Drone survey, top down"], ["thermal_ir", "Thermal camera"], ["thermal_visible", "Visible photos from the thermal survey"]];
    const slides = r.map((x) => ({ src: fileUrl(x.file), cap: `${x.title}. ${D(x.record_date)}, ${x.source_system}.`, method: x.link_method }));
    fill(pane, ...groups.map(([k, l]) => { const xs = r.filter((x) => x.status === k); return xs.length ? sec(`${l} (${xs.length})`, h("div", { class: "a3-gallery" }, xs.map((x) => h("figure", { onclick: () => viewer(slides, r.indexOf(x)) },
      h("img", { src: fileUrl(x.file), loading: "lazy", alt: x.title }), h("figcaption", {}, `${D(x.record_date)} `, badge(x.link_method, x.link_confidence)))))) : null; }).filter(Boolean));
  },

  async documents(pane) {
    const { documents } = await api(`/api/a360/${enc(W.id)}/documents`);
    const TYPE = { SLD: "Single line diagrams", PID: "P&IDs", DATASHEET: "Datasheets", SURVEY_REPORT: "Survey reports", STUDY_REPORT: "Study reports", LESSON: "Safety lessons", STANDARD: "Standards" };
    fill(pane, h("p", { class: "a3-note" }, "Documents filed in ProjectWise against this asset, its site, or that show it. Drawings open with their hotspots; every file is read from the landing volume."),
      ...Object.entries(TYPE).map(([t, l]) => { const xs = documents.filter((d) => d.document_type === t); return xs.length ? sec(l, tbl([{ l: "Number", k: "document_number" }, { l: "Rev", k: "revision" }, { l: "Title", k: "title" },
        { l: "Status", k: "status" }, { l: "Issued", f: (d) => D(d.issued_on) }, { l: "", f: (d) => h("span", { class: "a3-acts" },
          d.rendition && d.document_type === "SLD" ? h("button", { class: "btn small", type: "button", onclick: () => { fill(pane, h("div", { class: "a3-wait small" }, "Loading.")); drawingView(pane, d.document_number, d.revision, [], W.id); } }, "View") : null,
          d.rendition && d.document_type !== "SLD" ? h("button", { class: "btn small", type: "button", onclick: () => viewer([{ src: fileUrl(d.rendition), cap: `${d.document_number} revision ${d.revision}: ${d.title}` }], 0) }, "View") : null,
          d.pdf_file ? h("a", { class: "btn small", href: fileUrl(d.pdf_file), target: "_blank" }, "PDF") : null, d.dexpi_file ? h("a", { class: "btn small", href: fileUrl(d.dexpi_file), target: "_blank", title: "DEXPI (Proteus XML)" }, "DEXPI") : null) }], xs)) : null; }).filter(Boolean));
  },

  async sources(pane, s) {
    const c = await api(`/api/fusion/cases?equipment_id=${enc(W.id)}`).catch(() => ({ cases: [] }));
    fill(pane, 
      h("p", { class: "a3-note" }, "Where this asset's records came from, and how each was linked to it. Keys and rules link most; the fusion agents (Foundation Model) link the rest, and send what they are unsure of to the review queue. ",
        h("a", { href: "#/assets/fusion", onclick: close }, "Open the data fusion review.")),
      tbl([{ l: "Source system", k: "source_system" }, { l: "Linked by", f: (x) => badge(x.link_method, x.confidence) }, { l: "Records", f: (x) => n0(x.n), r: 1 }, { l: "Average confidence", f: (x) => x.confidence != null ? pct(x.confidence * 100) : "-", r: 1 }], s.sources || []),
      c.cases.length ? sec(`Open cases that may be about this asset (${c.cases.length})`, ...c.cases.map((x) => caseCard(x, () => DETAIL.sources(pane, s)))) : sec("Review queue", none("No open fusion cases involve this asset.")));
  },};
const tileS = (k, v) => h("div", { class: "a3-tile" }, h("div", { class: "v" }, v), h("div", { class: "k" }, k));

// the issued drawing from the volume, with the CAD extract's hotspots over it and the drawing agent's checks against the register
async function drawingView(pane, docno, rev, superseded, focus) {
  const d = await api(`/api/doc/${enc(docno)}/${enc(rev)}`);
  const doc = d.document, img = h("img", { src: fileUrl(doc.rendition), alt: doc.title, class: "a3-dwg-img" });
  const layer = h("div", { class: "a3-hs" }), checks = h("div", { class: "a3-hs checks" }), stage = h("div", { class: "a3-dwg" }, img, layer, checks);
  for (const x of d.hotspots.filter((x) => x.equipment_id)) {
    const me = x.equipment_id === focus;   // this asset's own symbols are ringed, and open nothing (it is already open)
    const b = h("button", { type: "button", class: `a3-h ${x.status || ""} ${me ? "focus" : ""}`, title: `${x.tag}: ${x.name || x.equipment_id}${me ? " (this asset)" : " (select to open)"}`,
      style: `left:${x.x0 * 100}%;top:${x.y0 * 100}%;width:${(x.x1 - x.x0) * 100}%;height:${(x.y1 - x.y0) * 100}%`, onclick: () => { if (!me) openAsset360(x.equipment_id); } });
    layer.append(b);
  }
  for (const c of d.checks) {
    if (c.x0 == null) continue;
    checks.append(h("div", { class: `a3-ck ${c.check_type}`, title: c.detail, style: `left:${c.x0 * 100 - 1}%;top:${c.y0 * 100 - 1.5}%;width:${(c.x1 - c.x0) * 100 + 2}%;height:${(c.y1 - c.y0) * 100 + 3}%` },
      h("span", {}, c.check_type === "not_in_register" ? "Not in the register" : "Tag differs")));
  }
  checks.style.display = "none";
  let zoom = 1;
  const setZoom = (z) => { zoom = Math.max(1, Math.min(4, z)); stage.style.width = `${zoom * 100}%`; };
  const tog = (el, b, on, off) => { const v = el.style.display === "none"; el.style.display = v ? "" : "none"; b.textContent = v ? off : on; };
  const hsBtn = h("button", { class: "btn small", type: "button", onclick: () => tog(layer, hsBtn, "Show hotspots", "Hide hotspots") }, "Hide hotspots");
  const ckBtn = d.checks.length ? h("button", { class: "btn small amber", type: "button", onclick: () => { tog(checks, ckBtn, `Compare with the register (${d.checks.length})`, "Hide the comparison"); list.style.display = checks.style.display; } }, `Compare with the register (${d.checks.length})`) : null;
  const list = h("div", { class: "a3-sec", style: "display:none" }, h("h4", {}, "What the drawing agent found against the register"), tbl([{ l: "On the drawing", k: "tag" }, { l: "Finding", k: "check_label" }, { l: "Register", f: (c) => c.equipment_id ? h("a", { href: "#", onclick: (e) => { e.preventDefault(); openAsset360(c.equipment_id); } }, c.equipment_id) : "None" }, { l: "Detail", k: "detail" }], d.checks));
  fill(pane, 
    h("div", { class: "a3-dwg-bar" }, h("b", {}, `${doc.document_number} revision ${doc.revision}`), h("span", { class: "a3-small" }, ` ${doc.status}, issued ${D(doc.issued_on)}, ${doc.source_system}`),
      h("span", { style: "flex:1" }), hsBtn, ckBtn, h("button", { class: "btn small", type: "button", onclick: () => setZoom(zoom + 0.5) }, "Zoom in"), h("button", { class: "btn small", type: "button", onclick: () => setZoom(zoom - 0.5) }, "Zoom out"),
      doc.pdf_file ? h("a", { class: "btn small", href: fileUrl(doc.pdf_file), target: "_blank" }, "Open the PDF") : null),
    h("div", { class: "a3-dwg-wrap" }, stage),
    h("p", { class: "a3-small" }, `Hotspots: ${d.hotspots.filter((x) => x.equipment_id).length} symbols from the CAD attribute extract, each opening its equipment. `,
      doc.title_read ? `The document parser read the title block as "${doc.title_read}"${doc.tags_read?.length ? ` and ${doc.tags_read.length} tags on the sheet` : ""}.` : "The document parser has not read this drawing."),
    superseded.length ? h("p", { class: "a3-small" }, "Superseded: ", ...superseded.map((x) => h("a", { href: fileUrl(x.pdf_file), target: "_blank", style: "margin-right:10px" }, `revision ${x.revision} (${D(x.issued_on)}, pre-2015 tags)`))) : null,
    list);
}

function renderJob(out, p, s) {
  const list = (xs) => h("ul", { class: "a3-list" }, (xs || []).map((t) => h("li", {}, t)));
  fill(out, h("div", { class: "a3-job" },
    h("h3", {}, p.title), h("div", { class: "a3-cols" },
      h("div", {}, sec("Scope", list(p.scope)), sec("Isolation", h("ul", { class: "a3-list" }, (p.isolation || []).map((i) => h("li", {}, h("b", {}, i.designation || i.equipment_id), `: ${i.action}`)))),
        sec("Permits and constraints", list(p.permits)), sec("Safety and lessons", h("ul", { class: "a3-list" }, (p.safety || []).map((x) => h("li", {}, x.text, h("span", { class: "a3-small" }, ` (${x.source})`)))))),
      h("div", {}, sec("Crew", (p.crews || []).length ? tbl([{ l: "Crew", f: (c) => `${c.crew_name} (${c.crew_id})` }, { l: "Trade", k: "persona" }, { l: "Region", k: "region_name" }, { l: "Vehicle", k: "vehicle_type_label" }], p.crews) : none("No crew suggested."),
        h("div", { class: "a3-small" }, `Skills: ${(p.crew_skills || []).join(", ")}`)),
        sec("Vehicles and plant", list(p.vehicles)),
        sec("Materials", tbl([{ l: "Material", f: (m) => `${m.material} ${m.description}` }, { l: "Qty", k: "qty", r: 1 }, { l: "Depot", k: "depot" }, { l: "Free stock", f: (m) => m.free_stock != null ? n0(m.free_stock) : "?", r: 1 }], p.materials || [])),
        sec("Schedule", kv([["Earliest", p.schedule?.earliest], ["Duration", p.schedule?.duration_hours ? `${p.schedule.duration_hours} hours` : null], ["Outage needed", p.schedule?.outage_needed ? "Yes" : "No"]]), list(p.schedule?.notes)))),
    h("p", { class: "a3-small" }, `Drafted by the AI as ${p.package_id}. Evidence: ${(p.evidence || []).join(", ") || "-"}.`),
    h("button", { class: "btn primary", type: "button", onclick: async () => {
      const RM = await import("./rm.js");
      RM.raiseJob({ job_type: p.job_type, title: p.title, asset_id: p.equipment.equipment_id, feeder_id: p.equipment.feeder_id, lat: p.equipment.lat, lon: p.equipment.lon,
        customers: p.equipment.customers || 0, priority: 4, where: `${p.equipment.name}: from job package ${p.package_id}` });
    } }, "Raise it as a job")));
}

// a fusion case: the record, what the agent proposed and why, the candidates; accept, relink, reject, or ask the agent again now
export function caseCard(c, after) {
  const pick = h("select", {}, h("option", { value: "" }, "Relink to..."), (c.candidates || []).map((x) => h("option", { value: x.id }, `${x.id}: ${x.description}`.slice(0, 110))));
  const note = h("input", { placeholder: "Note (optional)", class: "a3-note-in" });
  const act = async (decision) => {
    if (decision === "relink" && !pick.value) { toast("Choose the equipment to relink to."); return; }
    await post(`/api/fusion/cases/${enc(c.case_id)}`, { decision, equipment_id: pick.value || null, note: note.value });
    toast(decision === "reject" ? "Rejected: the record stays unlinked." : "Linked. The asset's 360 view shows it now.");
    after?.();
  };
  const again = h("button", { class: "btn small", type: "button", onclick: async () => {
    again.disabled = true; again.textContent = "The agent is looking again";
    try { const r = await post(`/api/fusion/cases/${enc(c.case_id)}/fuse`); toast(r.linked ? `Linked to ${r.equipment_id} (${pct(r.confidence * 100)}): ${r.rationale}` : `Still unsure (${pct((r.confidence || 0) * 100)}): ${r.rationale}`); after?.(); }
    catch (e) { toast(`The agent could not be reached: ${e.message}`); }
    again.disabled = false; again.textContent = "Ask the agent again";
  } }, "Ask the agent again");
  return h("div", { class: "a3-case" },
    h("div", { class: "a3-case-h" }, h("b", {}, c.source_label), h("span", { class: "a3-small" }, ` ${c.record_id}`), h("span", { style: "flex:1" }),
      c.proposed_equipment_id ? h("span", { class: "a3-prop" }, `${c.agent} proposes ${c.proposed_equipment_id} (${pct((c.confidence || 0) * 100)})`) : h("span", { class: "a3-prop none" }, `${c.agent}: no confident match`)),
    h("div", { class: "a3-case-r" }, c.record_text), c.rationale ? h("div", { class: "a3-small" }, `Why: ${c.rationale}`) : null,
    c.decision ? h("div", { class: "a3-small" }, `Decided: ${c.decision.decision} ${c.decision.equipment_id || ""} by ${byWhom(c.decision.decided_by)}`) : null,
    h("div", { class: "a3-case-a" }, c.proposed_equipment_id ? h("button", { class: "btn small primary", type: "button", onclick: () => act("accept") }, "Accept") : null, pick,
      h("button", { class: "btn small", type: "button", onclick: () => act("relink") }, "Relink"), h("button", { class: "btn small danger", type: "button", onclick: () => act("reject") }, "Reject"), again, note));
}

// a picture (or an infrared and visible pair) large, with its caption; arrow keys step through the set
const thermalSlide = (x) => ({ src: fileUrl(x.file), pair: x.detail.visible_image ? fileUrl(x.detail.visible_image) : null,
  cap: `${D(x.record_date)}: ${x.title}. ${n1(x.detail.max_c)} °C against ${n1(x.detail.ref_c)} °C on a like component (rise ${n1(x.value_num)} °C), load ${x.detail.load_pct}%. ${x.severity}: ${x.status}.` });
function viewer(slides, i) {
  const img = h("img", { class: "a3-v-img" }), pair = h("img", { class: "a3-v-img" }), cap = h("div", { class: "a3-v-cap" });
  const showK = (k) => { i = (k + slides.length) % slides.length; const s = slides[i]; img.src = s.src; pair.style.display = s.pair ? "" : "none"; if (s.pair) pair.src = s.pair; cap.textContent = `${s.cap}${slides.length > 1 ? `  (${i + 1} of ${slides.length})` : ""}`; };
  const bg = h("div", { class: "a3-viewer", onclick: (e) => { if (e.target === bg) done(); } }, h("div", { class: "a3-v" }, h("div", { class: "a3-v-imgs" }, img, pair), cap,
    h("div", { class: "row" }, slides.length > 1 ? h("button", { class: "btn small", type: "button", onclick: () => showK(i - 1) }, "Previous") : null, slides.length > 1 ? h("button", { class: "btn small", type: "button", onclick: () => showK(i + 1) }, "Next") : null,
      h("a", { class: "btn small", href: "#", onclick: (e) => { e.preventDefault(); window.open(slides[i].src, "_blank"); } }, "Full size"), h("button", { class: "btn small", type: "button", onclick: () => done() }, "Close"))));
  const key = (e) => { if (e.key === "ArrowLeft") showK(i - 1); else if (e.key === "ArrowRight") showK(i + 1); else if (e.key === "Escape") done(); };
  const done = () => { bg.remove(); document.removeEventListener("keydown", key); };
  document.addEventListener("keydown", key);
  document.body.append(bg);
  showK(i);
}

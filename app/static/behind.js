// "Behind the scenes": the orange question mark at the top right of the app. Hover it (or tap it) for how the screen in view is built:
// the platform path its data takes (source systems, Lakeflow, Unity Catalog, the synced tables, Lakebase, the FastAPI app and the
// screen), with the parts this screen uses highlighted and named, the AI, Genie and change data feed where they play a part, and the
// API requests the screen has just made (recorded by ui.js). The text follows the route (the longest matching "#/screen/tab" key below);
// a screen can add a note for what it shows now (setBehind), for example the spatial query behind an alert.
import { h, API_LOG } from "./ui.js";

// The platform path, left to right, and the services beside it
const FLOW = [
  ["sources", "Source systems", "SAP, GIS, SCADA, market and CRM exports, and the live streams."],
  ["lakeflow", "Lakeflow", "Declarative pipelines: bronze, silver and gold."],
  ["uc", "Unity Catalog", "Governed gold marts, ML models and lineage."],
  ["sync", "Synced tables", "Gold copied into Lakebase and kept in step."],
  ["lakebase", "Lakebase", "Postgres: the served marts and the app's own records."],
  ["api", "FastAPI", "The Databricks App's API, signed in with the user's identity."],
  ["ui", "This screen", "The browser, calling the API."],
];
const SIDE = [
  ["jobs", "Jobs", "Background jobs: the live engine, the detector and the ML scoring."],
  ["ai", "AI models", "Foundation Model API endpoints, called by the app."],
  ["genie", "Genie", "AI/BI Genie answers questions in plain English over the gold marts (the Genie button)."],
  ["cdf", "Change data feed", "The app's records in Lakebase flow back to the lakehouse as Unity Catalog tables."],
];

const MARTS_API = "FastAPI reads Lakebase only; it never queries the lakehouse directly while a screen loads.";
const TEXT = {
  "#/cc": { title: "Command Centre", what: "The executive view of the network now: supply, reliability against target, fire danger and the open alerts. It refreshes every 15 seconds.",
    uses: { sources: "SCADA and the historian, outage records (OMS), the NSW RFS fire feed and the Open-Meteo forecast.",
      lakeflow: "The medallion pipeline builds the reliability, feeder and network marts.", uc: "Gold marts (gld_reliability, gld_feeder_state, gld_bulk_supply) and the storm projection model (ml_storm_projection).",
      sync: "The gold marts the screen needs, synced into the serving schema.", lakebase: "serving.gld_* for history; atlas.live_outage and atlas.situation for what is happening now.",
      api: "GET /api/cc assembles every figure in one call. " + MARTS_API, jobs: "The live engine writes outages and SCADA readings; the detector raises the alerts.",
      cdf: "Outages and alerts flow back to the lakehouse (schema lb_atlas)." } },
  "#/situations": { title: "Alerts", what: "The detector raises an alert when the network crosses a rule: a trip, a fire near the lines, a storm, a hot transformer or a crew that has gone quiet. Each alert carries recommendations, and every decision is recorded.",
    uses: { lakeflow: "Gold marts the detector reads: the network, the forecast and the ML scores.", uc: "Gold marts and the span risk and storm models (ml_span_risk, ml_storm_projection).",
      lakebase: "atlas.situation, atlas.situation_event, atlas.recommendation and atlas.notification_outbox.",
      api: "GET /api/situations lists the alerts; GET /api/situation/{id} opens one; POST .../plan, .../decide and .../undo act on it.",
      jobs: "The detector (Spark rules over gold) writes the alerts; the live engine moves the outages and crews.", ai: "The fast model drafts customer SMS text for an alert.",
      cdf: "Every alert, decision and message flows back to the lakehouse (schema lb_atlas)." } },
  "#/network": { title: "Network", what: "The supply chain from the bulk supply points to the customers, stop by stop, from the asset register and the connectivity model, with live load where it is measured.",
    uses: { sources: "SAP asset register, GIS (CIM), SCADA and the historian (Delta Sharing).", lakeflow: "Bronze, silver and gold for every asset class and the connectivity model.",
      uc: "gld_transmission_substation, gld_zone_transformer_state, gld_feeder_state, gld_ds_state and gld_customer_impact.", sync: "Each stop's marts synced into the serving schema.",
      lakebase: "serving.gld_* plus the live readings the live engine writes.", api: "GET /api/network/{stop} for the stop's rows; GET /api/asset/{id} for the drawer. " + MARTS_API,
      jobs: "The live engine streams SCADA readings into Lakebase." } },
  "#/map": { title: "Network map", what: "Hazards near the network (fires, hotspots and the wind forecast), and the assets and customers within their reach, found with spatial queries.",
    uses: { sources: "NSW RFS fires, DEA hotspots and the Open-Meteo forecast, beside the GIS network.", uc: "gld_asset with its geometry, and gld_customer_impact for who is behind each device.",
      lakebase: "PostGIS in Lakebase runs the spatial queries (ST_DWithin, ST_Distance) over serving.gld_asset.", api: "GET /api/map/network, /live, /fire and /weather for the layers; POST /api/spatial/area for what an area holds; POST /api/notify/area to message it; GET /api/vegetation/map-spans for the vegetation clearance layer." } },
  "#/ops": { title: "Operations: restoration and switching", what: "Restoration in progress (each figure opens what is behind it), the live events on the network with every customer call checked against the network, and how the crews are performing.",
    uses: { sources: "Meter alarms, customer calls and switch positions as live streams.", uc: "gld_nmi, gld_isolation_ds and gld_outage, with the network marts for a premises' supply chain.",
      lakebase: "The live schema (meter alarms, calls, switching), atlas.live_outage, rm.crew_live and rm.field_report.",
      api: "GET /api/ops/restoration, /api/ops/live (refreshed every 15 seconds) and /api/ops/learn; GET /api/ops/off-supply behind the customer figures and GET /api/ops/outage/{id} for an outage's detail; a call opens GET /api/customers/existing/{nmi}.",
      jobs: "The live engine writes the streams and moves restoration forward.", cdf: "The live streams flow back to the lakehouse (schema lb_live)." } },
  "#/res": { title: "Field staff management", what: "Today's work orders and the jobs raised at run time, rostered by the solver against each crew's skills, tickets, hours and the enterprise agreement. A supervisor's change is kept as an override on the solved roster.",
    uses: { sources: "SAP work orders and the workforce system (crews, skills, tickets, leave).", lakeflow: "The workforce and work order marts.", uc: "gld_crew, gld_crew_skill, gld_certification, gld_field_job and gld_rm_feeder.",
      sync: "The workforce marts synced into the serving schema.", lakebase: "serving.gld_crew*, gld_field_job and gld_rm_*, and the rm schema: raised jobs, overrides, field status, holds and crew positions.",
      api: "GET /api/rm/roster solves the region's plan in the app; POST /api/rm/dispatch, /api/rm/apply-assign and /api/rm/hold change it.",
      jobs: "The live engine drives dispatched crews to their jobs.", cdf: "Every override, hold and field status flows back to the lakehouse (schema lb_rm)." } },
  "#/customers/being-connected": { title: "Connection applications", what: "Every new connection application from the case management export: its stage, what is holding it, and how the premises will be supplied.",
    uses: { sources: "The connections case management export.", lakeflow: "Bronze to gold for applications, their stage history and blockers.", uc: "gld_connection_application and gld_connection_stage, with the network marts for the supply chain.",
      sync: "The connection marts synced into the serving schema.", lakebase: "serving.gld_connection_* and the network marts (gld_feeder_state, gld_zone_supply, gld_ds_state).",
      api: "GET /api/customers/pipeline for the figures; GET /api/customers/applications for the list; GET /api/customers/application/{id} for the drawer and its supply chain." } },
  "#/customers/existing": { title: "Existing customers", what: "The premises register with supply now, life support and critical needs, distributed energy and how each customer is reached.",
    uses: { sources: "MSATS standing data, GIS service points, the life support register and the CRM contact preferences.", lakeflow: "Bronze, silver and gold into one premises mart.", uc: "gld_nmi, with gld_isolation_ds for which premises sit behind each device.",
      sync: "gld_nmi and gld_isolation_ds synced into the serving schema.", lakebase: "serving.gld_nmi and serving.gld_isolation_ds, atlas.live_outage for supply now and atlas.notification_outbox for past notices.",
      api: "GET /api/customers/existing/summary, /cohorts and /search; GET /api/customers/existing/{nmi} for the drawer." } },
  "#/customers/notices": { title: "Customer notices", what: "Who a notice reaches is worked out live in Lakebase: the customers behind the isolation point of a planned outage, behind the tripped device of a fault, or inside the forecast cells of a weather hazard. The business rules are applied in code, the AI drafts the text, and messages are written only when the notice is released.",
    uses: { uc: "gld_nmi, gld_isolation_ds and the weather forecast cells.", lakebase: "atlas.notice and atlas.notice_exclusion for the decision trail; atlas.notification_outbox for the messages; PostGIS for the hazard areas.",
      api: "GET /api/notify/candidates; POST /api/notify/notices to create; POST .../drafts and .../release; GET .../customers for the recipients.",
      ai: "The planning model drafts each audience's text for the channels chosen.", cdf: "Notices and messages flow back to the lakehouse (schema lb_atlas)." } },
  "#/plan": { title: "Plan and invest", what: "A works programme in five steps: forecast demand, network limitations and options, interventions, work bundles and the release. AI drafts each step from the step before; every number comes from the marts.",
    uses: { lakeflow: "The planning marts: zone demand, constraints, interventions, unit costs and bundles.", uc: "gld_plan_* marts and the zone load forecast model (ml_zone_load_forecast).",
      sync: "The planning marts synced into the serving schema.", lakebase: "atlas.planning_run, planning_step, planning_selection and the release tables; edits and approvals go to atlas.audit_log.",
      api: "POST /api/planning/runs/{id}/draft starts the AI draft in the background; .../accept, .../edit and .../release record the planner's decisions.",
      ai: "The planning model drafts the narrative and the choices; it never computes a figure.", cdf: "Programmes and releases flow back to the lakehouse (schema lb_atlas)." } },
  "#/veg": { title: "Vegetation management", what: "The latest LiDAR campaign by region, with the bays on the map and the risk by feeder; then the work itself: a wizard that builds a work package for one contractor crew, the released packages whatever their status, and the post-cut audit with the photos of each cut. Contractors work their bays in the contractor's field app.",
    uses: { sources: "Annual LiDAR clearance campaigns, and the contractors' field app (start, photos, exceptions, cut complete).", lakeflow: "The vegetation marts.", uc: "gld_veg_survey_coverage, gld_veg_bay, gld_veg_feeder, gld_veg_plan_baseline and gld_vegetation_risk.",
      lakebase: "serving.gld_veg_*, and the rm schema's vegetation tables (packages, bay tasks, photos, exceptions, completions, audits); the photo pictures in media.photo_bytes.",
      api: "GET /api/vegetation/capture and /risk for the region summary; /plan, /candidates and /contractors for the wizard, then POST /api/vegetation/packages; GET /api/vegetation/released and /packages/{id}; GET /api/vegetation/audits and POST .../decide. The contractor's field app reports through /api/vegetation/contractor/*. The LiDAR view reads GET /api/vegetation/lidar/{span} and walks the line with /api/vegetation/feeder/{id}/spans; the point cloud itself is built in the browser.",
      cdf: "Packages, task progress, photos and audits flow back to the lakehouse (schema lb_rm)." } },
  "#/assets": { title: "Asset management", what: "Field photos checked by the vision model against the asset register; a reviewer decides what changes.",
    uses: { sources: "Photos from the field app and the contractor app.", uc: "gld_asset and gld_open_defect.", lakebase: "atlas.asset_photo, media.photo_bytes, atlas.defect_closure and the as-built records.",
      api: "POST /api/assets/photo uploads; GET /api/assets/photos lists the queue; POST /api/assets/photo/{id}/review records the decision.", ai: "The vision model reads each photo; a person decides." } },
  "#/assets/search": { title: "Asset management: search", what: "One search across the asset register, the premises and the crews. Exact matches are listed first, and a result opens its record.",
    uses: { uc: "gld_asset and gld_nmi, synced from gold; the crews from gld_crew.", sync: "gld_asset and gld_nmi synced into the serving schema.",
      lakebase: "serving.gld_asset and serving.gld_nmi, searched with ILIKE.", api: "GET /api/search, then the drawer endpoints (/api/asset/{id} and /api/rm/crew/{id})." } },
  "#/assets/fusion": { title: "Asset management: data fusion", what: "How every engineering record (laboratory, thermography, safety, finance, protection, studies, pictures, documents, drawings and P&IDs) was linked to the equipment it is about, and the review queue for what the agents were unsure of.",
    uses: { sources: "SAP PM and FI-AA, ProjectWise, Smart P&ID (DEXPI), ADMS, IEC 61850 configuration, LIMS, thermal camera and drone exports, the HSE system, protection settings, PowerFactory and the property register, each landed in its own shape on the landing volume.",
      lakeflow: "Bronze and silver for every source (pipelines/engineering.py); gold joins the fusion's links back to the records.", uc: "fus_link, fus_case, fus_run, fus_designation and fus_drawing_check, and the gld_eng_* marts.",
      sync: "gld_eng_fusion_summary, gld_eng_fusion_case and gld_eng_drawing_check.", lakebase: "The synced marts, and atlas.fusion_decision for each reviewer's decision.",
      api: "GET /api/fusion/summary, /api/fusion/cases and /api/fusion/drawing-checks; POST /api/fusion/cases/{id} to decide, .../fuse to ask the agent again.",
      jobs: "The fusion job (keys, rules, then the agents) after each rebuild; the parse task reads every drawing with ai_parse_document.",
      ai: "Two agents on the balanced Foundation Model, each answering in JSON with the equipment, its confidence and why: the drawing agent and the records agent.", cdf: "Reviewers' decisions flow back to the lakehouse (schema lb_atlas)." } },
  "#/ingestion": { title: "How each source would be ingested", what: "The production path for every source system behind the Asset 360 view. A description only: in the demo each source is generated onto the landing volume.",
    uses: { sources: "Every engineering and OT source system.", lakeflow: "Lakeflow Connect, Auto Loader, Zerobus and Delta Sharing, as the page describes.", uc: "Volumes for the files, the medallion and the fusion tables." } },
  "#/scene": { title: "Site view", what: "A 3D view of the site built to scale from the twin, with the lineworker who walks to an asset and explains it. A node of the national grid (another company's substation or a power station) opens here too, built from the grid marts.",
    uses: { uc: "The network marts for the site, its assets and their state; the grid marts for a node of the national grid.", lakebase: "The served marts in Lakebase.", api: "GET /api/scene/{kind}/{id} for the site; POST /api/scene/speech for what the lineworker says.",
      ai: "The fast model writes the lineworker's lines from the asset's facts; Merge a P&ID reads the DEXPI export from the volume and places its items on the models.",
      lakeflow: "The engineering register and the P&ID items (pipelines/engineering.py) for Site 360 and the P&ID merge." } },
};
// the Asset 360 window (asset360.js) opens over any screen; its own ? button shows this
export const A360_BEHIND = { title: "Asset 360", what: "The engineering view of one asset or site, one level at a time, assembled from every source system after fusion: a site's switchyard, a piece of plant's bay and the components around it, drawn from the register; the issued drawings it is on from ProjectWise (single line diagrams with hotspots from their CAD extract, P&IDs with hotspots from their DEXPI items); details (register, pictures, documents, sources); condition (oil laboratory, thermography), work and faults (SAP PM), safety (HSE), the site (property and environment registers), finance (SAP FI-AA) and protection. Each level shows only its own records. Job packages are written by a Foundation Model from the same records; every asset's summary is a button in its drawer.",
  uses: { sources: "SAP PM and FI-AA, ProjectWise, Smart P&ID, ADMS, IEC 61850, LIMS, thermal and drone exports, HSE, protection settings, PowerFactory, GIS and property registers.",
    lakeflow: "pipelines/engineering.py: bronze to gold for every source; the fusion job links each record to its equipment.", uc: "gld_eng_equipment, gld_eng_record, gld_eng_document, gld_eng_hotspot, gld_eng_site and the fusion tables; the files on the landing volume.",
    sync: "The gld_eng_* marts in the serving schema.", lakebase: "The marts, and atlas.asset_brief (the asset summaries), atlas.job_package, atlas.fusion_decision and atlas.pid_merge for what people make and decide.",
    api: "GET /api/a360/{id} and its panels (diagram, drawings, records, documents); GET /api/doc/{number}/{revision}; GET /api/file streams drawings and pictures from the volume (read only).",
    ai: "Plan a job: the planning model, answering in JSON that cites the records. The Asset Summary (in every asset's drawer) is the balanced model's.", genie: "Ask Genie opens the engineering Genie space: every engineering mart with the network context (a space holds 50 tables, so it has its own).", cdf: "Briefs, packages and decisions flow back to the lakehouse." } };

// the zoom out (zoom.js), in the 3D and LiDAR views and on its own route; its ? button shows this
export const ZOOM_BEHIND = { title: "Zoom out", what: "From any asset up through the network that supplies it to the national grid: the street and its feeder, the zone substation and its sub-transmission circuits, the transmission substation and its 132 kV circuits, the bulk supply point where our network meets Transgrid's 330 kV network, the state's 500 and 330 kV grid with its power stations, and the NEM regions joined by their interconnectors. The supply path glows with current flowing towards the asset. The hand-over to and from the 3D and LiDAR views runs through their own haze (it closes in until the view is all haze and the map comes out of it, which also covers that a stylised site and the real map do not match street for street), and picking a hub or site on the map flies down into its 3D view like a drone. The vegetation view colours the same zoom by the share of spans needing cutting: spans close in, H3 cells as the view widens, then the transmission companies' easements. The national grid is modelled from public information (the AEMO Integrated System Plan, the transmission companies' planning reports, Geoscience Australia's layers): names, voltages and topology follow the real networks; locations are approximate and capacities indicative.",
  uses: { sources: "Geoscience Australia style national electricity infrastructure layers (substations, lines, power stations, GeoJSON), AEMO's regions and interconnectors (MMS ids), our transmission connection point register (TNI, loss factor, agreed maximum demand) and each transmission company's easement vegetation survey, all on the landing volume.",
    lakeflow: "pipelines/grid.py: bronze to gold for the grid sources (lines resolved to their end substations by name); pipelines/vegetation.py rolls the bays up on H3 cells at four resolutions (h3_longlatash3).", uc: "gld_grid_node, gld_grid_line, gld_grid_region, gld_grid_interconnector, gld_grid_connection, gld_grid_easement_veg, gld_veg_hex.",
    sync: "The grid marts and gld_veg_hex in the serving schema.", lakebase: "The synced marts, with the network's own (feeders, sub-transmission, transmission, bulk supply).",
    api: "GET /api/grid/context/{kind}/{id} (one asset's supply path, levels and captions); GET /api/grid/backbone, /api/grid/network and /api/grid/vegetation (the layers).",
    genie: "The engineering Genie space holds the grid marts: ask which interconnectors join New South Wales, or where our bulk supply points connect." } };

let extra = { hash: null, info: null };
export function setBehind(info) { extra = { hash: location.hash, info }; }   // what the screen shows now; cleared by the next route

function current() {
  const parts = (location.hash || "#/cc").split("/");
  for (let n = parts.length; n >= 2; n--) { const t = TEXT[parts.slice(0, n).join("/")]; if (t) return t; }
  return TEXT["#/cc"];
}

// the requests this screen has made, one row per endpoint: how many times, the latest status and time
function requests() {
  const screen = location.hash || "#/cc", by = new Map();
  for (const r of API_LOG.filter((x) => x.screen === screen)) {
    const key = `${r.method} ${r.path}`, x = by.get(key) || { ...r, n: 0 };
    by.set(key, { ...r, n: x.n + 1 });
  }
  return [...by.values()].sort((a, b) => b.at - a.at).slice(0, 12);
}

let panel = null, pinned = false, hideT = 0;
let fixed = null;   // an entry to show instead of the route's (the Asset 360 window)
export function showBehind(btn, entry) { fixed = entry; pinned = true; show(btn); fixed = null; }
function show(btn) {
  clearTimeout(hideT);
  const t = fixed || current(), uses = t.uses || {}, note = !fixed && extra.info && extra.hash === location.hash ? extra.info : null;
  if (!panel) {
    panel = h("div", { class: "behind-panel", onmouseenter: () => clearTimeout(hideT), onmouseleave: () => { if (!pinned) hideSoon(); } });
    document.body.append(panel);
  }
  const node = ([k, l, d]) => h("div", { class: `behind-node ${uses[k] || k === "ui" ? "on" : ""}`, title: d }, h("b", {}, l));
  const reqs = requests();
  panel.innerHTML = "";
  panel.append(...[h("div", { class: "behind-k" }, "Behind the scenes"), h("div", { class: "behind-t" }, t.title), h("p", {}, t.what),
    h("div", { class: "behind-flow" }, FLOW.map(node).flatMap((n, i) => i ? [h("span", { class: "behind-arrow" }, "›"), n] : [n])),
    h("div", { class: "behind-side" }, SIDE.map(node)),
    h("div", { class: "behind-uses" }, [...FLOW, ...SIDE].filter(([k]) => uses[k]).map(([k, l]) => h("div", {}, h("b", {}, l), " ", uses[k]))),
    note ? h("div", { class: "behind-note" }, h("div", { class: "behind-t" }, note.title), h("p", {}, note.what),
      (note.sources || []).length ? h("div", { class: "behind-src" }, note.sources.map(([k, v]) => h("div", {}, h("b", {}, k), " ", v))) : null,
      note.sql ? h("pre", { class: "behind-sql" }, note.sql) : null) : null,
    h("p", { class: "behind-more" }, h("a", { href: "#/ingestion" }, "How each source would be ingested in production")),
    h("div", { class: "behind-k behind-k2" }, "Requests from this screen"),
    reqs.length ? h("div", { class: "behind-reqs" }, reqs.map((r) => h("div", {}, h("span", { class: `behind-m ${r.status < 400 ? "" : "bad"}` }, r.method),
      h("span", { class: "behind-p" }, r.path), h("span", { class: "behind-ms" }, `${r.status}, ${r.ms} ms${r.n > 1 ? `, ${r.n} calls` : ""}`))))
      : h("p", { class: "behind-none" }, "No request has been recorded for this screen yet.")].filter(Boolean));
  const r = btn.getBoundingClientRect();
  panel.style.top = `${r.bottom + 8}px`;
  panel.style.right = `${Math.max(12, window.innerWidth - r.right)}px`;
  panel.classList.add("on");
}
function hide() { pinned = false; panel?.classList.remove("on"); }
function hideSoon() { clearTimeout(hideT); hideT = setTimeout(hide, 180); }

export function behindButton() {
  const b = h("button", { class: "behind-q", id: "behindBtn", "aria-label": "Behind the scenes", type: "button" }, "?");
  b.addEventListener("mouseenter", () => show(b));
  b.addEventListener("mouseleave", () => { if (!pinned) hideSoon(); });
  b.addEventListener("focus", () => show(b));
  b.addEventListener("blur", () => { if (!pinned) hideSoon(); });
  b.addEventListener("click", (e) => { e.stopPropagation(); if (pinned) hide(); else { pinned = true; show(b); } });   // a tap pins it (touch screens)
  document.addEventListener("click", (e) => { if (pinned && !panel?.contains(e.target)) hide(); });
  window.addEventListener("hashchange", hide);
  return b;
}

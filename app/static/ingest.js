// How each source would be ingested (#/ingestion): the production path for every system the Asset 360 view draws on. A description only:
// in this demo the generator writes every source, in its own shape, to the landing volume, and the pipeline reads it from there.
import { h } from "./ui.js";

const FLOW = [
  ["Source systems", ["SAP S/4HANA (PM, FI-AA, MM)", "ProjectWise (drawings, documents)", "Smart P&ID (DEXPI)", "ADMS and the network model (CIM)",
    "Substation automation (IEC 61850 SCL)", "SCADA and the historian", "Oil laboratory (LIMS)", "Thermal camera and drone software", "Safety (HSE) system",
    "Protection settings and PowerFactory", "GIS, property and environment registers"]],
  ["Ingestion", ["Lakeflow Connect (SAP, SaaS, databases)", "Delta Sharing (SAP Business Data Cloud, historian vendors)", "Auto Loader on Unity Catalog volumes (files)",
    "Zerobus (streaming telemetry)", "ai_parse_document (drawings, scanned documents)"]],
  ["Lakehouse", ["Bronze: each source as landed", "Silver: conformed equipment, records typed, free text kept", "Fusion: keys, rules, then the agents (FMAPI)",
    "Gold: the Asset 360 marts", "Unity Catalog: lineage, tags, access"]],
  ["Serving", ["Lakebase synced tables (the app reads these)", "Lakebase app tables: reviews, merges, briefs, job packages", "Change data feed back to the lakehouse",
    "The Databricks App", "Genie over the gold marts"]],
];

// system, what it holds here, the format, how it would be ingested, how often, how its records find their equipment
const ROWS = [
  ["SAP S/4HANA Plant Maintenance", "Equipment (EQUI, EQUZ), functional locations (IFLOT), classification (AUSP), orders (AUFK), notifications (QMEL, QMIH), maintenance plan calls",
    "ODP delta extracts (change mode C, U, D)", "Lakeflow Connect for SAP, or a Delta Share from SAP Business Data Cloud; applied with AUTO CDC into silver", "Every 15 minutes", "Key: equipment number (EQUNR), asset id (INVNR)"],
  ["SAP FI-AA", "Fixed assets: values, life, planned replacement", "ODP delta", "As above", "Daily", "Key: equipment number where finance holds one; the rest by rule or agent"],
  ["SAP MM (stores)", "Materials and stock per depot", "ODP delta", "As above", "Hourly", "Material number"],
  ["Bentley ProjectWise", "Drawing and document register, PDFs, renditions, CAD attribute extracts", "Register export (CSV or REST), files", "ProjectWise REST API to a volume on each check-in (a webhook), then Auto Loader (binary files) and ai_parse_document for the title blocks and labels", "On change", "Key: functional location, the drafter's equipment number on each CAD block; the drawing agent for the rest"],
  ["Smart P&ID", "P&IDs as DEXPI (Proteus XML) and the issued PDF", "DEXPI XML", "Export on issue to a volume; Auto Loader reads the XML into items and connections", "On issue", "Tag patterns (rule); unmapped items go to the P&ID merge"],
  ["ADMS and the network model", "Switching designations, normal states, the connectivity model", "CIM RDF/XML, CSV", "Scheduled export to a volume, or the ADMS API; Auto Loader", "Daily, and on each model release", "Key: mRID"],
  ["Substation automation tool", "IEC 61850 substation configuration (.scd): bays, equipment, IEDs, logical nodes", "SCL XML", "Export on change to a volume; Auto Loader (XML)", "On change", "Rule: site, bay and designation"],
  ["SCADA and the historian (OT)", "Analogs, states, top oil and load", "Historian archive, streams", "Delta Sharing from the historian vendor, or Zerobus for the live stream", "Seconds", "Key: element and tag"],
  ["Oil laboratory (LIMS)", "Dissolved gases, oil quality, furans per sample", "CSV results file per batch", "The lab's portal export (SFTP or API) to a volume; Lakeflow Connect (SFTP) and Auto Loader", "Per batch of samples", "Key: serial number; the records agent where it is mistyped"],
  ["Thermal camera software (FLIR Thermal Studio)", "Survey register, radiometric infrared images, visible photos", "CSV and JPEG", "Survey export to a volume; Auto Loader for the register, the images stay as files", "Per survey", "Rule: site and designation in the component note"],
  ["Drone survey software (DJI Terra)", "Site obliques and top-down mosaics", "JPEG, GeoTIFF", "Export to a volume", "Per flight", "Rule: site name and GPS"],
  ["Field inspection app", "Site and asset photos", "JPEG and metadata", "The app writes them itself (Lakebase and the volume)", "As taken", "The asset the inspector chose"],
  ["Safety (HSE) system", "Incidents, near misses, lessons", "Records, often free text", "Lakeflow Connect where the HSE system is a supported SaaS (for example ServiceNow or Salesforce), else a scheduled export", "Daily", "Rule where a designation is given; the records agent for the rest (review queue)"],
  ["Protection settings database", "Applied relay settings and versions", "Export or API", "Scheduled export to a volume; Auto Loader", "On change", "Rule: site code, designation and REL"],
  ["DIgSILENT PowerFactory", "Fault levels, voltages and loading per bus and scenario", "Study result exports", "Export on each study; Auto Loader", "Per study", "Rule: site code and bus name"],
  ["GIS (Esri ArcGIS)", "Sites, lines, environmental features", "Feature services, GeoPackage, GeoJSON", "Lakeflow Connect or the ArcGIS partner integration; spatial types in silver", "Daily", "GIS feature id; site name for the environmental layers"],
  ["Property and approvals registers", "Title, zoning, constraints, road occupancy permits", "CSV, council and state datasets", "Scheduled downloads to a volume", "Monthly", "Key: lot and plan; rule: address or site name"],
];

export function ingestion() {
  const view = document.querySelector("#view");
  view.innerHTML = "";
  view.append(h("div", { class: "ing" },
    h("div", { class: "screen-h" }, h("h1", {}, "How each source would be ingested"),
      h("span", { class: "q" }, "The production path for every system behind the Asset 360 view. In this demo each source is generated, in its own shape, onto the landing volume; nothing on this page runs.")),
    h("div", { class: "ing-flow" }, FLOW.map(([t, xs]) => h("div", { class: "ing-col" }, h("h4", {}, t), xs.map((x) => h("div", {}, x))))),
    h("div", { class: "card" }, h("h3", {}, "Source by source"),
      h("div", { class: "scroll" }, h("table", { class: "t" }, h("thead", {}, h("tr", {}, ["System", "What it holds", "Format", "How it would be ingested", "How often", "How its records find their equipment"].map((x) => h("th", {}, x)))),
        h("tbody", {}, ROWS.map((r) => h("tr", {}, r.map((c, i) => h("td", {}, i === 0 ? h("b", {}, c) : c)))))))),
    h("div", { class: "card" }, h("h3", {}, "Fusion: one asset across every system"),
      h("p", {}, "Each record is linked to its equipment in the lakehouse after silver: first by key (an id both systems hold), then by rule (a pattern in the text, such as a site and an operating designation), then by two agents on Foundation Model APIs for what is left. The drawing agent reconciles drawings with the register (a drafting slip in a tag, a device drawn but removed); the records agent links free text (a mistyped serial number, a finance asset without an equipment number, an incident described by its location). Each agent answers with the equipment, its confidence and why, as a JSON object."),
      h("p", {}, "Confident links are made; the rest go to a review queue in the app. Reviewers' decisions are written to Lakebase and flow back to the lakehouse through the change data feed, so the next batch run keeps them. On demand, the agent can look at any case again from the app."),
      h("p", { class: "muted small" }, "In this demo the fusion runs as a job after each rebuild (keys and rules in Python, the agents through the serving endpoint), and the generator's record of every true link checks it. ",
        h("a", { href: "#/assets/fusion" }, "See the fusion results."))),
    h("div", { class: "card" }, h("h3", {}, "Serving and governance"),
      h("p", {}, "Gold marts are synced into Lakebase, which the app reads; files (drawings, P&IDs, pictures) are read from the volume through the app's read-only volume resource. Unity Catalog holds the lineage from each gold column back to its source file, and the tags and access rules; Genie answers questions over the same gold marts."))));
}

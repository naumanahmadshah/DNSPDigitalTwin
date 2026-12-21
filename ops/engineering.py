"""Engineering jobs: read the drawings, and fuse every engineering record with the equipment it is about.

  engineering.py parse --catalog C --schema S --warehouse W --root /Volumes/C/S/landing
      Creates the fusion tables if they are missing (fus_*: gold reads them, so they exist before the medallion first runs), then runs
      the document parser (ai_parse_document) over every drawing rendition (single line diagrams and P&IDs) into brz_edms_parsed, on the
      SQL warehouse. If the workspace cannot run the parser the table is left empty and the drawing agent works from the CAD extract.
  engineering.py fuse --catalog C --schema S --endpoint E --root /Volumes/C/S/landing [--sources lims,thermal,...]
      Links every record of the engineering sources to its equipment. Keys first (an id both systems hold: the SAP equipment number,
      a serial number, a land title, the drafter's equipment number on a CAD block), then rules (a pattern in the text: a site name and an
      operating designation, a relay name, a bus name), then the two agents on Foundation Model APIs for what is left:
        the drawing agent   drawing symbols without an equipment number (a drafting slip in the tag, or a device drawn but since removed)
        the records agent   records whose text does not settle it (a mistyped serial number, a finance asset without an equipment number,
                            an incident described by its location)
      Each agent sees the record and the candidates the rules narrowed it to, and answers with the equipment, its confidence and why
      (a JSON reply). Confident answers are linked; the rest go to the review queue (fus_case). Every link is checked against
      the generator's ground truth where there is one, for the fusion summary. Writes fus_link, fus_case, fus_run, fus_designation and
      fus_drawing_check.
"""
import argparse
import datetime as dt
import difflib
import json
import os
import re
import struct
import time
import uuid
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

SOURCES = {"lims": "Oil laboratory (LIMS)", "thermal": "Thermography", "incident": "Safety incidents (HSE)", "finance": "Fixed assets (SAP FI-AA)",
           "protection": "Protection settings", "study": "Power system studies", "environment": "Environment and approvals",
           "media": "Pictures (inspection, drone, thermal)", "document": "Documents (ProjectWise)", "drawing": "Drawings (CAD extract)",
           "pid": "P&IDs (DEXPI)"}
LINK_AT, REVIEW_AT = 0.8, 0.5   # agent confidence: linked at or above LINK_AT, reviewed down to REVIEW_AT, unmatched below

# ---------------------------------------------------------------------------------------------- the fusion tables
TABLES = {
    "fus_link": ("Fusion links: every engineering record linked to the equipment (or site) it is about, how the link was made and how sure it is.", [
        ("source", "STRING", "Source system key: lims, thermal, incident, finance, protection, study, environment, media, document, drawing or pid."),
        ("record_id", "STRING", "Record id in its source system."), ("equipment_id", "STRING", "Equipment (or site) the record is linked to."),
        ("method", "STRING", "key (an id both systems hold), rule (a pattern in the text), agent (a Foundation Model agent) or manual (a reviewer)."),
        ("confidence", "DOUBLE", "Confidence of the link, 0 to 1."), ("agent", "STRING", "The agent that made or proposed the link, if any."),
        ("rationale", "STRING", "Why: the key, the rule, or the agent's reasoning."),
        ("status", "STRING", "linked, review (in the review queue) or no_match."), ("run_id", "STRING", "Fusion run."),
        ("linked_at", "TIMESTAMP", "When the link was made.")]),
    "fus_case": ("Fusion review queue: records an agent linked with less confidence, or could not link, with the candidates it weighed.", [
        ("case_id", "STRING", "Case id."), ("source", "STRING", "Source system key."), ("source_label", "STRING", "Source system."),
        ("record_id", "STRING", "Record id in its source system."), ("record_text", "STRING", "The record as the source system holds it."),
        ("site_id", "STRING", "Site the rules placed the record at, if any."), ("proposed_equipment_id", "STRING", "The agent's proposal, if any."),
        ("proposed_name", "STRING", "The proposed equipment's name."), ("confidence", "DOUBLE", "The agent's confidence, 0 to 1."),
        ("agent", "STRING", "The agent."), ("rationale", "STRING", "The agent's reasoning."),
        ("candidates", "STRING", "The candidates the agent weighed (JSON: id and description)."), ("status", "STRING", "open."),
        ("run_id", "STRING", "Fusion run."), ("created_at", "TIMESTAMP", "When the case was raised.")]),
    "fus_run": ("Fusion run summary per source system: records, links by key, rule and agent, cases for review, unmatched, and how many links the "
                "generator's ground truth confirms.", [
        ("run_id", "STRING", "Fusion run."), ("source", "STRING", "Source system key."), ("source_label", "STRING", "Source system."),
        ("records", "BIGINT", "Records in the source."), ("by_key", "BIGINT", "Linked by key."), ("by_rule", "BIGINT", "Linked by rule."),
        ("by_agent", "BIGINT", "Linked by an agent (confident)."), ("for_review", "BIGINT", "In the review queue."),
        ("unmatched", "BIGINT", "Not linked."), ("checked", "BIGINT", "Links with a ground truth to check against."),
        ("correct", "BIGINT", "Links the ground truth confirms."), ("agent_calls", "BIGINT", "Foundation Model calls made."),
        ("model", "STRING", "Foundation Model endpoint the agents used."), ("started_at", "TIMESTAMP", "Run start."), ("finished_at", "TIMESTAMP", "Run end.")]),
    "fus_designation": ("Operating designations read from the drawings for equipment ADMS has no designation for (the gap the drawing fusion closes).", [
        ("equipment_id", "STRING", "Equipment."), ("designation", "STRING", "Operating designation as the drawing shows it."),
        ("document_number", "STRING", "Drawing."), ("revision", "STRING", "Drawing revision."), ("method", "STRING", "key (the CAD block carries the "
                                                                                                                 "equipment number) or agent."),
        ("confidence", "DOUBLE", "Confidence, 0 to 1.")]),
    "fus_drawing_check": ("Drawing against the register: what the drawing agent found on each single line diagram that differs from the register.", [
        ("document_number", "STRING", "Drawing."), ("revision", "STRING", "Revision."), ("site_id", "STRING", "Site."), ("feeder_id", "STRING", "Feeder, for feeder drawings."),
        ("check_type", "STRING", "designation_differs, not_in_register or missing_on_drawing."), ("check_label", "STRING", "The finding in words."),
        ("tag", "STRING", "Tag on the drawing."), ("equipment_id", "STRING", "Equipment in the register, where there is one."),
        ("detail", "STRING", "What the agent concluded, and why."), ("x0", "DOUBLE", "Box on the drawing (fraction of the picture), left."),
        ("y0", "DOUBLE", "Top."), ("x1", "DOUBLE", "Right."), ("y1", "DOUBLE", "Bottom.")]),
}


def ensure_tables(sql, fq):
    for name, (comment, cols) in TABLES.items():
        body = ", ".join(f"{c} {t} COMMENT '{d.replace(chr(39), chr(39) * 2)}'" for c, t, d in cols)
        sql(f"CREATE TABLE IF NOT EXISTS {fq(name)} ({body}) COMMENT '{comment.replace(chr(39), chr(39) * 2)}'")


# ---------------------------------------------------------------------------------------------- parse
def _png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    return struct.unpack(">II", head[16:24]) if head[:8] == b"\x89PNG\r\n\x1a\n" else (None, None)


def parse(a):
    from databricks.sdk import WorkspaceClient
    w = WorkspaceClient()
    fq = lambda t: f"`{a.catalog}`.`{a.schema}`.{t}"

    def sql(stmt, wait=True):
        r = w.statement_execution.execute_statement(warehouse_id=a.warehouse, statement=stmt, wait_timeout="0s")
        while wait:
            s = w.statement_execution.get_statement(r.statement_id)
            st = s.status.state.value
            if st not in ("PENDING", "RUNNING"):
                if st != "SUCCEEDED":
                    raise RuntimeError(f"{st}: {s.status.error.message if s.status.error else ''}")
                return s
            time.sleep(4)
    ensure_tables(sql, fq)
    pngs = []
    for sub in ("edms/sld", "edms/pid"):
        d = os.path.join(a.root, sub)
        for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            m = re.match(r"(DN-[A-Z]+-[A-Z0-9-]+?)_rev_([A-Z0-9]+)\.png$", f)
            if m:
                pngs.append((os.path.join(d, f), m.group(1), m.group(2), *_png_size(os.path.join(d, f))))
    print(f"{len(pngs)} drawing renditions to parse", flush=True)
    sizes = ", ".join(f"('{p}', '{n}', '{r}', {wd or 'NULL'}, {ht or 'NULL'})" for p, n, r, wd, ht in pngs) or "('', '', '', NULL, NULL)"
    cols = ("path STRING COMMENT 'Rendition file on the landing volume', document_number STRING COMMENT 'Drawing number', "
            "revision STRING COMMENT 'Revision', width_px INT COMMENT 'Picture width, pixels', height_px INT COMMENT 'Picture height, pixels', "
            "parsed STRING COMMENT 'ai_parse_document output (version 2.0) as JSON: elements with type, content, bounding box and description', "
            "parsed_at TIMESTAMP COMMENT 'When it was parsed'")
    comment = "COMMENT 'Drawing renditions as the document parser (ai_parse_document) read them: one row per drawing revision.'"
    t0 = time.time()
    sql(f"CREATE OR REPLACE TABLE {fq('brz_edms_parsed')} ({cols}) {comment}")   # the table first (a replace-as-select cannot carry the comments)
    try:
        sql(f"""INSERT INTO {fq('brz_edms_parsed')}
          WITH s AS (SELECT * FROM VALUES {sizes} AS t(path, document_number, revision, width_px, height_px)),
          f AS (SELECT replace(path, 'dbfs:', '') path, content FROM read_files('{a.root}/edms/', format => 'binaryFile', pathGlobFilter => '*.png',
                                                                                   recursiveFileLookup => true))
          SELECT s.path, s.document_number, s.revision, cast(s.width_px AS INT), cast(s.height_px AS INT),
                 to_json(ai_parse_document(f.content, map('version', '2.0'))) parsed, current_timestamp() parsed_at
          FROM s JOIN f ON f.path = s.path""")
        print(f"parsed in {time.time() - t0:.0f}s", flush=True)
    except Exception as e:  # noqa: BLE001 - the parser is optional: the drawing agent still has the CAD extract
        print(f"The document parser did not run ({str(e)[:300]}); brz_edms_parsed is left empty.", flush=True)


# ---------------------------------------------------------------------------------------------- matching helpers
def norm(s):
    return re.sub(r"[^A-Z0-9]+", " ", (s or "").upper()).strip()


def compact(s):
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


SITE_WORDS = re.compile(r"\b(ZONE SUBSTATION|TRANSMISSION SUBSTATION|SUBSTATION|ZS|TS)\b")
DESIG = re.compile(r"\b((?:CB|QS|RC|SW|NOT|IS|FS|CAP|STX|DC|FPS|OSP)-[0-9]{1,4}|T[0-9])\b")


class Index:
    """The equipment register, indexed the ways the records refer to it."""

    def __init__(self, equipment, sites, extra_desig):
        self.eq = {e["equipment_id"]: e for e in equipment}
        self.sites = {s["site_id"]: s for s in sites}
        self.site_base = {SITE_WORDS.sub("", norm(s["name"])).strip(): s for s in sites}
        self.site_code = {s["site_code"]: s for s in sites}
        self.kids = defaultdict(list)
        self.by_desig = defaultdict(list)
        self.serial = {}
        self.by_model = defaultdict(list)
        self.legacy = {}
        self.by_class = defaultdict(list)
        for e in equipment:
            if e.get("legacy_tag"):
                self.legacy[(e.get("site_id"), compact(e["legacy_tag"]))] = e
            if e.get("site_id") and not e.get("parent_id"):
                self.by_class[(e["site_id"], e.get("eq_class"))].append(e)
            if e.get("parent_id"):
                self.kids[e["parent_id"]].append(e)
            d = e.get("adms_designation") or extra_desig.get(e["equipment_id"])
            e["designation"] = d
            if d and e.get("site_id"):
                self.by_desig[(e["site_id"], compact(d))].append(e)
            if e.get("eq_class") == "TRANSFORMER":
                self.by_desig[(e["site_id"], compact("T" + e["equipment_id"][-1]))].append(e)
                if e.get("serial_number"):
                    self.serial[compact(e["serial_number"])] = e
            if e.get("model"):
                self.by_model[compact(e["model"])].append(e)

    def site(self, text):
        """The site a free-text site reference means: (site, how) or (None, None)."""
        t = norm(text)
        base = SITE_WORDS.sub("", t).strip()
        if base in self.site_base:
            return self.site_base[base], "name"
        for k, s in self.site_base.items():
            if base.startswith(k + " ") or base == k:
                return s, "name"
        head = t.split(" ")[0] if t else ""
        if head in self.site_code:
            return self.site_code[head], "code"
        m = difflib.get_close_matches(base, list(self.site_base), n=1, cutoff=0.86)
        return (self.site_base[m[0]], "fuzzy") if m else (None, None)

    def find(self, site_id, desig):
        return list({e["equipment_id"]: e for e in self.by_desig.get((site_id, compact(desig)), [])}.values())

    def child(self, e, suffix):
        return self.eq.get(f"{e['equipment_id']}-{suffix}")

    def describe(self, e):
        s = self.sites.get(e.get("site_id")) or {}
        bits = [f"{e.get('eq_class_label') or e.get('eq_class')}", e.get("designation") and f"designation {e['designation']}",
                s.get("name"), e.get("bay") and f"bay {e['bay']}", e.get("feeder_id") and f"feeder {e['feeder_id']}",
                e.get("serial_number") and f"serial {e['serial_number']}", e.get("model") and f"model {e['model']}",
                e.get("install_year") and f"installed {e['install_year']}", e.get("legacy_tag") and f"legacy tag {e['legacy_tag']}"]
        return ", ".join(b for b in bits if b)


def link(record_id, eid, method, conf, rationale, agent=None, status="linked"):
    return dict(record_id=record_id, equipment_id=eid, method=method, confidence=round(float(conf), 3), rationale=rationale, agent=agent, status=status)


def ask_case(record_id, text, site_id, candidates, agent, hint=""):
    return dict(record_id=record_id, text=text, site_id=site_id, candidates=[c for c in dict.fromkeys(candidates) if c], agent=agent, hint=hint)


# ---------------------------------------------------------------------------------------------- the rules, per source
def fuse_lims(ix, rows):
    out, ask = [], []
    for r in rows:
        rid, sn = r["lab_sample_no"], compact(r["serial_number_as_written"])
        e = ix.serial.get(sn)
        if e:
            out.append(link(rid, e["equipment_id"], "key", 1.0, f"Serial number {r['serial_number_as_written']} is the transformer's serial number."))
            continue
        ref = norm(r["client_reference"])
        site, _ = ix.site(re.sub(r"\b(T[0-9]|TRANSFORMER [0-9])\b.*$", "", ref))
        n = re.search(r"\bT([0-9])\b|TRANSFORMER ([0-9])", ref)
        tx = ix.find(site["site_id"], f"T{n.group(1) or n.group(2)}") if site and n else []
        if len(tx) == 1:
            ratio = difflib.SequenceMatcher(None, sn, compact(tx[0].get("serial_number"))).ratio()
            if ratio >= 0.7:
                out.append(link(rid, tx[0]["equipment_id"], "rule", 0.92, f"Client reference '{r['client_reference']}' names the transformer; the serial number "
                                f"as written ({r['serial_number_as_written']}) is one or two characters off {tx[0]['serial_number']}."))
                continue
        near = difflib.get_close_matches(sn, list(ix.serial), n=4, cutoff=0.6)
        cands = [t["equipment_id"] for t in tx] + [ix.serial[k]["equipment_id"] for k in near]
        if site and not cands:
            cands = [e["equipment_id"] for e in ix.eq.values() if e.get("site_id") == site["site_id"] and e.get("eq_class") == "TRANSFORMER"]
        ask.append(ask_case(rid, f"Oil sample {rid} from {r['laboratory']}: client reference '{r['client_reference']}', serial number as written "
                                 f"'{r['serial_number_as_written']}', sampled {r['sample_date']} at the {r['sample_point']}.",
                            site and site["site_id"], cands, "records"))
    return out, ask


PREFIX_CLASS = {"STX": "STATION_TRANSFORMER", "DC": "DC_SYSTEM", "FPS": "FIRE_SYSTEM", "OSP": "OIL_SEPARATOR", "CAP": "CAPACITOR_BANK"}


def _component(ix, site, text):
    """The equipment a thermographer's or photographer's component note means, at a site: (equipment, why) or (None, candidates)."""
    t = (text or "").upper()
    if site:   # a pre-2015 tag, as old records and drawings wrote it
        for k in {compact(t), compact(t.split(" (")[0])}:
            e = ix.legacy.get((site["site_id"], k))
            if e:
                return e, f"'{text}' is the pre-2015 tag of {e['equipment_id']} (equipment installation, technical id)"
    m = DESIG.search(t)
    if not m:
        return None, []
    d = m.group(1)
    pre = d.split("-")[0]
    if site and pre in PREFIX_CLASS and not ix.find(site["site_id"], d):
        one = ix.by_class.get((site["site_id"], PREFIX_CLASS[pre]), [])
        if len(one) == 1:
            return one[0], f"{d} is the site's only {PREFIX_CLASS[pre].lower().replace('_', ' ')}, {one[0]['equipment_id']}"
    hits = ix.find(site["site_id"], d) if site else []
    if not hits and site:   # a feeder device: designations are unique within the site, including its feeders
        hits = [e for e in ix.eq.values() if e.get("site_id") == site["site_id"] and compact(e.get("designation")) == compact(d)]
    if len(hits) != 1:
        return None, [h["equipment_id"] for h in hits]
    e = hits[0]
    if e.get("eq_class") == "TRANSFORMER" and "BUSHING" in t:
        b = ix.child(e, "BSH-HV" if "HV" in t else "BSH-LV")
        if b:
            return b, f"{d} is {e['equipment_id']}; '{'HV' if 'HV' in t else 'LV'} bushing' is its bushing component"
    return e, f"{d} is the operating designation of {e['equipment_id']} at {site['name']}"


def fuse_thermal(ix, rows):
    out, ask = [], []
    for r in rows:
        site, _ = ix.site(r["site_text"])
        e, why = _component(ix, site, r["component_text"]) if site else (None, [])
        if e:
            out.append(link(r["record_id"], e["equipment_id"], "rule", 0.95, f"Site '{r['site_text']}' is {site['name']}; {why}."))
        else:
            cands = why or ([x["equipment_id"] for x in ix.eq.values() if site and x.get("site_id") == site["site_id"]
                             and x.get("eq_class") in ("CIRCUIT_BREAKER", "ISOLATOR", "RECLOSER", "BUSHING", "CAPACITOR_BANK")][:12])
            ask.append(ask_case(r["record_id"], f"Thermography finding {r['record_id']} at '{r['site_text']}', {r['survey_date']}: component '{r['component_text']}', "
                                                f"{r['max_temp_c']} C, rise {r['delta_t_c']} C.", site and site["site_id"], cands, "records"))
    return out, ask


def fuse_incident(ix, rows):
    out, ask = [], []
    for r in rows:
        site, _ = ix.site(r["site_text"])
        e, why = _component(ix, site, r["asset_reference"]) if site else (None, [])
        if e:
            out.append(link(r["incident_no"], e["equipment_id"], "rule", 0.93, f"Asset reference '{r['asset_reference']}' at {site['name']}: {why}."))
            continue
        fm = re.search(r"FEEDER ([0-9]+)", (r["location_text"] or "").upper())
        feeder = f"{site['site_code']}-F{int(fm.group(1)):02d}" if site and fm else None
        job = (r["job_type"] or "").lower()
        fits = (("RECLOSER", "GAS_SWITCH") if "pole" in job else ("RECLOSER",) if "recloser" in job else ("GAS_SWITCH", "RECLOSER") if "line" in job or "third" in job
                else ("TRANSFORMER",) if "oil" in job else ("CAPACITOR_BANK",) if "capacitor" in job else ("CIRCUIT_BREAKER", "ISOLATOR", "TRANSFORMER"))
        cands = [x["equipment_id"] for x in ix.eq.values() if feeder and x.get("feeder_id") == feeder and not x.get("parent_id") and x.get("eq_class") in fits]
        if not cands and site:
            cands = [x["equipment_id"] for x in ix.eq.values() if x.get("site_id") == site["site_id"] and not x.get("parent_id") and x.get("eq_class") in fits
                     and not x.get("feeder_id")]
        if len(cands) == 1:
            out.append(link(r["incident_no"], cands[0], "rule", 0.8, f"No asset reference; the location ('{r['location_text']}') and the job ({r['job_type']}) leave one "
                                                                     f"candidate, {cands[0]}."))
            continue
        ask.append(ask_case(r["incident_no"], f"Safety incident {r['incident_no']} on {r['event_date']} at '{r['site_text']}', location '{r['location_text']}', "
                                              f"asset reference '{r['asset_reference'] or 'none'}', during {r['job_type']}: {r['event_type']}. {r['description']} "
                                              f"Cause: {r['cause']}.", site and site["site_id"], cands, "records",
                            hint="Without an asset reference, prefer the device whose job and class fit the event; say so if it is a guess."))
    return out, ask


def fuse_finance(ix, rows):
    out, ask = [], []
    for r in rows:
        if r["equipment_id_by_key"]:
            out.append(link(r["asset_no"], r["equipment_id_by_key"], "key", 1.0, f"Equipment number {r['sap_equnr']} is on the fixed asset."))
            continue
        site, _ = ix.site(r["site_text"])
        e, why = _component(ix, site, r["asset_text"]) if site else (None, [])
        if e:
            out.append(link(r["asset_no"], e["equipment_id"], "rule", 0.88, f"Asset text '{r['asset_text']}': {why}."))
        elif site and re.search(r"CIVIL|SITE|LAND|BUILDING|GROUP", (r["asset_text"] or "").upper() + " " + (r["asset_class"] or "")) and not DESIG.search((r["asset_text"] or "").upper()):
            out.append(link(r["asset_no"], site["site_id"], "rule", 0.85, f"A site-level asset ({r['asset_class']}: '{r['asset_text']}') of {site['name']}."))
        else:
            cands = why or [x["equipment_id"] for x in ix.eq.values() if site and x.get("site_id") == site["site_id"] and not x.get("parent_id")][:14]
            ask.append(ask_case(r["asset_no"], f"Fixed asset {r['asset_no']} class {r['asset_class']}: '{r['asset_text']}', site '{r['site_text']}', capitalised "
                                               f"{r['capitalised_on']}, replacement cost {r['replacement_cost_aud']} AUD; no equipment number.",
                                site and site["site_id"], cands + ([site["site_id"]] if site else []), "records",
                                hint="A site-level asset (civil works, the site as a whole) links to the site id."))
    return out, ask


def fuse_protection(ix, rows):
    out, ask = [], []
    for r in rows:
        t = norm(r["relay_text"])
        site = ix.site_code.get(t.split(" ")[0]) if t else None
        e, why = _component(ix, site, r["relay_text"]) if site else (None, [])
        if e:
            rel = ix.child(e, "REL") or ix.child(e, "87T") or e
            out.append(link(r["record_id"], rel["equipment_id"], "rule", 0.97, f"Relay '{r['relay_text']}': site code {site['site_code']}, {why}; the relay is its "
                                                                              f"protection relay component."))
        else:
            ask.append(ask_case(r["record_id"], f"Relay setting: relay '{r['relay_text']}' ({r['relay_model']}), {r['ansi_code']} {r['function']}: {r['setting']}.",
                                site and site["site_id"], why, "records"))
    return out, ask


def fuse_study(ix, rows):
    out, ask = [], []
    for r in rows:
        t = norm(r["bus_text"])
        site = ix.site_code.get(t.split(" ")[0]) if t else None
        m = re.search(r"([0-9]+) ?KV BUS ?([A-Z])?", t)
        hits = []
        if site and m:
            hits = ix.find(site["site_id"], f"{m.group(1)} kV BUS {m.group(2)}" if m.group(2) else f"{m.group(1)} kV BUS")
        if len(hits) == 1:
            out.append(link(r["record_id"], hits[0]["equipment_id"], "rule", 0.96, f"Bus '{r['bus_text']}' is {hits[0]['equipment_id']} ({hits[0]['designation']})."))
        else:
            cands = [x["equipment_id"] for x in ix.eq.values() if site and x.get("site_id") == site["site_id"] and x.get("eq_class") == "BUSBAR"]
            ask.append(ask_case(r["record_id"], f"Study result {r['study_id']} ({r['tool']}): bus '{r['bus_text']}', scenario '{r['scenario']}': {r['finding']}",
                                site and site["site_id"], cands, "records"))
    return out, ask


def fuse_environment(ix, rows, sites):
    out, ask = [], []
    by_lot = {compact(s.get("lot_plan")): s for s in sites if s.get("lot_plan")}
    by_addr = {compact((s.get("street_address") or "") + (s.get("suburb") or "")): s for s in sites if s.get("street_address")}
    for r in rows:
        s = by_lot.get(compact(r["lot_text"]))
        if s:
            out.append(link(r["record_id"], s["site_id"], "key", 1.0, f"Title {r['lot_text']} is the site's lot and plan in the property register."))
            continue
        a = compact((r["address_text"] or "").split(",")[0] + (re.sub(r" NSW.*$", "", (r["address_text"] or "").split(",")[-1]) if "," in (r["address_text"] or "") else ""))
        s = by_addr.get(a)
        if s:
            out.append(link(r["record_id"], s["site_id"], "rule", 0.93, f"Address '{r['address_text']}' is the site's street address."))
            continue
        s, how = ix.site(r["site_text"])
        if s:
            out.append(link(r["record_id"], s["site_id"], "rule", 0.85 if how == "name" else 0.7, f"Site name '{r['site_text']}' is {s['name']}."))
        else:
            ask.append(ask_case(r["record_id"], f"Constraint {r['record_id']}: '{r['site_text']}', {r['address_text']}, {r['lot_text']}: {r['constraint_type']}, {r['detail']}.",
                                None, list(ix.sites), "records"))
    return out, ask


def fuse_media(ix, rows):
    out, ask = [], []
    for r in rows:
        site, _ = ix.site(r["site_text"])
        if not site:
            ask.append(ask_case(r["file"], f"Picture {r['file']} ({r['media_type']}): site '{r['site_text']}', asset '{r['asset_reference']}', caption '{r['caption']}'.",
                                None, list(ix.sites), "records"))
            continue
        if r["media_type"] in ("site_photo", "drone_oblique", "drone_orthomosaic") or not r["asset_reference"]:
            out.append(link(r["file"], site["site_id"], "rule", 0.95, f"A {r['media_type'].replace('_', ' ')} of {site['name']}."))
            continue
        e, why = _component(ix, site, r["asset_reference"])
        if e:
            out.append(link(r["file"], e["equipment_id"], "rule", 0.93, f"'{r['asset_reference']}' at {site['name']}: {why}."))
        else:
            ask.append(ask_case(r["file"], f"Picture {r['file']} ({r['media_type']}, {r['source_system']}): site '{r['site_text']}', asset '{r['asset_reference']}', "
                                           f"caption '{r['caption']}'.", site["site_id"], why + [site["site_id"]], "records"))
    return out, ask


def fuse_documents(ix, docs, cad, pid_links, incidents, reports=None):
    """Documents: the register's functional location and the drawing numbering (rules), every equipment drawn on a single line diagram (the
    CAD block's equipment number, a key), the components mapped on a P&ID, datasheets by model, lessons by the incidents that cite them."""
    out = []
    seen = set()

    def add(doc, eid, method, conf, why):
        if eid and (doc, eid) not in seen:
            seen.add((doc, eid))
            out.append(link(doc, eid, method, conf, why))
    on_drawing = defaultdict(set)
    for b in cad:
        if b["equipment_id"]:
            on_drawing[f"{b['document']}/{b['revision']}"].add(b["equipment_id"])
    by_pid = defaultdict(set)
    for l in pid_links:
        if l["status"] == "linked":
            by_pid[l["record_id"].rsplit("/", 1)[0]].add(l["equipment_id"])
    lessons = defaultdict(set)
    for i in incidents:
        if i.get("lesson_no") and i.get("_equipment_id"):
            lessons[i["lesson_no"]].add(i["_equipment_id"])
    for d in docs:
        key, num, floc = d["document_key"], d["document_number"], d["functional_location"]
        if floc and (floc in ix.eq or floc in ix.sites):
            add(key, floc, "key", 1.0, f"The register files {num} against {floc}.")
        m = re.match(r"DN-(SLD|PID)-(.+?)(-FIRE)?$", num)
        if m:
            target = m.group(2)
            if target in ix.eq or target in ix.sites:
                add(key, target, "rule", 0.97, f"Drawing number {num} names {target}.")
            elif re.match(r"[A-Z]{3}-F[0-9]{2}$", target):   # a feeder drawing: its breaker and the site
                add(key, f"{target}-CB01", "rule", 0.95, f"Drawing number {num} is the feeder {target}; its feeder breaker is {target}-CB01.")
            for eid in on_drawing.get(key, ()):
                add(key, eid, "key", 1.0, f"{eid} is drawn on {num} (its equipment number is on the CAD block).")
            for eid in by_pid.get(key, ()):
                add(key, eid, "rule", 0.95, f"{eid} is an item on the P&ID {num}.")
            if m.group(3) and target in ix.sites:
                for suffix in ("FIRE", "OILSEP"):
                    add(key, f"{target}-{suffix}", "rule", 0.95, f"The site P&ID {num} is the fire protection and oil containment of {target}.")
        if d["document_type"] == "DATASHEET":
            mm = compact(num.replace("DN-DS-", ""))
            for k, es in ix.by_model.items():
                if k.startswith(mm) or mm.startswith(k[:len(mm)]) and len(mm) >= 6:
                    for e in es:
                        add(key, e["equipment_id"], "rule", 0.9, f"The datasheet {num} is for the model {e['model']}.")
        if d["document_type"] == "LESSON":
            for eid in lessons.get(num, ()):
                add(key, eid, "rule", 0.9, f"Lesson {num} came from an incident on {eid}.")
        if d["document_type"] in ("SURVEY_REPORT", "STUDY_REPORT"):   # a report covers the equipment its findings are about
            rm = re.match(r"DN-(?:THM|PSS)-(.+)$", num)
            for eid in (reports or {}).get(rm.group(1) if rm else "", ()):
                add(key, eid, "rule", 0.95, f"{num} reports a finding on {eid}.")
        if d["document_type"] in ("SURVEY_REPORT", "STUDY_REPORT") and not floc:
            sm = re.search(r"-([A-Z]{3})-[0-9]{4}", num)
            s = ix.site_code.get(sm.group(1)) if sm else None
            if s:
                add(key, s["site_id"], "rule", 0.9, f"Report {num} carries the site code {s['site_code']}.")
    return out


def fuse_drawings(ix, cad, docs):
    """CAD blocks: designations for equipment ADMS has none for (key), and the blocks without an equipment number: a drafting slip in the tag
    of a device the register holds (rule when one candidate is left, the drawing agent otherwise), or a device drawn but no longer there."""
    out, ask, desig, checks = [], [], [], []
    per_doc = defaultdict(list)
    for b in cad:
        per_doc[(b["document"], b["revision"])].append(b)
    block_class = {"CB": "CIRCUIT_BREAKER", "RC": "RECLOSER", "SW": "GAS_SWITCH", "QS": "ISOLATOR", "NOP": "NOP", "IS": "SWER_ISOLATOR", "FS": "FUSE"}
    for (doc, rev), blocks in per_doc.items():
        feeder = doc.replace("DN-SLD-", "") if re.match(r"DN-SLD-[A-Z]{3}-F[0-9]{2}$", doc) else None
        site_id = doc.replace("DN-SLD-", "") if doc.replace("DN-SLD-", "") in ix.sites else (f"ZS-{feeder[:3]}" if feeder else None)
        drawn = {b["equipment_id"] for b in blocks if b["equipment_id"]}
        for b in blocks:
            e = ix.eq.get(b["equipment_id"]) if b["equipment_id"] else None
            if e and not e.get("adms_designation") and b["tag"] and b["block"] != "DS":
                desig.append(dict(equipment_id=e["equipment_id"], designation=b["tag"].split(" (")[0], document_number=doc, revision=rev, method="key",
                                  confidence=1.0))
            if e and e.get("adms_designation") and b["tag"] and compact(b["tag"]) != compact(e["adms_designation"]) and b["block"] in block_class:
                checks.append(dict(document_number=doc, revision=rev, site_id=site_id, feeder_id=feeder, check_type="designation_differs",
                                   check_label="The drawing's tag differs from the register", tag=b["tag"], equipment_id=e["equipment_id"],
                                   detail=f"Drawn as {b['tag']}; ADMS holds {e['adms_designation']}.", x0=b["x0"], y0=b["y0"], x1=b["x1"], y1=b["y1"]))
        if not feeder:
            continue
        for b in blocks:
            if b["equipment_id"] or b["block"] not in block_class or b["block"] == "FS":
                continue
            cls = block_class[b["block"]]
            missing = [e for e in ix.eq.values() if e.get("feeder_id") == feeder and e.get("eq_class") == cls and not e.get("parent_id")
                       and e["equipment_id"] not in drawn]
            rid = f"{doc}/{rev}/{b['tag']}"
            box = dict(x0=b["x0"], y0=b["y0"], x1=b["x1"], y1=b["y1"])
            if len(missing) == 1:
                e = missing[0]
                out.append(link(rid, e["equipment_id"], "rule", 0.86, f"{b['tag']} is drawn where the register has {e['equipment_id']} "
                                f"({e.get('designation')}), the only {cls.lower().replace('_', ' ')} on {feeder} the drawing does not otherwise show: a drafting slip in the tag."))
                checks.append(dict(document_number=doc, revision=rev, site_id=site_id, feeder_id=feeder, check_type="designation_differs",
                                   check_label="Tag on the drawing differs from the register", tag=b["tag"], equipment_id=e["equipment_id"],
                                   detail=f"Drawn as {b['tag']}; the register's {e['equipment_id']} is {e.get('designation')}. Correct the drawing at its next revision.", **box))
            elif not missing:
                checks.append(dict(document_number=doc, revision=rev, site_id=site_id, feeder_id=feeder, check_type="not_in_register",
                                   check_label="Drawn, but not in the register", tag=b["tag"], equipment_id=None,
                                   detail=f"{b['tag']} has no equipment on {feeder}: drawn but since removed in the field. Remove it from the drawing.", **box))
                out.append(link(rid, None, "rule", 0.9, "No equipment in the register: drawn but since removed.", status="no_match"))
            else:
                ask.append(ask_case(rid, f"On drawing {doc} revision {rev} (feeder {feeder}), a {cls.lower().replace('_', ' ')} symbol is tagged '{b['tag']}' with no "
                                         f"equipment number, at {b['x0']:.2f} across the sheet. The feeder's devices of that class not otherwise on the drawing are "
                                         f"the candidates.", site_id, [e["equipment_id"] for e in missing], "drawing",
                                    hint="Designations are numbered along the feeder; a slip usually keeps the prefix and changes the digits."))
    return out, ask, desig, checks


PID_SUFFIX = {"MT": "", "CONS": "CONS", "OLTC": "OLTC", "RAD": "RAD", "BRTH": "BRTH"}
PID_INSTR = {"BR-101": "BUCH", "PRD-101": "PRD", "LI-101": "OLI", "TI-101": "OTI", "TI-102": "WTI", "AT-101": "DGA", "FAN-101": "FAN1", "FAN-102": "FAN2",
             "PR-101": "OLTC"}   # the tap changer's oil surge relay: the register holds it as part of the tap changer


def fuse_pid(ix, items):
    out = []
    for it in items:
        rid = f"{it['document_number']}/{it['revision']}/{it['tag']}"
        m = re.match(r"DN-PID-(.+?)(-FIRE)?$", it["document_number"])
        owner = m.group(1) if m else None
        tag = it["tag"] or ""
        if m and not m.group(2):   # a transformer's cooling and oil system
            tx = ix.eq.get(owner)
            tm = re.match(r"[A-Z]{3}-T[0-9]-([A-Z]+)$", tag)
            suffix = PID_SUFFIX.get(tm.group(1)) if tm else PID_INSTR.get(tag)
            if tx is None:
                out.append(link(rid, None, "rule", 0.5, "The P&ID's transformer is not in the register.", status="no_match"))
            elif suffix == "":
                out.append(link(rid, tx["equipment_id"], "rule", 0.99, f"{tag} is the main tank of {tx['equipment_id']}."))
            elif suffix:
                c = ix.child(tx, suffix)
                if c:
                    out.append(link(rid, c["equipment_id"], "rule", 0.97, f"{tag} ({it['description']}) is the {c.get('eq_class_label') or c['eq_class'].lower()} of "
                                                                         f"{tx['equipment_id']}."))
                else:
                    out.append(link(rid, None, "rule", 0.9, f"The P&ID shows {it['description'].lower()} ({tag}), but {tx['equipment_id']} has no such component in "
                                                            f"the register" + (" (the design has three fan groups; the unit was built with two)" if tag.startswith("FAN")
                                                                               else "") + ".", status="no_match"))
            elif tag.startswith("FAN-"):
                out.append(link(rid, None, "rule", 0.9, f"The P&ID shows a third fan group ({tag}); {tx['equipment_id']} was built with two.", status="no_match"))
            elif it["item_kind"] == "ProcessInstrumentationFunction":
                out.append(link(rid, None, "rule", 0.85, f"{it['description'] or tag} ({tag}) is an instrument the register does not hold as equipment of its own.",
                                status="no_match"))
            else:
                out.append(link(rid, None, "rule", 0.9, f"{it['description'] or tag} ({tag}) is a valve or fitting: valves and pipework are not held as equipment.",
                                status="no_match"))
        elif m:   # the site's fire protection and oil containment
            site = owner
            if re.search(r"-FW-|^DV-|^FS-|^PS-|^LT-", tag):
                out.append(link(rid, f"{site}-FIRE", "rule", 0.93, f"{tag} ({it['description']}) is part of the fire protection system {site}-FIRE."))
            elif re.search(r"-OS-|^LA-3|^V-3", tag):
                out.append(link(rid, f"{site}-OILSEP", "rule", 0.93, f"{tag} ({it['description']}) is part of the oil separator {site}-OILSEP."))
            elif re.search(r"-BUND-T([0-9])", tag):
                n = re.search(r"-BUND-T([0-9])", tag).group(1)
                out.append(link(rid, f"{site}-TX{n}" if f"{site}-TX{n}" in ix.eq else None, "rule", 0.9,
                                f"{tag} is the oil bund of transformer {n}; the bund is civil works, held against the transformer.",
                                status="linked" if f"{site}-TX{n}" in ix.eq else "no_match"))
            else:
                out.append(link(rid, None, "rule", 0.85, f"{tag} ({it['description']}) is not held as equipment.", status="no_match"))
    return out


# ---------------------------------------------------------------------------------------------- the agents (Foundation Model APIs)
AGENTS = {
    "drawing": ("Drawing agent", "You are the drawing agent of an electricity distributor's data fusion service. You reconcile engineering drawings with the "
                                 "equipment register. For one symbol on a drawing, decide which register equipment it is, or NONE if it is a device the "
                                 "register no longer holds. Weigh the tag, the symbol class, its place along the feeder and the designations of the candidates."),
    "records": ("Records agent", "You are the records agent of an electricity distributor's data fusion service. You link one record from a source system "
                                 "(laboratory, thermography, safety, finance, studies, pictures) to the one piece of equipment it is about, choosing only from "
                                 "the candidates given. Use every clue: the site, designations and tags, serial numbers (allow a typo of a character or two, "
                                 "and an old serial on a unit later re-recorded), dates against install years, the job and the text. If none fits, answer "
                                 "NONE. Be honest about your confidence: below 0.8 means a person should check it."),
}
# The reply format. Newer Claude models on Foundation Model APIs refuse structured output (it needs forced tool use) and the temperature
# parameter, and they think before they answer, so the agents ask for a JSON object in the text and read it out of the reply.
REPLY = ('Reply with only a JSON object, no other text: {"equipment_id": "<one candidate id, or NONE>", "confidence": <0 to 1>, '
         '"rationale": "<one or two sentences citing the clues>"}')


def reply_json(content):
    """The JSON object in a model's reply: the text blocks joined (reasoning blocks dropped), code fences removed, the outermost object."""
    if isinstance(content, list):
        content = "".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type", "text") == "text")
    t = re.sub(r"```(?:json)?", "", content or "").strip()
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        raise ValueError(f"no JSON object in the reply: {t[:120]}")
    return json.loads(t[a:b + 1])


def agent_prompt(ix, case):
    cands = [c for c in case["candidates"] if c in ix.eq or c in ix.sites]
    lines = [f"{i}. {c}: " + (ix.describe(ix.eq[c]) if c in ix.eq else f"the site {ix.sites[c]['name']} as a whole") for i, c in enumerate(cands, 1)]
    return cands, (f"Record ({SOURCES[case['source']]}):\n{case['text']}\n\n" + (f"Note: {case['hint']}\n\n" if case.get("hint") else "")
                   + "Candidates:\n" + ("\n".join(lines) if lines else "(none)") + "\n\nAnswer with the candidate id (or NONE), your confidence, and why.")


def call_agent(w, endpoint, system, user, tries=5):
    body = {"messages": [{"role": "system", "content": f"{system}\n\n{REPLY}"}, {"role": "user", "content": user}], "max_tokens": 2000}
    for k in range(tries):
        try:
            r = w.api_client.do("POST", f"/serving-endpoints/{endpoint}/invocations", body=body)
            return reply_json(r["choices"][0]["message"]["content"])
        except Exception as e:  # noqa: BLE001 - rate limits and transient errors: back off and retry
            if k == tries - 1:
                return {"equipment_id": "NONE", "confidence": 0.0, "rationale": f"The agent could not be reached ({str(e)[:120]})."}
            time.sleep(min(30, 2 ** k + 0.5))


def run_agents(w, endpoint, ix, cases, workers=4):
    def one(case):
        cands, user = agent_prompt(ix, case)
        if not cands:
            return case, cands, {"equipment_id": "NONE", "confidence": 0.0, "rationale": "No candidates to choose from."}, False
        return case, cands, call_agent(w, endpoint, AGENTS[case["agent"]][1], user), True
    with ThreadPoolExecutor(workers) as pool:
        return list(pool.map(one, cases))


# ---------------------------------------------------------------------------------------------- fuse
def fuse(a):
    from databricks.sdk import WorkspaceClient
    from pyspark.sql import SparkSession
    spark = SparkSession.builder.getOrCreate()
    w = WorkspaceClient()
    fq = lambda t: f"`{a.catalog}`.`{a.schema}`.{t}"
    rows = lambda t: [r.asDict() for r in spark.read.table(fq(t)).collect()]
    run_id, started = uuid.uuid4().hex[:12], dt.datetime.now(dt.timezone.utc)
    ensure_tables(lambda s: spark.sql(s), fq)
    eq = rows("slv_eng_equipment")
    labels = {r["code"]: r["label"] for r in spark.read.table(fq("ref_label")).where("domain = 'eq_class'").collect()}
    for e in eq:
        e["eq_class_label"] = labels.get(e["eq_class"], e["eq_class"])
    sites = rows("slv_eng_site")
    cad = rows("slv_eng_cad_block")
    docs = rows("slv_eng_document")
    want = set((a.sources or ",".join(SOURCES)).split(","))
    # drawings first: their designations fill the ADMS gaps the other rules match on
    d_links, d_ask, desig, checks = fuse_drawings(Index(eq, sites, {}), cad, docs)
    ix = Index(eq, sites, {d["equipment_id"]: d["designation"] for d in desig})
    results = {"drawing": (d_links, d_ask)}
    srcs = {"lims": (fuse_lims, "slv_eng_oil_sample"), "thermal": (fuse_thermal, "slv_eng_thermal_finding"), "incident": (fuse_incident, "slv_eng_incident"),
            "finance": (fuse_finance, "slv_eng_fixed_asset"), "protection": (fuse_protection, "slv_eng_protection_setting"),
            "study": (fuse_study, "slv_eng_study_result"), "media": (fuse_media, "slv_eng_media")}
    counts = {"drawing": len([b for b in cad if not b["equipment_id"] and b["block"] in ("CB", "RC", "SW", "QS", "NOP", "IS")])}   # symbols without a number
    data = {}
    for k, (fn, t) in srcs.items():
        data[k] = rows(t)
        counts[k] = len(data[k])
        results[k] = fn(ix, data[k])
    env = rows("slv_eng_site_constraint")
    counts["environment"] = len(env)
    results["environment"] = fuse_environment(ix, env, sites)
    pid = rows("slv_eng_pid_item")
    counts["pid"] = len(pid)
    results["pid"] = (fuse_pid(ix, pid), [])
    # the agents, on everything the keys and rules left
    cases = [dict(c, source=k) for k, (_, ask) in results.items() if k in want for c in ask]
    print(f"rules done; {len(cases)} records for the agents ({endpoint_note(a)})", flush=True)
    answers = run_agents(w, a.endpoint, ix, cases) if a.endpoint and cases else [(c, [], {"equipment_id": "NONE", "confidence": 0, "rationale": "No agent."}, False)
                                                                                   for c in cases]
    calls = defaultdict(int)
    case_rows = []
    agent_links = defaultdict(list)
    for case, cands, ans, called in answers:
        calls[case["source"]] += 1 if called else 0
        eid = ans.get("equipment_id") if ans.get("equipment_id") in cands else None
        conf = float(ans.get("confidence") or 0)
        name = AGENTS[case["agent"]][0]
        status = "linked" if eid and conf >= LINK_AT else "review" if eid and conf >= REVIEW_AT else "no_match"
        agent_links[case["source"]].append(link(case["record_id"], eid, "agent", conf, ans.get("rationale") or "", agent=name, status=status))
        if status != "linked":
            case_rows.append(dict(case_id=f"FC-{uuid.uuid5(uuid.NAMESPACE_URL, case['source'] + case['record_id']).hex[:10]}", source=case["source"],
                                  source_label=SOURCES[case["source"]], record_id=case["record_id"], record_text=case["text"], site_id=case.get("site_id"),
                                  proposed_equipment_id=eid, proposed_name=(ix.describe(ix.eq[eid]) if eid in ix.eq else ix.sites.get(eid, {}).get("name")) if eid else None,
                                  confidence=round(conf, 3), agent=name, rationale=ans.get("rationale"),
                                  candidates=json.dumps([dict(id=c, description=ix.describe(ix.eq[c]) if c in ix.eq else ix.sites[c]["name"]) for c in cands]),
                                  status="open", run_id=run_id, created_at=dt.datetime.now(dt.timezone.utc)))
    # incidents carry their lesson: the lesson documents follow the incident's equipment
    inc_eq = {l["record_id"]: l["equipment_id"] for l in results["incident"][0] + agent_links["incident"] if l["status"] == "linked"}
    for i in data["incident"]:
        i["_equipment_id"] = inc_eq.get(i["incident_no"])
    reports = defaultdict(set)   # survey or study id -> the equipment its findings were linked to
    for k in ("thermal", "study"):
        for l in results[k][0] + agent_links[k]:
            if l["status"] == "linked":
                reports[l["record_id"].split("/")[0]].add(l["equipment_id"])
    results["document"] = (fuse_documents(ix, docs, cad, results["pid"][0], data["incident"], reports), [])
    counts["document"] = len(results["document"][0])   # documents: one record per document and equipment it covers
    # ground truth (the generator's), to report how many links are right
    truth = {}
    tp = os.path.join(a.root, "_generator", "engineering_truth.json")
    if os.path.exists(tp):
        for t in json.load(open(tp)):
            truth.setdefault((t["source"], t["record"]), set()).add(t.get("equipment_id") or t.get("site_id"))
    now = dt.datetime.now(dt.timezone.utc)
    link_rows, run_rows = [], []
    for k, (ls, _) in results.items():
        allk = ls + agent_links.get(k, [])
        for l in allk:
            link_rows.append(dict(source=k, record_id=l["record_id"], equipment_id=l["equipment_id"], method=l["method"], confidence=l["confidence"],
                                  agent=l["agent"], rationale=l["rationale"], status=l["status"], run_id=run_id, linked_at=now))
        linked = [l for l in allk if l["status"] == "linked"]
        checked, correct = check(k, linked, truth)
        run_rows.append(dict(run_id=run_id, source=k, source_label=SOURCES[k], records=counts.get(k, len(allk)),
                             by_key=sum(1 for l in linked if l["method"] == "key"), by_rule=sum(1 for l in linked if l["method"] == "rule"),
                             by_agent=sum(1 for l in linked if l["method"] == "agent"), for_review=sum(1 for l in allk if l["status"] == "review"),
                             unmatched=sum(1 for l in allk if l["status"] == "no_match"), checked=len(checked), correct=len(correct),
                             agent_calls=calls.get(k, 0), model=a.endpoint, started_at=started, finished_at=now))
        print(f"{k:12} records {run_rows[-1]['records']:5}  key {run_rows[-1]['by_key']:5}  rule {run_rows[-1]['by_rule']:5}  agent {run_rows[-1]['by_agent']:4}  "
              f"review {run_rows[-1]['for_review']:3}  unmatched {run_rows[-1]['unmatched']:4}  correct {len(correct)}/{len(checked)}", flush=True)
    write(spark, fq, "fus_link", link_rows)
    write(spark, fq, "fus_case", case_rows)
    write(spark, fq, "fus_run", run_rows)
    write(spark, fq, "fus_designation", desig)
    write(spark, fq, "fus_drawing_check", checks)
    print(f"fusion run {run_id}: {len(link_rows)} links, {len(case_rows)} cases for review, {len(desig)} designations from drawings, "
          f"{len(checks)} drawing checks", flush=True)


def check(source, linked, truth):
    """The links the generator's ground truth can check, and those it confirms. A finance record is checked by its main asset number, a
    relay setting by its relay; a document by whether its links include the site, feeder or equipment the truth files it against."""
    if source == "document":
        per = defaultdict(set)
        for l in linked:
            per[l["record_id"]].add(l["equipment_id"])
        docs = [d for d in per if (source, d) in truth]
        ok = [d for d in docs if any(t in per[d] or f"{t}-CB01" in per[d] for t in truth[(source, d)])]
        return docs, ok
    key = (lambda r: r.split("-")[0]) if source == "finance" else (lambda r: r.split("/")[0]) if source == "protection" else (lambda r: r)
    checked = [l for l in linked if (source, key(l["record_id"])) in truth]
    return checked, [l for l in checked if l["equipment_id"] in truth[(source, key(l["record_id"]))]]


def endpoint_note(a):
    return f"agents on {a.endpoint}" if a.endpoint else "no agent endpoint: they go to review"


def write(spark, fq, table, rows):
    """Replace the table's rows, keeping its definition (the column comments)."""
    from pyspark.sql import types as T
    tmap = {"STRING": T.StringType(), "DOUBLE": T.DoubleType(), "BIGINT": T.LongType(), "TIMESTAMP": T.TimestampType()}
    cols = TABLES[table][1]
    schema = T.StructType([T.StructField(c, tmap[t], True) for c, t, _ in cols])
    df = spark.createDataFrame([tuple(r.get(c) for c, _, _ in cols) for r in rows], schema)
    df.createOrReplaceTempView(f"_new_{table}")
    spark.sql(f"INSERT OVERWRITE {fq(table)} SELECT * FROM _new_{table}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["parse", "fuse"])
    ap.add_argument("--catalog", required=True)
    ap.add_argument("--schema", required=True)
    ap.add_argument("--root", required=True)
    ap.add_argument("--warehouse")
    ap.add_argument("--endpoint")
    ap.add_argument("--sources")
    a, _ = ap.parse_known_args(argv)
    (parse if a.cmd == "parse" else fuse)(a)


if __name__ == "__main__":
    main()

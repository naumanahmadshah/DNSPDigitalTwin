"""Asset 360: the engineering view of any equipment or site, assembled from the synced engineering marts and the files on the landing volume.

- summary: the equipment (or site), where it sits (its parents up to the site, its components), what is on record about it per panel, the
  key insights the records support, and which source systems the records came from and how they were linked
- records: one panel's records (work, faults, condition, safety, finance, pictures, documents), with the reviewers' fusion decisions applied
- diagram: the live single line diagram around the equipment (the site's switchyard, or the feeder in trunk order), and its source drawing
  with the hotspots from the CAD extract and the drawing agent's checks against the register
- files: the drawings, documents and pictures streamed from the landing volume (read only, through the app's volume resource)
- job package: a draft job package, written by a Foundation Model from the fused records (the asset's summary is asset_summary.py)
- fusion: the batch fusion summary, the review queue and its decisions, and on-demand fusion of an asset's open cases
- P&ID merge: a P&ID (DEXPI) loaded from the volume and merged onto the asset's 3D model, what merged and what needs a hand
"""
import datetime as dt
import json
import os
import re
import threading
import uuid
import xml.etree.ElementTree as ET

import core
from core import pg, pq

LANDING = os.environ.get("ATLAS_LANDING", "").rstrip("/")
LLM_BRIEF = os.environ.get("ATLAS_LLM_VISION") or core.LLM        # asset summaries and on-demand fusion: the balanced model
LLM_PLAN = os.environ.get("ATLAS_LLM_PLAN") or core.LLM           # job packages: the planning model
FILE_PREFIXES = ("edms/", "inspection/", "drone/", "substation_automation/")
SOURCE_OF = {"oil_sample": "lims", "thermal_finding": "thermal", "incident": "incident", "fixed_asset": "finance", "protection_setting": "protection",
             "study_result": "study", "site_constraint": "environment", "picture": "media", "document": "document"}
TYPE_OF = {v: k for k, v in SOURCE_OF.items()}
PANELS = {   # key -> label, the record types behind it (pictures, documents and the sources are inside Details)
    "diagram": ("Diagram", []), "drawing": ("Source drawing", []), "details": ("Details", []),
    "condition": ("Condition", ["oil_sample", "thermal_finding"]), "work": ("Work and faults", ["work_order", "notification", "maintenance_call"]),
    "safety": ("Safety", ["incident"]), "site": ("Site", ["site_constraint"]), "finance": ("Finance and risk", ["fixed_asset"]),
    "automation": ("Protection", ["protection_setting", "automation", "study_result"]), "job": ("Plan a job", []),
}
# What each level shows: a site its switchyard and the site; a piece of plant its bay, its components and its own records; a component
# only what is its own (no diagram of the level above, no site). A panel with nothing behind it is left out.
LEVELS = {"site": ["diagram", "drawing", "details", "condition", "work", "safety", "site", "finance", "automation"],
          "equipment": ["diagram", "drawing", "details", "condition", "work", "safety", "finance", "automation", "job"],
          "component": ["details", "drawing", "condition", "work", "safety", "finance", "automation"]}
ALWAYS = {"diagram", "details", "job", "site"}


class NotReady(Exception):
    """The engineering marts are not in this deployment yet (deploy with --rebuild)."""


def _q(sql, params=None, ttl=0):
    try:
        return pq(sql, params, ttl=ttl)
    except Exception as e:  # noqa: BLE001 - a deployment built before the engineering marts existed
        if "does not exist" in str(e):
            raise NotReady(str(e)) from e
        raise


def _eq(eid):
    r = _q("SELECT * FROM gld_eng_equipment WHERE equipment_id = %(e)s", {"e": eid}, ttl=300)
    return r[0] if r else None


def _site(sid):
    r = _q("SELECT * FROM gld_eng_site WHERE site_id = %(s)s", {"s": sid}, ttl=300)
    return r[0] if r else None


def status_of(e):
    """red, amber or green from the equipment's condition and open work."""
    if not e:
        return "green"
    if e.get("worst_thermal_priority") == 1 or (e.get("latest_oil_condition") or 0) >= 3:
        return "red"
    if e.get("worst_thermal_priority") == 2 or (e.get("latest_oil_condition") or 0) == 2 or e.get("open_notifications"):
        return "amber"
    return "green"


def _decisions(records):
    """The latest reviewer decision per record (source, record id)."""
    if not records:
        return {}
    rows = pg.q("""SELECT DISTINCT ON (source, record_id) source, record_id, decision, equipment_id, decided_by, decided_at, rationale
                   FROM atlas.fusion_decision WHERE record_id = ANY(%s) ORDER BY source, record_id, decided_at DESC""", ([r for r in records],))
    return {(r["source"], r["record_id"]): r for r in rows}


# ---------------------------------------------------------------------------------------------- summary
def summary(eid):
    e = _eq(eid)
    site = _site(e["site_id"]) if e and e.get("site_id") else _site(eid)
    if not e and not site:
        return None
    is_site = e is None
    level = "site" if is_site else "component" if e.get("parent_id") else "equipment"
    chain, here = [], e
    while here and here.get("parent_id"):
        here = _eq(here["parent_id"])
        if here:
            chain.insert(0, dict(equipment_id=here["equipment_id"], name=here["name"], eq_class=here["eq_class"], eq_class_label=here["eq_class_label"]))
    top = chain[0]["equipment_id"] if chain else (e or {}).get("equipment_id")
    fd = (_eq(top) or {}).get("feeder_id") if top else None
    if fd and top != f"{fd}-CB01":   # a feeder device (or its component) sits under its feeder: the feeder breaker stands for the feeder
        chain.insert(0, dict(equipment_id=f"{fd}-CB01", name=f"Feeder {fd}", eq_class="FEEDER", eq_class_label="Feeder"))
    kids = _q("""SELECT equipment_id, name, eq_class, eq_class_label, designation, open_notifications, worst_thermal_priority, latest_oil_condition, install_year
                 FROM gld_eng_equipment WHERE parent_id = %(e)s ORDER BY eq_class, equipment_id""", {"e": eid}, ttl=300) if e else []
    ids = [eid] + [k["equipment_id"] for k in kids]
    if is_site:
        counts = {r["record_type"]: r["n"] for r in _q("""SELECT record_type, count(*) n FROM gld_eng_record WHERE site_id = %(s)s GROUP BY record_type""",
                                                         {"s": eid}, ttl=300)}
        plant = _q("""SELECT eq_class_label, count(*) n, count(*) FILTER (WHERE open_notifications > 0) open_defects FROM gld_eng_equipment
                      WHERE site_id = %(s)s AND parent_id IS NULL AND feeder_id IS NULL GROUP BY eq_class_label ORDER BY n DESC""", {"s": eid}, ttl=300)
    else:
        counts = {r["record_type"]: r["n"] for r in _q("""SELECT record_type, count(*) n FROM gld_eng_record WHERE equipment_id = ANY(%(i)s) GROUP BY record_type""",
                                                         {"i": ids}, ttl=300)}
        plant = []
    kids = [dict(k, status=status_of(k)) for k in kids]
    dwg = drawings(eid)
    panels = []
    for key in LEVELS[level]:
        label, types = PANELS[key]
        n = sum(counts.get(t, 0) for t in types)
        avail = n > 0 or key in ALWAYS or (key == "drawing" and dwg)
        panels.append(dict(key=key, label=label, count=n if types else None, available=bool(avail)))
    src = _q("""SELECT source_system, link_method, count(*) n, round(avg(link_confidence)::numeric, 2) confidence FROM gld_eng_record
                WHERE equipment_id = ANY(%(i)s) GROUP BY source_system, link_method ORDER BY source_system""", {"i": ids}, ttl=300)
    head = e or dict(equipment_id=site["site_id"], name=site["name"], eq_class="SITE", eq_class_label=site["site_kind"].replace("_", " ").capitalize(),
                     site_id=site["site_id"], site_name=site["name"])
    classes = {(e or {}).get("eq_class")} | {c.get("eq_class") for c in chain if c.get("eq_class")}
    if e and e.get("parent_id"):
        classes.add((_eq(e["parent_id"]) or {}).get("eq_class"))
    lessons = [l for l in _q("SELECT * FROM gld_eng_lesson ORDER BY issued_on DESC", ttl=600) if l["applies_to_class"] in classes]
    return dict(kind="site" if is_site else "equipment", level=level, default_panel="details" if level == "component" else "diagram",
                equipment=head, site=site, chain=chain, children=kids, plant=plant, panels=panels, counts=counts,
                details=dict(pictures=counts.get("picture", 0), documents=len(documents(eid)), sources=len(src)),
                insights=insights(eid, e, site, ids), sources=src, status=status_of(e) if e else "green", lessons=lessons)


def _lc(t):
    """A sentence's first letter in lower case, for running it into another sentence (designations such as RC-101 keep their capitals)."""
    t = t or ""
    return t[:1].lower() + t[1:] if t[:2] != t[:2].upper() else t


def insights(eid, e, site, ids):
    """What an experienced engineer would point out first, each from the records it rests on (shown as one line each)."""
    out = []
    if e is None and site:   # a site: what stands out across its plant
        eq = _q("""SELECT equipment_id, name, eq_class_label, worst_thermal_priority, latest_oil_condition, open_notifications, risk_aud
                   FROM gld_eng_equipment WHERE site_id = %(s)s""", {"s": site["site_id"]}, ttl=300)
        hot = [x for x in eq if x["worst_thermal_priority"] == 1 or (x["latest_oil_condition"] or 0) >= 3]
        if hot:
            out.append(dict(level="red", records=[], text=f"Act on {len(hot)}: " + "; ".join(f"{x['name']} ({'priority 1 thermal' if x['worst_thermal_priority'] == 1 else 'oil condition ' + str(x['latest_oil_condition'])})" for x in hot[:3]) + "."))
        defects = sum(x["open_notifications"] or 0 for x in eq)
        if defects:
            out.append(dict(level="amber", records=[], text=f"{defects} open defects across the site's plant."))
        top = max(eq, key=lambda x: x["risk_aud"] or 0, default=None)
        if top and (top["risk_aud"] or 0) > 0:
            out.append(dict(level="info", records=[], text=f"Highest risk on the site: {top['name']} ({top['eq_class_label'].lower()}), about ${top['risk_aud']:,.0f} a year."))
        for c in (site.get("constraints") or [])[:2]:
            out.append(dict(level="info", records=[], text=f"{c.get('type')}: {c.get('detail')}" + (f" (until {c['valid_until']})" if c.get("valid_until") else "") + "."))
        return out[:5]
    recs = _q("""SELECT record_type, record_id, record_date, title, status, severity, value_num, detail, cost_aud FROM gld_eng_record
                 WHERE equipment_id = ANY(%(i)s) ORDER BY record_date NULLS LAST""", {"i": ids}, ttl=300)
    th = [r for r in recs if r["record_type"] == "thermal_finding"]
    if len(th) >= 2 and (th[-1]["value_num"] or 0) > (th[0]["value_num"] or 0) + 5:
        out.append(dict(level="red" if "1" in (th[-1]["severity"] or "") else "amber", records=[r["record_id"] for r in th],
                        text=f"Getting hotter: the temperature rise went from {th[0]['value_num']:.0f} to {th[-1]['value_num']:.0f} °C over {len(th)} thermal surveys "
                             f"({th[0]['record_date'][:4]} to {th[-1]['record_date'][:4]}); the latest is {th[-1]['severity']}."))
    elif th and "1" in (th[-1]["severity"] or ""):
        out.append(dict(level="red", records=[th[-1]["record_id"]], text=f"Priority 1 thermal finding on {th[-1]['record_date']}: {th[-1]['title']}, rise {th[-1]['value_num']:.0f} °C."))
    oil = [r for r in recs if r["record_type"] == "oil_sample"]
    if len(oil) >= 3:
        recent = [r for r in oil if r["record_date"] and r["record_date"] >= (core.AS_OF - dt.timedelta(days=540)).isoformat()]
        if len(recent) >= 2 and (recent[-1]["value_num"] or 0) > 1.6 * max(1.0, recent[0]["value_num"] or 0):
            c2h2 = json.loads(recent[-1]["detail"] or "{}").get("c2h2") or 0
            acet = f", acetylene {c2h2:g} ppm" if c2h2 >= 1 else ""
            out.append(dict(level="red" if "Warning" in (recent[-1]["status"] or "") or "Act" in (recent[-1]["status"] or "") else "amber",
                            records=[r["record_id"] for r in recent],
                            text=f"Gassing: total combustible gas up from {recent[0]['value_num']:.0f} to {recent[-1]['value_num']:.0f} ppm since "
                                 f"{recent[0]['record_date'][:7]}{acet}; the lab rates it {recent[-1]['status'].lower()}."))
    nts = [r for r in recs if r["record_type"] == "notification"]
    by = {}
    for r in nts:
        by.setdefault(r["title"], []).append(r)
    for t, rs in sorted(by.items(), key=lambda x: -len(x[1])):
        if len(rs) >= 2:
            out.append(dict(level="amber", records=[r["record_id"] for r in rs], text=f"{len(rs)} times on record: {_lc(t)} ({', '.join(sorted({r['record_date'][:4] for r in rs if r['record_date']}))})."))
            break
    inc = [r for r in recs if r["record_type"] == "incident"]
    if inc:
        last = inc[-1]
        d = json.loads(last["detail"] or "{}")
        what = (last["title"] or "an incident").split(": ", 1)[-1].rstrip(".")
        out.append(dict(level="red" if last["severity"] == "High" else "amber", records=[r["record_id"] for r in inc],
                        text=f"Safety: {_lc(what)} on {last['record_date']} ({last['record_id']})"
                             f"{'; lesson ' + d['lesson'] if d.get('lesson') else ''}. Read it before planning work."))
    calls = [r for r in recs if r["record_type"] == "maintenance_call" and r["record_date"] and r["record_date"] >= core.AS_OF.isoformat()]
    if calls:
        c = calls[0]
        out.append(dict(level="info", records=[c["record_id"]], text=f"Next planned work: {_lc(c['title'])} on {c['record_date']}."))
    if e and e.get("next_replacement"):
        out.append(dict(level="info", records=[], text=f"Finance plans its replacement: {e['next_replacement']}."))
    if e and (e.get("risk_aud") or 0) > 20000:
        out.append(dict(level="amber", records=[], text=f"Risk about ${e['risk_aud']:,.0f} a year: {e['failure_probability'] * 100:.0f}% chance of a failure in 12 months, "
                                                       f"about ${e['consequence_aud']:,.0f} each (repair and {e['customers_at_risk'] or 0:,} customers' outage)."))
    return out[:5]


# ---------------------------------------------------------------------------------------------- records
def records(eid, types, children=True):
    e = _eq(eid)
    types = [t for t in (types or []) if re.match(r"^[a-z_]+$", t)]
    if e is None and _site(eid):
        rows = _q("""SELECT r.*, q.name equipment_name FROM gld_eng_record r LEFT JOIN gld_eng_equipment q USING (equipment_id)
                     WHERE r.site_id = %(s)s AND (%(t)s::text[] IS NULL OR r.record_type = ANY(%(t)s)) ORDER BY r.record_date DESC NULLS LAST LIMIT 400""",
                  {"s": eid, "t": types or None}, ttl=120)
    else:
        ids = [eid] + ([k["equipment_id"] for k in _q("SELECT equipment_id FROM gld_eng_equipment WHERE parent_id = %(e)s", {"e": eid}, ttl=300)] if children else [])
        rows = _q("""SELECT r.*, q.name equipment_name FROM gld_eng_record r LEFT JOIN gld_eng_equipment q USING (equipment_id)
                     WHERE r.equipment_id = ANY(%(i)s) AND (%(t)s::text[] IS NULL OR r.record_type = ANY(%(t)s)) ORDER BY r.record_date DESC NULLS LAST""",
                  {"i": ids, "t": types or None}, ttl=120)
    rows = [dict(r) for r in rows]   # copies: the rows come from the shared read cache, and their detail is parsed below
    dec = _decisions([r["record_id"] for r in rows])
    out = []
    for r in rows:
        d = dec.get((SOURCE_OF.get(r["record_type"], ""), r["record_id"]))
        if d and d["decision"] in ("reject", "relink") and d["equipment_id"] != r["equipment_id"]:
            continue   # a reviewer moved it elsewhere
        if d:
            r.update(link_method="manual" if d["decision"] != "fuse" else "agent", reviewed_by=d["decided_by"], reviewed_at=d["decided_at"])
        r["detail"] = json.loads(r["detail"] or "{}")
        out.append(r)
    # records a reviewer linked here (accepted proposals and relinks), which the batch fusion had not
    mine = pg.q("""SELECT DISTINCT ON (d.source, d.record_id) d.*, c.record_text, c.source_label FROM atlas.fusion_decision d
                   LEFT JOIN gld_eng_fusion_case c ON c.case_id = d.case_id
                   WHERE d.equipment_id = %s ORDER BY d.source, d.record_id, d.decided_at DESC""", (eid,))
    have = {r["record_id"] for r in out}
    for m in mine:
        t = TYPE_OF.get(m["source"])
        if m["record_id"] in have or (types and t not in types):
            continue
        out.append(dict(equipment_id=eid, record_type=t or m["source"], source_system=m.get("source_label") or m["source"], record_id=m["record_id"],
                        record_date=str(m["decided_at"])[:10], title=m.get("record_text") or m["record_id"], status="Linked by a reviewer", severity=None,
                        cost_aud=None, value_num=None, detail={}, file=None, link_method="manual" if m["decision"] != "fuse" else "agent",
                        link_confidence=m.get("confidence"), reviewed_by=m["decided_by"], reviewed_at=m["decided_at"]))
    return out


# ---------------------------------------------------------------------------------------------- the diagram and the drawing
STATUS_SQL = """CASE WHEN worst_thermal_priority = 1 OR latest_oil_condition >= 3 THEN 'red'
                 WHEN worst_thermal_priority = 2 OR open_notifications > 0 THEN 'amber' ELSE 'green' END"""
STATUS_Q = STATUS_SQL.replace("worst_", "q.worst_").replace("latest_", "q.latest_").replace("open_", "q.open_")   # the same, of an equipment joined as q


def _plant(sid):
    rows = _q("""SELECT equipment_id, name, designation, eq_class, eq_class_label, bay, rated_kv, normally_open, feeder_id,
                        open_notifications, worst_thermal_priority, latest_oil_condition, install_year
                 FROM gld_eng_equipment WHERE site_id = %(s)s AND parent_id IS NULL AND (feeder_id IS NULL OR bay IS NOT NULL) ORDER BY bay, equipment_id""",
              {"s": sid}, ttl=300)
    return [dict(r, status=status_of(r)) for r in rows]


def _components(eid):
    rows = _q("""SELECT equipment_id, name, eq_class, eq_class_label, designation, open_notifications, worst_thermal_priority, latest_oil_condition
                 FROM gld_eng_equipment WHERE parent_id = %(e)s ORDER BY eq_class, equipment_id""", {"e": eid}, ttl=300)
    return [dict(r, status=status_of(r)) for r in rows]


RANK = {"ISOLATOR": 0, "CIRCUIT_BREAKER": 1, "TRANSFORMER": 2, "CAPACITOR_BANK": 3, "STATION_TRANSFORMER": 4}


def _bay(e, rows):
    """The bay a piece of switchyard plant sits in, left to right between what feeds it and what it feeds: an incomer from its line to the
    HV bus, a transformer bay from the HV bus to its LV bus, a feeder bay from its bus out to the feeder, the capacitor bank off bus B, the
    bus section between the buses. A busbar shows the breakers on it; station services show their plant side by side."""
    bay = e.get("bay") or ""
    eq = lambda b: [r for r in rows if r["bay"] == b]
    one = lambda b: next(iter(eq(b)), None)
    kvs = sorted({r["rated_kv"] for r in rows if (r.get("rated_kv") or 0) >= 6})
    hv, lv = (kvs[-1], kvs[0]) if kvs else (None, None)
    end = lambda label, r=None, kind="bus": dict(kind=kind, label=label, equipment_id=r and r["equipment_id"], status=r and r["status"])
    hvbus = one("HVBUS")
    bus = lambda letter: one(f"BUS{letter}")
    txs = sorted({r["bay"] for r in rows if re.match(r"^TX\d$", r["bay"] or "")})
    nodes = sorted(eq(bay), key=lambda r: (RANK.get(r["eq_class"], 9), -(r.get("rated_kv") or 0)))
    if bay.startswith("TX") and len(nodes) == 3:   # HV breaker, transformer, LV breaker
        cbs = sorted([r for r in nodes if r["eq_class"] == "CIRCUIT_BREAKER"], key=lambda r: -(r.get("rated_kv") or 0))
        nodes = [cbs[0], next(r for r in nodes if r["eq_class"] == "TRANSFORMER"), cbs[-1]]
    if re.match(r"^IN\d$", bay):
        qs = next((r for r in nodes if r["eq_class"] == "ISOLATOR"), None)
        line = re.search(r"\(([^)]+)\)", (qs or {}).get("name") or "")
        return dict(type="series", nodes=nodes, frm=end(f"From line {line.group(1)}" if line else "From the incoming line", kind="source"),
                    to=end(f"{hv} kV bus", hvbus))
    if re.match(r"^TX\d$", bay):
        letter = "B" if len(txs) > 1 and bay == txs[-1] and bus("B") else "A"
        return dict(type="series", nodes=nodes, frm=end(f"{hv} kV bus", hvbus), to=end(f"{lv} kV bus {letter}", bus(letter)))
    if re.match(r"^F\d+$", bay):
        letter = "A" if int(bay[1:]) <= 3 or not bus("B") else "B"
        return dict(type="series", nodes=nodes, frm=end(f"{lv} kV bus {letter}", bus(letter)), to=end(f"Feeder {e.get('feeder_id')}", kind="feeder"))
    if re.match(r"^OUT\d+$", bay):
        to = re.search(r"to (ZS-[A-Z]{3})", nodes[0]["name"] if nodes else "")
        return dict(type="series", nodes=nodes, frm=end(f"{lv} kV bus", bus("A")), to=end(f"To {to.group(1)}" if to else "To the zone substation", kind="feeder"))
    if re.match(r"^CAP\d$", bay):
        return dict(type="series", nodes=nodes, frm=end(f"{lv} kV bus B", bus("B") or bus("A")), to=None)
    if bay == "BS":
        return dict(type="series", nodes=nodes, frm=end(f"{lv} kV bus A", bus("A")), to=end(f"{lv} kV bus B", bus("B")))
    if bay == "HVBT":
        return dict(type="series", nodes=nodes, frm=end(f"{hv} kV bus, incomer 1 side", kind="bus"), to=end(f"{hv} kV bus, incomer 2 side", kind="bus"))
    if bay in ("BUSA", "BUSB", "HVBUS"):
        letter = bay[-1] if bay != "HVBUS" else None
        def on_bus(r):
            if r["eq_class"] != "CIRCUIT_BREAKER" and r["eq_class"] != "STATION_TRANSFORMER":
                return False
            b = r["bay"] or ""
            if bay == "HVBUS":
                return (b.startswith("IN") or b.startswith("TX")) and (r.get("rated_kv") or 0) == hv
            if (r.get("rated_kv") or 0) != lv:
                return False
            if b.startswith("TX"):
                return ("B" if len(txs) > 1 and b == txs[-1] and bus("B") else "A") == letter
            if re.match(r"^F\d+$", b):
                return ("A" if int(b[1:]) <= 3 or not bus("B") else "B") == letter
            return (b == "BS") or (b.startswith("CAP") and letter == "B") or (b == "SVC" and letter == "A") or b.startswith("OUT")
        return dict(type="star", bus=dict(equipment_id=e["equipment_id"], label=e.get("designation") or e["name"], status=e.get("status")),
                    nodes=[r for r in rows if on_bus(r)])
    return dict(type="group", nodes=nodes)


def diagram(eid):
    """What the Diagram panel draws at each level: a site's switchyard; for a piece of switchyard plant, its bay between what feeds it and
    what it feeds, and the arrangement of its components; for a feeder device, its feeder in trunk order and its components. A component
    has no diagram of its own (its Source drawing is the P&ID it is on)."""
    e = _eq(eid)
    site = _site(e["site_id"]) if e and e.get("site_id") else _site(eid)
    if e is None:
        return dict(kind=(site or {}).get("site_kind", "zone_substation"), site=site, highlight=None, focus=None, equipment=_plant(eid),
                    drawing=_drawing(f"DN-SLD-{eid}"))
    if e.get("parent_id"):
        return dict(kind="none", site=site)
    me = dict(e, status=status_of(e))
    if e.get("feeder_id") and (not e.get("bay") or e["eq_class"] != "CIRCUIT_BREAKER"):
        return dict(kind="feeder", site=site, highlight=eid, focus=eid, equipment=me, components=_components(eid), **_feeder(e["feeder_id"]))
    out = dict(kind="bay", site=site, focus=eid, equipment=me, bay=_bay(me, _plant(e["site_id"])), components=_components(eid))
    if e.get("feeder_id"):   # a feeder breaker stands for its feeder (the feeder's breadcrumb): the feeder it protects is drawn below its bay
        out["feeder"] = dict(site=site, focus=eid, **_feeder(e["feeder_id"]))
    return out


def _feeder(fid):
    """A feeder's devices in trunk order as the network model traces it, and how many distribution substations hang off it."""
    rows = _q(f"""SELECT d.*, q.status_hint FROM gld_eng_feeder_device d
                  LEFT JOIN (SELECT equipment_id, {STATUS_SQL} status_hint FROM gld_eng_equipment) q ON q.equipment_id = d.device_id
                  WHERE d.feeder_id = %(f)s ORDER BY d.depth""", {"f": fid}, ttl=300)
    return dict(feeder_id=fid, devices=[r for r in rows if r["eq_class"] != "DISTRIBUTION_SUBSTATION"],
                ds_count=sum(1 for r in rows if r["eq_class"] == "DISTRIBUTION_SUBSTATION"))


def _drawing(docno):
    docs = _q("""SELECT document_key, document_number, revision, title, status, issued_on, pdf_file, rendition, cad_extract, hotspots, title_read, tags_read,
                        document_type
                 FROM gld_eng_document WHERE document_number = %(d)s ORDER BY status = 'Current' DESC, revision DESC""", {"d": docno}, ttl=300)
    if not docs:
        return None
    return dict(current=docs[0], superseded=docs[1:])


def drawings(eid):
    """The drawings an item is on, the most particular first, each with a short label for the picker: a site its single line diagram and
    its fire protection P&ID; a transformer its own P&ID, the other P&IDs it is an item of (its bund on the fire protection P&ID) and the
    single line diagram it is drawn on; other plant the P&IDs it is an item of and the single line diagram; a component the P&ID it is
    an item of."""
    e = _eq(eid)
    pids = lambda x: [r["document_number"] for r in _q("SELECT DISTINCT document_number FROM gld_eng_pid_item WHERE equipment_id = %(e)s ORDER BY 1 DESC",
                                                         {"e": x}, ttl=300)]
    if e is None:
        nums, site = [f"DN-SLD-{eid}", f"DN-PID-{eid}-FIRE"], _site(eid)
    else:
        site = _site(e["site_id"]) if e.get("site_id") else None
        nums = pids(eid) if e.get("parent_id") else \
            ([f"DN-PID-{eid}"] if e["eq_class"] == "TRANSFORMER" else []) + pids(eid) + \
            [r["document_number"] for r in _q("SELECT DISTINCT document_number FROM gld_eng_hotspot WHERE equipment_id = %(e)s ORDER BY 1 DESC", {"e": eid}, ttl=300)]
    out = []
    for n in dict.fromkeys(nums):
        d = _drawing(n)
        if d and d["current"].get("rendition"):
            out.append(dict(d, label=_dwg_label(d["current"], (site or {}).get("name"))))
    return out


def _dwg_label(doc, site_name):
    """A drawing's name in the picker: "Single line diagram", or a P&ID's title without the site's name, in sentence case
    ("T1 cooling and oil system", "Fire protection and oil containment")."""
    if doc.get("document_type") != "PID":
        return "Single line diagram"
    t = doc.get("title") or doc["document_number"]
    for p in sorted({site_name or "", re.sub(r"\s+(zone|transmission) substation$", "", site_name or "", flags=re.I)}, key=len, reverse=True):
        if p and t.lower().startswith(p.lower()):   # the register writes "zone substation", the title block "Zone Substation"
            t = t[len(p):].strip()
            break
    t = re.sub(r"^(zone|transmission) substation\s+", "", t, flags=re.I)
    w = t.split()
    return " ".join(x if i == 0 or x.isupper() or any(c.isdigit() for c in x) else x.lower() for i, x in enumerate(w))


def document(docno, rev):
    d = _q("SELECT * FROM gld_eng_document WHERE document_number = %(d)s AND revision = %(r)s", {"d": docno, "r": rev}, ttl=300)
    if not d:
        return None
    if d[0]["document_type"] == "PID":   # P&ID items, a box round each at its place on the sheet (A3, millimetres from the bottom left)
        hs = _q(f"""SELECT i.tag, i.item_kind block, i.equipment_id, i.link_method, greatest(i.x_mm - 7, 0) / 420.0 x0, 1 - least(i.y_mm + 7, 297) / 297.0 y0,
                           least(i.x_mm + 7, 420) / 420.0 x1, 1 - greatest(i.y_mm - 7, 0) / 297.0 y1, q.name, q.eq_class_label, {STATUS_Q} status
                    FROM gld_eng_pid_item i LEFT JOIN gld_eng_equipment q USING (equipment_id)
                    WHERE i.document_number = %(d)s AND i.revision = %(r)s""", {"d": docno, "r": rev}, ttl=300)
        return dict(document=d[0], hotspots=hs, checks=[])
    hs = _q(f"""SELECT h.tag, h.block, h.equipment_id, h.link_method, h.x0, h.y0, h.x1, h.y1, q.name, q.eq_class_label,
                       {STATUS_Q} status
                FROM gld_eng_hotspot h LEFT JOIN gld_eng_equipment q USING (equipment_id)
                WHERE h.document_number = %(d)s AND h.revision = %(r)s""", {"d": docno, "r": rev}, ttl=300)
    ck = _q("SELECT * FROM gld_eng_drawing_check WHERE document_number = %(d)s AND revision = %(r)s", {"d": docno, "r": rev}, ttl=300)
    return dict(document=d[0], hotspots=hs, checks=ck)


def documents(eid):
    """The documents an item's own: at a site, those filed against it and the standards; for plant and components, only those filed
    against it or showing it (the drawings it is on, its datasheet, its lessons), not the level above's."""
    e = _eq(eid)
    if e is None:
        return _q("""SELECT d.*, true direct FROM gld_eng_document d WHERE d.equipment_ids ? %(s)s OR d.document_type = 'STANDARD'
                     ORDER BY d.document_type, d.status = 'Current' DESC, d.document_number""", {"s": eid}, ttl=300)
    # the synced copy holds the array as JSONB: ? is "contains this id"
    return _q("""SELECT d.*, true direct FROM gld_eng_document d WHERE d.equipment_ids ? %(e)s
                 ORDER BY d.document_type, d.status = 'Current' DESC, d.document_number""", {"e": eid}, ttl=300)


# ---------------------------------------------------------------------------------------------- files on the landing volume
_files, _files_lock, _files_bytes = {}, threading.Lock(), [0]
TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".pdf": "application/pdf", ".xml": "application/xml",
         ".scd": "application/xml", ".csv": "text/csv", ".geojson": "application/geo+json"}


def file(path):
    """A file from the landing volume: (bytes, content type). Only the document and picture folders; cached in memory (bounded)."""
    path = (path or "").lstrip("/")
    if ".." in path or not path.startswith(FILE_PREFIXES) or not LANDING:
        raise ValueError("That file is not one the app serves.")
    with _files_lock:
        hit = _files.get(path)
    if hit:
        return hit
    r = core.w.files.download(f"{LANDING}/{path}")
    data = r.contents.read()
    out = (data, TYPES.get(os.path.splitext(path)[1].lower(), "application/octet-stream"))
    with _files_lock:
        if _files_bytes[0] + len(data) > 200 * 1024 * 1024:
            _files.clear()
            _files_bytes[0] = 0
        _files[path] = out
        _files_bytes[0] += len(data)
    return out


# ---------------------------------------------------------------------------------------------- the site
def site_view(sid):
    s = _site(sid)
    if not s:
        e = _eq(sid)
        s = _site(e["site_id"]) if e and e.get("site_id") else None
    if not s:
        return None
    pics = _q("""SELECT record_id, title, status media_type, file, record_date FROM gld_eng_record WHERE equipment_id = %(s)s AND record_type = 'picture'
                 ORDER BY record_date DESC""", {"s": s["site_id"]}, ttl=300)
    feats = json.loads(s["features_geojson"]) if s.get("features_geojson") else None
    for f in (feats or {}).get("features", []):   # the GIS export mixes geometry types, so bronze holds their coordinates as JSON text
        g = f.get("geometry") or {}
        if g.get("coordinates") is not None:
            g["coordinates"] = _num(g["coordinates"])
    return dict(site=s, pictures=pics, features=feats)


def _num(v):
    """GIS coordinates as numbers, at any depth: held as text, a point can arrive as "[150.31,-33.71]" (a polygon's ring is a list of
    those) and a value as "150.31" (a line's points are pairs of those)."""
    if isinstance(v, str):
        v = v.strip()
        return _num(json.loads(v)) if v.startswith("[") else float(v)
    return [_num(x) for x in v] if isinstance(v, list) else v


# ---------------------------------------------------------------------------------------------- the Foundation Model views
def _context(eid, limit=60):
    s = summary(eid)
    if not s:
        return None, None
    recs = records(eid, None)[:limit]
    e = s["equipment"]
    lessons = _q("SELECT lesson_no, title, summary, controls, standard, applies_to_class, applies_to_job FROM gld_eng_lesson", ttl=600)
    cls = e.get("eq_class") or ""
    ctx = dict(
        asset={k: e.get(k) for k in ("equipment_id", "name", "eq_class_label", "designation", "site_name", "bay_label", "feeder_id", "manufacturer", "model",
                                    "serial_number", "install_year", "age_years", "rated_kv", "criticality", "customers_at_risk", "replacement_cost_aud",
                                    "written_down_value_aud", "remaining_life_years", "next_replacement", "failure_probability", "consequence_aud", "risk_aud")},
        part_of=[c["name"] for c in s["chain"]], components=[dict(id=k["equipment_id"], name=k["name"], status=k["status"]) for k in s["children"]],
        insights=[i["text"] for i in s["insights"]],
        records=[dict(id=r["record_id"], type=r["record_type"], source=r["source_system"], date=r["record_date"], title=r["title"], status=r["status"],
                      severity=r["severity"], cost=r["cost_aud"], value=r["value_num"],
                      detail={k: v for k, v in (r["detail"] or {}).items() if v not in (None, "", []) and k not in ("visible_image",)})
                 for r in recs],
        lessons=[dict(id=l["lesson_no"], title=l["title"], controls=l["controls"], standard=l["standard"]) for l in lessons
                 if l["applies_to_class"] in (cls, (_eq(e.get("parent_id")) or {}).get("eq_class") if e.get("parent_id") else None)],
        site_constraints=[dict(type=c.get("type"), detail=c.get("detail"), reference=c.get("reference"), valid_until=c.get("valid_until"))
                          for c in ((s.get("site") or {}).get("constraints") or [])])   # JSON: an empty field is left out
    return s, ctx


BRIEF_SCHEMA = {"type": "json_schema", "json_schema": {"name": "brief", "strict": True, "schema": {
    "type": "object", "additionalProperties": False, "required": ["summary", "insights", "watch", "recommendations"],
    "properties": {
        "summary": {"type": "string", "description": "Three or four sentences: what this asset is, its condition, and what matters most now."},
        "insights": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["text", "evidence"],
                                                 "properties": {"text": {"type": "string"}, "evidence": {"type": "array", "items": {"type": "string"}}}}},
        "watch": {"type": "array", "items": {"type": "string"}, "description": "What to watch for on site (hazards, history, lessons)."},
        "recommendations": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["text", "evidence"],
                                                        "properties": {"text": {"type": "string"}, "evidence": {"type": "array", "items": {"type": "string"}}}}}}}}}


def _ask(model, system, user, schema, max_tokens=4000, tries=2):
    """A JSON answer from a Foundation Model. Newer Claude models refuse structured output (it needs forced tool use) and the temperature
    parameter, and think before answering, so the schema goes in the prompt and the JSON object is read out of the reply. A reply that is
    not valid JSON (a long answer with a slip in it, or one cut short) is asked for once more, with the error and more room."""
    shape = json.dumps(schema["json_schema"]["schema"])
    messages = [{"role": "system", "content": f"{system}\n\nReply with only a JSON object that follows this JSON Schema, no other text:\n{shape}"},
                {"role": "user", "content": user}]
    for k in range(tries):
        r = core.llm_client().chat.completions.create(model=model, max_tokens=max_tokens * (k + 1), messages=messages)
        t = re.sub(r"```(?:json)?", "", core.text_of(r.choices[0].message.content)).strip()
        a, b = t.find("{"), t.rfind("}")
        try:
            if a < 0 or b <= a:
                raise ValueError(f"no JSON object in the reply ({getattr(r.choices[0], 'finish_reason', '')})")
            return json.loads(t[a:b + 1])
        except ValueError as e:   # json.JSONDecodeError is a ValueError
            if k == tries - 1:
                raise ValueError(f"The model's reply was not valid JSON twice: {e}") from e
            messages = messages + [{"role": "assistant", "content": t[:6000]},
                                   {"role": "user", "content": f"That reply was not valid JSON ({e}). Reply again with only the JSON object, "
                                                               "every string properly escaped."}]


JOB_SCHEMA = {"type": "json_schema", "json_schema": {"name": "job_package", "strict": True, "schema": {
    "type": "object", "additionalProperties": False,
    "required": ["title", "job_type", "scope", "isolation", "permits", "safety", "crew_skills", "crew_ids", "vehicles", "materials", "schedule", "evidence"],
    "properties": {
        "title": {"type": "string"}, "job_type": {"type": "string", "description": "One of the job type codes given."},
        "scope": {"type": "array", "items": {"type": "string"}},
        "isolation": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["equipment_id", "designation", "action"],
                                                  "properties": {"equipment_id": {"type": "string"}, "designation": {"type": "string"}, "action": {"type": "string"}}}},
        "permits": {"type": "array", "items": {"type": "string"}},
        "safety": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["text", "source"],
                                               "properties": {"text": {"type": "string"}, "source": {"type": "string"}}}},
        "crew_skills": {"type": "array", "items": {"type": "string"}}, "crew_ids": {"type": "array", "items": {"type": "string"}},
        "vehicles": {"type": "array", "items": {"type": "string"}},
        "materials": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["material", "description", "qty", "depot"],
                                                  "properties": {"material": {"type": "string"}, "description": {"type": "string"}, "qty": {"type": "integer"},
                                                                 "depot": {"type": "string"}}}},
        "schedule": {"type": "object", "additionalProperties": False, "required": ["earliest", "duration_hours", "outage_needed", "notes"],
                     "properties": {"earliest": {"type": "string"}, "duration_hours": {"type": "number"}, "outage_needed": {"type": "boolean"},
                                    "notes": {"type": "array", "items": {"type": "string"}}}},
        "evidence": {"type": "array", "items": {"type": "string"}}}}}}


def isolation_points(eid):
    """Where the asset is isolated from: for feeder equipment the protective device upstream and the feeder breaker; for switchyard plant the
    breakers and isolators of its bay; for a component, its parent's."""
    e = _eq(eid)
    if not e:
        return []
    if e.get("parent_id"):
        e = _eq(e["parent_id"]) or e
    if e.get("feeder_id") and not e.get("bay"):
        dev = _q("SELECT * FROM gld_eng_feeder_device WHERE feeder_id = %(f)s ORDER BY depth", {"f": e["feeder_id"]}, ttl=300)
        me = next((d for d in dev if d["device_id"] == e["equipment_id"]), None)
        up = [d for d in dev if me and d["depth"] < me["depth"] and d["eq_class"] in ("CIRCUIT_BREAKER", "RECLOSER", "GAS_SWITCH")]
        pts = up[-2:] if up else dev[:1]
        downstream = [d for d in dev if me and d["depth"] > me["depth"] and d["eq_class"] in ("GAS_SWITCH", "NOP")][:1]
        return [dict(equipment_id=d["device_id"], designation=d["designation"], role="upstream isolation" if i < len(pts) else "downstream isolation or backfeed")
                for i, d in enumerate(pts + downstream)]
    bay = _q("""SELECT equipment_id, designation, eq_class FROM gld_eng_equipment WHERE site_id = %(s)s AND bay = %(b)s AND parent_id IS NULL
                AND eq_class IN ('CIRCUIT_BREAKER', 'ISOLATOR') AND equipment_id <> %(e)s""", {"s": e["site_id"], "b": e.get("bay"), "e": e["equipment_id"]}, ttl=300)
    return [dict(equipment_id=b["equipment_id"], designation=b["designation"], role="bay isolation") for b in bay]


VEHICLES = {"RECLOSER": ["Elevated work platform truck", "Line crew ute"], "GAS_SWITCH": ["Elevated work platform truck", "Line crew ute"],
            "TRANSFORMER": ["Crane truck", "Oil processing trailer", "Substation ute"], "CAPACITOR_BANK": ["Substation ute", "Crane truck"]}
SKILLS = {"RECLOSER": ["LV_HV", "PROTECTION"], "GAS_SWITCH": ["LV_HV"], "TRANSFORMER": ["SUBSTATION"], "CIRCUIT_BREAKER": ["SUBSTATION", "PROTECTION"],
          "CAPACITOR_BANK": ["SUBSTATION", "PROTECTION"], "PROTECTION_RELAY": ["PROTECTION"]}


def job_package(eid, actor):
    s, ctx = _context(eid, limit=40)
    if not s:
        return None
    e = s["equipment"]
    base = _eq(e.get("parent_id")) if e.get("parent_id") else e
    cls = (base or e).get("eq_class")
    area = (s.get("site") or {}).get("area")
    regions = [r["region_id"] for r in _q("SELECT region_id FROM gld_rm_region WHERE area = %(a)s", {"a": area}, ttl=600)] if area else []
    crews = _q("""SELECT crew_id, crew_name, persona, primary_skill, region_id, region_name, skills_label, vehicle_type_label FROM gld_crew
                  WHERE region_id = ANY(%(r)s) AND primary_skill = ANY(%(k)s) ORDER BY crew_id LIMIT 8""",
               {"r": regions or [""], "k": SKILLS.get(cls, ["SUBSTATION"])}, ttl=600)
    stock = _q("""SELECT material, material_text, used_for, unit_price_aud, depot, free_stock FROM gld_eng_stock
                  WHERE (%(m)s <> '' AND used_for ILIKE '%%' || %(m)s || '%%') OR material_group = %(g)s ORDER BY free_stock DESC LIMIT 12""",
               {"m": ((base or e).get("model") or "").split(" ")[0][:12], "g": {"RECLOSER": "SWGR", "GAS_SWITCH": "SWGR", "CIRCUIT_BREAKER": "SWGR",
                                                                                  "TRANSFORMER": "TXPT", "CAPACITOR_BANK": "CAPS"}.get(cls, "SWGR")}, ttl=600)
    types = [r["code"] for r in _q("SELECT code FROM ref_label WHERE domain = 'job_type'", ttl=600)]
    ctx.update(isolation_points=isolation_points(eid), crews_available=crews, stock=stock, vehicles=VEHICLES.get(cls, ["Substation ute"]), job_types=types,
               today=core.AS_OF.isoformat())
    system = ("You are a senior field planner at an electricity distributor drafting a job package for work on this asset. Ground every line in the "
              "records, lessons, constraints, crews and stock given (use their ids); do not invent equipment, crews or stock. The isolation must use "
              "the isolation points given. Name the lessons and standards that apply. Australian English, short lines.")
    out = _ask(LLM_PLAN, system, "Draft the job package for the most pressing work on this asset:\n" + json.dumps(ctx, default=str), JOB_SCHEMA, max_tokens=6000)
    pid = f"JP-{uuid.uuid4().hex[:8].upper()}"
    out["crews"] = [c for c in crews if c["crew_id"] in set(out.get("crew_ids") or [])] or crews[:2]
    stock_by = {(x["material"], x["depot"]): x for x in stock}
    for m in out.get("materials") or []:
        x = stock_by.get((m["material"], m["depot"])) or next((y for y in stock if y["material"] == m["material"]), None)
        m["free_stock"] = x["free_stock"] if x else None
        m["unit_price_aud"] = x["unit_price_aud"] if x else None
    pg.q("INSERT INTO atlas.job_package (package_id, equipment_id, title, package, made_by) VALUES (%s, %s, %s, %s, %s)",
         (pid, eid, out.get("title"), json.dumps(out, default=str), actor))
    core.audit(actor, "job_package", eid, {"package_id": pid, "model": LLM_PLAN})
    return dict(out, package_id=pid, model=LLM_PLAN, equipment=dict(equipment_id=e["equipment_id"], name=e["name"], lat=e.get("lat"), lon=e.get("lon"),
                                                                    feeder_id=e.get("feeder_id"), customers=e.get("customers_at_risk")))


# ---------------------------------------------------------------------------------------------- fusion: summary, review queue, decisions
def fusion_summary():
    rows = _q("SELECT * FROM gld_eng_fusion_summary ORDER BY source_label", ttl=120)
    dec = pg.q("SELECT decision, count(*) n FROM atlas.fusion_decision GROUP BY decision")
    return dict(sources=rows, decisions={r["decision"]: r["n"] for r in dec})


def drawing_checks():
    return _q("""SELECT c.*, d.title FROM gld_eng_drawing_check c LEFT JOIN gld_eng_document d
                 ON d.document_number = c.document_number AND d.revision = c.revision ORDER BY c.check_type, c.document_number""", ttl=300)


def cases(source=None, state="open", eid=None):
    rows = _q("""SELECT * FROM gld_eng_fusion_case WHERE (%(s)s::text IS NULL OR source = %(s)s) ORDER BY source, confidence DESC NULLS LAST""",
              {"s": source}, ttl=60)
    dec = pg.q("""SELECT DISTINCT ON (case_id) case_id, decision, equipment_id, decided_by, decided_at, rationale FROM atlas.fusion_decision
                  WHERE case_id IS NOT NULL ORDER BY case_id, decided_at DESC""")
    by = {d["case_id"]: d for d in dec}
    out = []
    for r in (dict(x) for x in rows):   # copies of the cached rows: the candidates are parsed here
        r["candidates"] = json.loads(r["candidates"] or "[]")
        r["decision"] = by.get(r["case_id"])
        if eid and eid not in [c["id"] for c in r["candidates"]] and r.get("proposed_equipment_id") != eid and r.get("site_id") != eid:
            continue
        if state == "open" and r["decision"] and r["decision"]["decision"] != "fuse":
            continue
        if state == "decided" and not r["decision"]:
            continue
        out.append(r)
    return out


def decide(case_id, decision, equipment_id, note, actor):
    c = _q("SELECT * FROM gld_eng_fusion_case WHERE case_id = %(c)s", {"c": case_id})
    if not c:
        raise ValueError("No such case.")
    c = c[0]
    if decision not in ("accept", "relink", "reject"):
        raise ValueError("Decision must be accept, relink or reject.")
    target = c["proposed_equipment_id"] if decision == "accept" else equipment_id if decision == "relink" else None
    if decision in ("accept", "relink") and not target:
        raise ValueError("Choose the equipment to link the record to.")
    pg.q("""INSERT INTO atlas.fusion_decision (case_id, source, record_id, decision, equipment_id, confidence, rationale, decided_by)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""", (case_id, c["source"], c["record_id"], decision, target, 1.0 if target else None, note, actor))
    core.audit(actor, "fusion_decision", c["record_id"], {"case": case_id, "decision": decision, "equipment_id": target})
    core._pcache.clear()
    return dict(ok=True, equipment_id=target)


FUSE_SYSTEM = ("You are the records agent of an electricity distributor's data fusion service. Link one record to the one piece of equipment it is "
               "about, choosing only from the candidates given, or answer NONE. Use every clue: the site, designations and tags, serial numbers "
               "(allow a typo), dates against install years, the job and the text. Below 0.8 confidence means a person should check it.")
FUSE_SCHEMA = {"type": "json_schema", "json_schema": {"name": "link", "strict": True, "schema": {
    "type": "object", "additionalProperties": False, "required": ["equipment_id", "confidence", "rationale"],
    "properties": {"equipment_id": {"type": "string"}, "confidence": {"type": "number"}, "rationale": {"type": "string"}}}}}


def fuse_now(case_id, actor):
    """On-demand fusion of one case: the agent looks again (with the reviewers' decisions so far in its context) and its answer is recorded."""
    c = _q("SELECT * FROM gld_eng_fusion_case WHERE case_id = %(c)s", {"c": case_id})
    if not c:
        raise ValueError("No such case.")
    c = c[0]
    cands = json.loads(c["candidates"] or "[]")
    prior = pg.q("""SELECT d.record_id, d.decision, d.equipment_id, d.rationale FROM atlas.fusion_decision d WHERE d.source = %s ORDER BY decided_at DESC LIMIT 8""",
                 (c["source"],))
    user = (f"Record ({c['source_label']}):\n{c['record_text']}\n\nCandidates:\n" + "\n".join(f"{i}. {x['id']}: {x['description']}" for i, x in enumerate(cands, 1))
            + ("\n\nRecent reviewer decisions on this source, for how they read these records:\n" + "\n".join(
                f"- {p['record_id']}: {p['decision']} {p['equipment_id'] or ''} ({p['rationale'] or 'no note'})" for p in prior) if prior else "")
            + "\n\nAnswer with the candidate id (or NONE), your confidence, and why.")
    ans = _ask(LLM_BRIEF, FUSE_SYSTEM, user, FUSE_SCHEMA, max_tokens=2000)
    eid = ans.get("equipment_id") if ans.get("equipment_id") in {x["id"] for x in cands} else None
    conf = float(ans.get("confidence") or 0)
    if eid and conf >= 0.8:
        pg.q("""INSERT INTO atlas.fusion_decision (case_id, source, record_id, decision, equipment_id, confidence, rationale, decided_by)
                VALUES (%s, %s, %s, 'fuse', %s, %s, %s, %s)""", (case_id, c["source"], c["record_id"], eid, conf, ans.get("rationale"), f"{LLM_BRIEF} for {actor}"))
        core._pcache.clear()
    return dict(equipment_id=eid, confidence=conf, rationale=ans.get("rationale"), linked=bool(eid and conf >= 0.8), model=LLM_BRIEF)


# ---------------------------------------------------------------------------------------------- P&ID merge onto the 3D model
# Where each part of the power transformer model sits, as fractions of the model's box (x across its width, y up, z towards its front):
# measured on the model once; the conservator is on top at the back, the HV bushings on top, the radiator banks and their fans across the front.
TX_ANCHORS = {"": (0.5, 0.45, 0.5), "CONS": (0.3, 0.93, 0.35), "OLTC": (0.93, 0.55, 0.55), "RAD": (0.42, 0.5, 0.96), "FAN1": (0.3, 0.55, 1.0),
              "FAN2": (0.62, 0.55, 1.0), "BRTH": (0.12, 0.62, 0.35), "BUCH": (0.33, 0.8, 0.4), "PRD": (0.72, 0.84, 0.35), "OLI": (0.12, 0.9, 0.35),
              "OTI": (0.86, 0.42, 0.85), "WTI": (0.86, 0.36, 0.85), "DGA": (0.8, 0.22, 0.9), "BSH-HV": (0.6, 0.98, 0.5), "BSH-LV": (0.5, 0.8, 0.9)}


def pid_list(eid):
    e = _eq(eid)
    sid = (e or {}).get("site_id") or eid
    tx = [eid] if e and e["eq_class"] == "TRANSFORMER" else [x["equipment_id"] for x in _q(
        "SELECT equipment_id FROM gld_eng_equipment WHERE site_id = %(s)s AND eq_class = 'TRANSFORMER'", {"s": sid}, ttl=300)]
    docs = _q("""SELECT document_key, document_number, revision, title, issued_on, dexpi_file, rendition FROM gld_eng_document
                 WHERE document_type = 'PID' AND (document_number = ANY(%(d)s) OR document_number = %(f)s) ORDER BY document_number""",
              {"d": [f"DN-PID-{t}" for t in tx], "f": f"DN-PID-{sid}-FIRE"}, ttl=300)
    docs = [dict(d) for d in docs]   # copies of the cached rows, each with its latest merge
    for d in docs:
        last = pg.q("SELECT merge_id, merged_items, unmerged_items, updated_at FROM atlas.pid_merge WHERE document_number = %s AND revision = %s "
                    "ORDER BY updated_at DESC LIMIT 1", (d["document_number"], d["revision"]))
        d["last_merge"] = last[0] if last else None
    return docs


def _dexpi(path):
    data, _ = file(path)
    ns = {"p": "http://www.dexpi.org/2014/Proteus"}
    root = ET.fromstring(data)
    out = []
    for kind in ("Equipment", "PipingComponent", "ProcessInstrumentationFunction"):
        for el in root.iter(f"{{{ns['p']}}}{kind}"):
            attrs = {g.get("Name"): g.get("Value") for g in el.iter(f"{{{ns['p']}}}GenericAttribute")}
            loc = el.find("p:Position/p:Location", ns)
            out.append(dict(tag=el.get("TagName"), item_id=el.get("ID"), kind=kind, component_class=el.get("ComponentClass"), description=attrs.get("Description"),
                            x=float(loc.get("X")) if loc is not None else None, y=float(loc.get("Y")) if loc is not None else None))
    return out


def pid_merge(docno, rev, eid, scene, actor):
    """Load the P&ID from the volume, read its items (DEXPI), and merge them onto the asset's 3D model: an item merges when the register knows
    the equipment it is (the fusion's P&ID links) and the 3D model has that part; the rest are listed for the user to place or set aside."""
    d = _q("SELECT * FROM gld_eng_document WHERE document_number = %(d)s AND revision = %(r)s", {"d": docno, "r": rev})
    if not d or not d[0].get("dexpi_file"):
        raise ValueError("That P&ID has no DEXPI file on the volume.")
    d = d[0]
    items = _dexpi(d["dexpi_file"])
    links = {r["tag"]: r for r in _q("SELECT tag, equipment_id, link_note FROM gld_eng_pid_item WHERE document_number = %(d)s AND revision = %(r)s",
                                     {"d": docno, "r": rev})}
    site_pid = docno.endswith("-FIRE")
    tx_id = None if site_pid else docno.replace("DN-PID-", "")
    out = []
    for it in items:
        l = links.get(it["tag"]) or {}
        eq = l.get("equipment_id")
        anchor, frame, status, reason = None, "model", "open", None
        if not site_pid and eq:
            suffix = "" if eq == tx_id else eq[len(tx_id) + 1:] if eq.startswith(tx_id + "-") else None
            if suffix is not None and suffix in TX_ANCHORS:
                anchor, status = TX_ANCHORS[suffix], "merged"
            else:
                reason = "The register knows this item, but the 3D model has no such part to place it on."
        elif site_pid and eq and re.search(r"-TX[0-9]$", eq):
            anchor, frame, status = (0.5, 0.02, 0.5), f"equipment:{eq}", "merged"   # the transformer's bund, at the foot of its model
        else:
            reason = l.get("link_note") or "No equipment in the register for this item."
        out.append(dict(it, equipment_id=eq, status=status, reason=reason, frame=frame if anchor else None,
                        anchor=dict(zip("xyz", anchor)) if anchor else None, how="auto" if anchor else None))
    mid = f"PM-{uuid.uuid4().hex[:8].upper()}"
    n_ok = sum(1 for o in out if o["status"] == "merged")
    pg.q("""INSERT INTO atlas.pid_merge (merge_id, document_number, revision, equipment_id, scene, merged_items, unmerged_items, started_by)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""", (mid, docno, rev, eid, scene, n_ok, len(out) - n_ok, actor))
    for o in out:
        a = o["anchor"] or {}
        pg.q("""INSERT INTO atlas.pid_merge_item (merge_id, tag, status, equipment_id, anchor_x, anchor_y, anchor_z, frame, how, note, updated_by)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
             (mid, o["tag"], o["status"], o["equipment_id"], a.get("x"), a.get("y"), a.get("z"), o["frame"], o["how"], o["reason"], actor))
    core.audit(actor, "pid_merge", docno, {"merge_id": mid, "merged": n_ok, "open": len(out) - n_ok})
    return dict(merge_id=mid, document=dict(document_number=docno, revision=rev, title=d["title"], file=d["dexpi_file"], rendition=d.get("rendition")),
                equipment_id=eid, transformer_id=tx_id, items=out, merged=n_ok, open=len(out) - n_ok)


def pid_item(merge_id, tag, status, anchor, frame, note, actor):
    if status not in ("placed", "not_modelled", "open"):
        raise ValueError("Status must be placed, not_modelled or open.")
    a = anchor or {}
    pg.q("""UPDATE atlas.pid_merge_item SET status = %s, anchor_x = %s, anchor_y = %s, anchor_z = %s, frame = coalesce(%s, frame), how = 'manual',
            note = coalesce(%s, note), updated_by = %s, updated_at = now() WHERE merge_id = %s AND tag = %s""",
         (status, a.get("x"), a.get("y"), a.get("z"), frame, note, actor, merge_id, tag))
    pg.q("""UPDATE atlas.pid_merge m SET merged_items = s.ok, unmerged_items = s.open, updated_at = now()
            FROM (SELECT count(*) FILTER (WHERE status IN ('merged', 'placed')) ok, count(*) FILTER (WHERE status = 'open') open
                  FROM atlas.pid_merge_item WHERE merge_id = %s) s WHERE m.merge_id = %s""", (merge_id, merge_id))
    return pid_get(merge_id)


def pid_get(merge_id):
    m = pg.q("SELECT * FROM atlas.pid_merge WHERE merge_id = %s", (merge_id,))
    if not m:
        return None
    m = m[0]
    items = pg.q("SELECT * FROM atlas.pid_merge_item WHERE merge_id = %s ORDER BY status, tag", (merge_id,))
    meta = {r["tag"]: r for r in _q("SELECT tag, description, item_kind, component_class FROM gld_eng_pid_item WHERE document_number = %(d)s AND revision = %(r)s",
                                    {"d": m["document_number"], "r": m["revision"]}, ttl=300)}
    for i in items:
        x = meta.get(i["tag"]) or {}
        i.update(description=x.get("description"), kind=x.get("item_kind"), component_class=x.get("component_class"),
                 anchor=dict(x=i["anchor_x"], y=i["anchor_y"], z=i["anchor_z"]) if i["anchor_x"] is not None else None, reason=i["note"])
    return dict(m, items=items, merged=m["merged_items"], open=m["unmerged_items"], transformer_id=None if m["document_number"].endswith("-FIRE")
                else m["document_number"].replace("DN-PID-", ""))

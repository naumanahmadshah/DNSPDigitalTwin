"""Asset Summary: a Foundation Model's summary of any asset the drawer opens, from everything the twin holds on it.

Every kind is covered: poles, spans and cables, distribution substations, feeder devices, zone and transmission substations and their
transformers, sub-transmission and 132 kV circuits, premises (NMI), and the switchyard plant and its components. The context is the
drawer's own records (defects, work orders, outages, jobs, field reports, photos and their review, situations, LiDAR, risk, load) or,
for a premises, its supply, outages, calls and notices; and, where the engineering register holds the asset, its fused engineering
records (condition, work, safety, finance, documents, lessons, site constraints). It is short by design: two sentences, at most three
key points and one next step (the model names the records each rests on; the window shows only the words).

The latest summary is kept in Lakebase (atlas.asset_brief, keyed by the asset id) with a fingerprint of the records it was written from;
it is returned while those records are unchanged, and written again when they change.
"""
import datetime as dt
import hashlib
import json

import core
import engineering as G
import views
from core import pg

SYSTEM = ("You are an experienced distribution network engineer writing the short asset summary a busy colleague reads in fifteen seconds "
          "when they open this asset. Say only what matters most: what it is, its condition, and the one thing to act on. Use only the records "
          "given. The summary is two sentences, at most 45 words. Give at most three key points, each one sentence of at most 18 words, and "
          "only points that change what someone would do; skip register details, routine history and anything already in the summary. Give "
          "one next step, one sentence. Cite in evidence the record ids each point rests on (ids exactly as given). Plain Australian English, "
          "no lists of numbers, no repetition.")
VERSION = 2   # summaries in an older, longer form are written again on first open
SCHEMA = {"type": "json_schema", "json_schema": {"name": "asset_summary", "strict": True, "schema": {
    "type": "object", "additionalProperties": False, "required": ["summary", "points", "next_step"],
    "properties": {
        "summary": {"type": "string", "description": "Two sentences, at most 45 words."},
        "points": {"type": "array", "maxItems": 3, "description": "At most three key points.",
                   "items": {"type": "object", "additionalProperties": False, "required": ["text", "evidence"],
                             "properties": {"text": {"type": "string", "description": "One sentence, at most 18 words."},
                                            "evidence": {"type": "array", "items": {"type": "string"}}}}},
        "next_step": {"type": "object", "additionalProperties": False, "required": ["text", "evidence"],
                      "properties": {"text": {"type": "string", "description": "One sentence."}, "evidence": {"type": "array", "items": {"type": "string"}}}}}}}}


def _short(text, words):
    """At most this many words, ending on a whole sentence where one fits (the model's own limit, held to)."""
    w = (text or "").split()
    if len(w) <= words:
        return " ".join(w)
    cut = " ".join(w[:words])
    end = max(cut.rfind(". "), cut.rfind("; "))
    return cut[:end + 1] if end > len(cut) // 3 else cut.rstrip(",;:") + "."


def _tidy(out):
    """Held to the summary's shape whatever the model wrote: two short sentences, three points, one next step."""
    pts = [dict(text=_short(p.get("text"), 22), evidence=list(p.get("evidence") or [])[:6]) for p in (out.get("points") or []) if p.get("text")][:3]
    nxt = out.get("next_step") or {}
    return dict(version=VERSION, summary=_short(out.get("summary"), 55), points=pts,
                next_step=dict(text=_short(nxt.get("text"), 26), evidence=list(nxt.get("evidence") or [])[:6]) if nxt.get("text") else None)


def _pick(d, keys):
    return {k: d.get(k) for k in keys if d.get(k) not in (None, "", [], {})}


def _drawer(aid):
    """The drawer's records for the asset, trimmed to what a summary needs (None when the network register does not hold it)."""
    a = views.asset(aid)
    if not a:
        return None
    if a["kind"] == "nmi":
        import customers
        try:
            c = customers.existing_customer(aid)
        except ValueError:
            c = None
        p = (c or {}).get("premises") or a["record"]
        kwh = {}
        for x in a.get("intervals") or []:
            kwh[x["register"]] = kwh.get(x["register"], 0) + (x["kwh"] or 0)
        return dict(
            kind="premises",
            premises=_pick(p, ("nmi", "address", "customer_type_label", "ds_id", "feeder_id", "feeder_name", "zs_id", "life_support", "life_support_equipment",
                               "critical_site", "solar_kw", "has_battery", "has_ev_charger", "elevation_m", "tariff")),
            supply_now=(c or {}).get("supply"), supplied_through=(c or {}).get("supply_chain"),
            energy_last_days_kwh={"import": round(kwh.get("E1", 0), 1), "export": round(kwh.get("B1", 0), 1)} if kwh else None,
            outages=[dict(id=o["outage_id"], **_pick(o, ("start_time", "cause_label", "duration_min", "customers_interrupted", "planned", "device_label")))
                     for o in (c or {}).get("outages") or []][:12],
            calls=[dict(id=x["call_id"], **_pick(x, ("ts", "reason", "channel", "check_label", "check_note"))) for x in (c or {}).get("calls") or []][:10],
            notices=[dict(id=x["msg_id"], **_pick(x, ("created_at", "notice_title", "channel_label", "status_label", "audience_label")))
                     for x in (c or {}).get("notices") or []][:10])
    r = a["record"]
    return dict(
        kind="asset",
        asset=_pick(r, ("asset_id", "name", "asset_class_label", "feeder_id", "zs_id", "install_year", "age_years", "material", "rating", "rating_unit",
                        "rating_amps", "customers_downstream", "life_support_downstream", "critical_sites_downstream", "open_defects", "circuit_role")),
        fault_probability_12_months=a.get("fault_probability"),
        defects=[dict(id=d["notification_id"], **_pick(d, ("defect_label", "description", "priority", "age_days", "created_date"))) for d in a.get("defects") or []],
        work_orders=[dict(id=o["order_id"], **_pick(o, ("asset_id", "order_type_label", "description", "created_date", "completed_date", "status_label", "cost_aud")))
                     for o in a.get("orders") or []],
        work_order_spend=a.get("order_summary"),
        outages=[dict(id=o["outage_id"], **_pick(o, ("start_time", "cause_label", "duration_min", "customers_interrupted"))) for o in a.get("outages") or []],
        jobs=[dict(id=j.get("job_id"), **_pick(j, ("title", "status_label", "job_type_label", "priority", "emergency", "when", "crew_name", "origin")))
              for j in a.get("jobs") or []][:12],
        field_reports=[dict(id=x.get("report_id"), **_pick(x, ("reported_at", "crew_name", "outcome_label", "notes", "response_note", "customers_restored",
                                                                "access_label", "hazard_labels")))
                       for x in a.get("reports") or []][:10],
        photos=[dict(id=p.get("photo_id"), **_pick(p, ("submitted_at", "status_label", "note", "review_notes", "ai_summary"))) for p in a.get("photos") or []][:8],
        situations=[dict(id=s["situation_id"], **_pick(s, ("title", "severity", "status", "how"))) for s in a.get("situations") or []],
        vegetation=_pick(a.get("vegetation") or {}, ("clearance_m", "clearance_12m_m", "dominant_species", "hazard_tree", "status", "encroachment_label")),
        site=_pick(a.get("site") or {}, ("kv", "secondary_kv", "bulk_supply_name", "transformers", "transformer_mva", "firm_mva", "peak_mw_30d",
                                         "peak_utilisation_30d", "zone_count", "customers")),
        transformer_load=_pick(a.get("transformer") or {}, ("rating_mva", "peak_mw_30d", "peak_utilisation_30d", "mw_now", "top_oil_now")),
        one_asset_every_system=[f"{k}: {v}" for k, v in a.get("systems") or []])


def context(aid):
    """(title, context) for the asset, or (None, None) when no register holds it."""
    drawer = _drawer(aid)
    eng = None
    try:
        s, ctx = G._context(aid, limit=50)
        if s:
            eng = ctx
    except G.NotReady:   # a deployment without the engineering marts: the drawer's records still make a summary
        s = None
    if not drawer and not eng:
        return None, None
    title = ((drawer or {}).get("asset") or {}).get("name") or ((drawer or {}).get("premises") or {}).get("address") \
        or ((eng or {}).get("asset") or {}).get("name") or aid
    return title, {k: v for k, v in dict(asset_id=aid, from_the_drawer=drawer, from_the_engineering_register=eng).items() if v}


VOLATILE = {"start_time", "end_time", "ts", "created_at", "updated_at", "reported_at", "submitted_at", "decided_at", "made_at", "sent_at", "when",
            "age_days", "etr", "captured_at", "mw_now", "top_oil_now", "mw_live", "top_oil_live"}   # and the latest load readings, which move every refresh


def _fingerprint(ctx):
    """What the summary was written from, without the times that move on their own (outages are kept anchored to now, ages count up):
    a summary is written again only when the records themselves change."""
    def strip(v):
        if isinstance(v, dict):
            return {k: strip(x) for k, x in v.items() if k not in VOLATILE}
        if isinstance(v, list):   # in any order (rows on the same date can come back either way round)
            return sorted((strip(x) for x in v), key=lambda x: json.dumps(x, sort_keys=True, default=str))
        return v
    return hashlib.sha1(json.dumps(strip(ctx), sort_keys=True, default=str).encode()).hexdigest()


def summary(aid, actor, refresh=False):
    """The asset's summary: the one kept while its records are unchanged, otherwise a new one (there is no refresh button to press)."""
    title, ctx = context(aid)
    if not ctx:
        return None
    fp = _fingerprint(ctx)
    if not refresh:
        r = pg.q("SELECT brief, made_at, model FROM atlas.asset_brief WHERE equipment_id = %s ORDER BY made_at DESC LIMIT 1", (aid,))
        if r and (r[0]["brief"] or {}).get("version") == VERSION and r[0]["brief"].get("fingerprint") == fp:
            return dict(r[0]["brief"], made_at=r[0]["made_at"], model=r[0]["model"], cached=True)
    out = dict(_tidy(G._ask(G.LLM_BRIEF, SYSTEM, f"Write the short asset summary of {title} from everything on record about it:\n" + json.dumps(ctx, default=str),
                            SCHEMA, max_tokens=4000)), fingerprint=fp)
    pg.q("INSERT INTO atlas.asset_brief (equipment_id, model, brief, made_by) VALUES (%s, %s, %s, %s)", (aid, G.LLM_BRIEF, json.dumps(out), actor))
    core.audit(actor, "asset_summary", aid, {"model": G.LLM_BRIEF})
    return dict(out, made_at=dt.datetime.now(dt.timezone.utc).isoformat(), model=G.LLM_BRIEF, cached=False)

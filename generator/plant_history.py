"""The records other systems hold about the substation plant and the network devices, in each system's own shape.

Each source keys its records its own way, as in the field, so linking them to the equipment is real work for the fusion:
- sap/AUFK _000003, sap/QMEL and sap/QMIH _000002   plant maintenance orders and notifications (keyed by equipment, exact)
- sap/MPLA/maintenance_calls_<stamp>.csv            the maintenance plan calls due in the next 12 months (keyed by equipment, exact)
- lims/oil_samples_<stamp>.csv                      the oil laboratory's results, keyed by transformer serial number and the client's
                                                    own free-text reference (some serials mistyped, one changed by a rewind)
- inspection/thermography/surveys_<stamp>.csv       thermal survey findings, keyed by the site name and the surveyor's description
- safety/incidents_<stamp>.csv, safety/lessons_<stamp>.csv  the safety system: where it happened in words, sometimes a designation
- finance/fixed_assets_<stamp>.csv                  the fixed asset register, keyed by asset number; most plant carries its equipment
                                                    number, some does not, and site civil works and protection never do
- stores/materials_<stamp>.csv, stores/stock_<stamp>.csv     materials and stock by depot
- environment/site_constraints_<stamp>.csv          council and state registers, keyed by address and lot
- environment/features_<stamp>.geojson              the mapped constraints around each site (watercourses, heritage, habitat, road works)
- studies/bus_results_<stamp>.csv                   power system study results by bus name as the study tool writes it
- protection/settings_<stamp>.csv                   the protection settings database, keyed by the relay's own name
Also returns the records the drawings and the evidence need (thermal findings, study and lesson details), and a ground truth of
every true link for testing the fusion (_generator/engineering_truth.json). Stdlib only, seeded per entity.
"""
import csv
import datetime as dt
import json
import os

from network import rng_for, move

START = dt.date(2017, 1, 1)


def _write_csv(path, header, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def _d(x):
    return x.strftime("%Y%m%d")


# ---------------------------------------------------------------------------------------------- maintenance
# class -> list of (order type, task, interval in months, cost range AUD)
SCHEDULE = {
    "TRANSFORMER": [("PM05", "Annual transformer inspection", 12, (1800, 3200)), ("PM06", "Oil sampling and dissolved gas analysis", 12, (450, 900)),
                    ("PM05", "Major service and tap changer maintenance", 72, (28000, 52000))],
    "CIRCUIT_BREAKER": [("PM05", "Circuit breaker maintenance and timing test", 48, (3500, 7800)), ("PM08", "Protection relay secondary injection test", 48, (2200, 4200))],
    "RECLOSER": [("PM05", "Recloser maintenance and controller test", 48, (1600, 3400)), ("PM05", "Recloser control battery replacement", 60, (450, 900))],
    "GAS_SWITCH": [("PM05", "Gas switch inspection and operation check", 96, (700, 1500))],
    "CAPACITOR_BANK": [("PM05", "Capacitor bank inspection and capacitance test", 12, (1800, 3600))],
    "DC_SYSTEM": [("PM05", "Battery impedance test", 12, (600, 1200))],
    "FIRE_SYSTEM": [("PM05", "Deluge system functional test", 6, (900, 1800))],
    "ISOLATOR": [("PM05", "Isolator maintenance", 96, (1500, 3200))],
}
FAILURES = {   # class -> list of (code, text, priority, cost range, probability per year)
    "TRANSFORMER": [("OIL_LEAK", "Oil leak at radiator flange", 3, (2500, 9000), 0.12), ("FAN_FAIL", "Cooling fan failed", 3, (1800, 4200), 0.08),
                    ("OLTC_WEAR", "Tap changer contact wear above limit", 2, (12000, 26000), 0.04), ("BUSHING_PD", "Partial discharge on HV bushing", 2, (18000, 45000), 0.02)],
    "CIRCUIT_BREAKER": [("MECH_SLOW", "Breaker operating time outside limit", 2, (2800, 7500), 0.05), ("RELAY_FAIL", "Protection relay self-test alarm", 2, (1500, 5200), 0.04)],
    "RECLOSER": [("BATTERY_FAIL", "Control battery low, controller alarm", 3, (500, 1200), 0.10), ("CONTROLLER_FAULT", "Controller communications fault", 3, (1200, 3800), 0.07),
                 ("HOT_JOINT", "Hot connection found on thermal survey", 2, (900, 2600), 0.04)],
    "GAS_SWITCH": [("SF6_LOW", "SF6 gas pressure low", 2, (2200, 6400), 0.02)],
    "CAPACITOR_BANK": [("CAP_UNIT_FAIL", "Capacitor unit failed (bulged can)", 2, (3500, 9800), 0.10)],
    "DC_SYSTEM": [("BATTERY_FAIL", "Battery cell impedance high", 3, (800, 3600), 0.08)],
    "FIRE_SYSTEM": [("DELUGE_VALVE", "Deluge valve failed to open on test", 2, (1500, 4800), 0.06)],
}


def _plant_work(plant, end):
    """Completed orders over the history, plant notifications, and the maintenance calls due in the next 12 months."""
    orders, notes, calls = [], [], []
    an, qn, cn = 7000000, 300000000, 900000
    for e in plant.equipment:
        cls = e["eq_class"]
        if cls not in SCHEDULE and cls not in FAILURES:
            continue
        r = rng_for(plant.seed, "plantwork", e["equipment_id"])
        since = max(START, dt.date(e["year"], 7, 1))
        for aufart, task, months, (lo, hi) in SCHEDULE.get(cls, []):
            step = dt.timedelta(days=int(months * 30.4))
            due = since + dt.timedelta(days=r.randint(0, int(months * 30.4)))
            while due <= end:
                an += 1
                done = due + dt.timedelta(days=r.randint(0, 20))
                orders.append(["C", 0, f"{an:012d}", aufart, f"{task} {e['designation'] or e['equipment_id']}"[:60], "", e["equipment_id"],
                               _d(due), _d(min(done, end)), "TECO", round(r.uniform(lo, hi), 2)])
                due += step
            if due <= end + dt.timedelta(days=365):
                cn += 1
                calls.append([f"MP{cn:07d}", e["equnr"], e["equipment_id"], due.isoformat(), aufart, f"{task} {e['designation'] or ''}".strip(),
                              round(r.uniform(lo, hi), 2), "Scheduled"])
        for code, text, prio, (lo, hi), p in FAILURES.get(cls, []):
            years = (end - since).days / 365.25
            k = sum(1 for _ in range(int(years)) if r.random() < p)
            for _ in range(k):
                qn += 1
                when = since + dt.timedelta(days=r.randint(0, max(1, (end - since).days)))
                closed = (end - when).days > 45 and r.random() < 0.85
                notes.append((f"{qn:012d}", "M3", f"{code}: {text}"[:40], when, str(prio), "NOCO" if closed else "OSNO", code, e))
                if closed or r.random() < 0.5:
                    an += 1
                    orders.append(["C", 0, f"{an:012d}", "PM01", f"Repair: {text.lower()} {e['designation'] or e['equipment_id']}"[:60],
                                   f"{qn:012d}", e["equipment_id"], _d(when), _d(when + dt.timedelta(days=r.randint(3, 40))) if closed else "",
                                   "TECO" if closed else "REL", round(r.uniform(lo, hi), 2)])
    return orders, notes, calls, an, qn, cn


def _showcase(plant, end, orders, notes, calls, an, qn, cn):
    """The Kanimbla View storyline: the F1 recloser replacement stopped by an arc flash in 2022 and now due again on condition,
    recurring voltage transients from capacitor switching on F2, and the gassing transformer 1."""
    rc = plant.get("KNV-F01-R01")
    cap = plant.get("ZS-KNV-CAP1")
    an += 1
    stop_wo = f"{an:012d}"
    orders.append(["C", 0, stop_wo, "PM07", "Recloser RC-101 replacement (stopped, see SR-2022-0134)", "", rc["equipment_id"], "20220309", "20220312",
                   "TECO", 8640.00])
    for when in ("20190614", "20211102", "20240219"):
        qn += 1
        notes.append((f"{qn:012d}", "M3", "VOLTAGE_TRANSIENT: Voltage transient on cap"[:40], dt.date(int(when[:4]), int(when[4:6]), int(when[6:])), "2", "NOCO",
                      "VOLTAGE_TRANSIENT", cap))
    an += 1
    orders.append(["C", 0, f"{an:012d}", "PM07", "Capacitor control upgrade CAP-201 (staged energisation)", "", cap["equipment_id"], "20241107", "20241121",
                   "TECO", 46800.00])
    cn += 1
    calls.append([f"MP{cn:07d}", rc["equnr"], rc["equipment_id"], (end + dt.timedelta(days=166)).isoformat(), "PM07",
                  "Recloser RC-101 replacement (condition based)", 38500.00, "Scheduled"])
    return stop_wo


def write_maintenance(plant, root, stamp, end):
    orders, notes, calls, an, qn, cn = _plant_work(plant, end)
    stop_wo = _showcase(plant, end, orders, notes, calls, an, qn, cn)
    h = ["ODQ_CHANGEMODE", "ODQ_ENTITYCNTR"]
    _write_csv(os.path.join(root, "sap", "AUFK", f"AUFK_{stamp}_000003.csv"),
               h + ["AUFNR", "AUART", "KTEXT", "QMNUM", "INVNR", "ERDAT", "IDAT2", "STAT", "COST_AUD"], orders)
    _write_csv(os.path.join(root, "sap", "QMEL", f"QMEL_{stamp}_000002.csv"), h + ["QMNUM", "QMART", "QMTXT", "QMDAT", "MZEIT", "PRIOK", "STAT", "FECOD"],
               [["C", 0, q, a, t, _d(w), "101500", p, s, c] for q, a, t, w, p, s, c, _ in notes])
    _write_csv(os.path.join(root, "sap", "QMIH", f"QMIH_{stamp}_000002.csv"), h + ["QMNUM", "EQUNR", "INVNR"],
               [["C", 0, q, e["equnr"], e["equipment_id"]] for q, _, _, _, _, _, _, e in notes])
    _write_csv(os.path.join(root, "sap", "MPLA", f"maintenance_calls_{stamp}.csv"),
               ["call_no", "EQUNR", "INVNR", "due_date", "AUART", "task", "estimated_cost_aud", "status"], calls)
    return dict(plant_orders=len(orders), plant_notifications=len(notes), maintenance_calls=len(calls)), stop_wo


# ---------------------------------------------------------------------------------------------- oil laboratory
def write_lims(plant, root, stamp, end, serials, truth):
    """Oil samples for every power transformer, about yearly. Kanimbla View transformer 1 gasses over its last year (hydrogen first,
    then some methane), matching the online monitor; a few records carry a mistyped serial, and one unit kept its pre-rewind serial."""
    rows = []
    txs = [e for e in plant.equipment if e["eq_class"] == "TRANSFORMER"]
    for e in txs:
        r = rng_for(plant.seed, "lims", e["equipment_id"])
        site = next(s for s in plant.sites if s["site_id"] == e["site_id"])
        serial = serials[e["equipment_id"]]
        alt = None
        if r.random() < 0.12:   # mistyped: two digits transposed
            s = list(serial)
            i = len(s) - 3
            s[i], s[i + 1] = s[i + 1], s[i]
            alt = "".join(s)
        rewind = e["equipment_id"] == "ZS-BWT-TX2"
        d = dt.date(max(2017, e["year"]), r.randint(1, 12), r.randint(1, 28))
        k = 0
        while d <= end:
            k += 1
            gassing = e["equipment_id"] == "ZS-KNV-TX1" and (end - d).days < 420
            h2 = r.uniform(8, 35) + (min(360, (420 - (end - d).days) * 0.95) if gassing else 0)
            ch4 = r.uniform(4, 20) + (h2 * 0.18 if gassing else 0)
            rec_serial = ("WT-81-0417" if rewind and d.year < 2019 else (alt if alt and k % 3 == 0 else serial))
            ref = r.choice([f"{site['name'].replace(' zone substation', '').replace(' transmission substation', '').upper()} T{e['designation'][-1]}",
                            f"{site['code']} {e['designation']}", f"{site['name']} transformer {e['designation'][-1]}"])
            sample = f"OL{d.year}-{r.randint(10000, 99999)}"
            interp = ("Hydrogen rising, low energy partial discharge suspected (Duval PD). Resample in 3 months." if gassing and h2 > 150
                      else "Gas levels normal for age." if h2 < 100 else "Hydrogen above typical, monitor.")
            rows.append([sample, "Australian Oil Analysis Laboratory", ref, rec_serial, d.isoformat(), "Main tank bottom valve",
                         round(h2, 1), round(ch4, 1), round(r.uniform(2, 12), 1), round(r.uniform(1, 9), 1), round(r.uniform(0, 0.4) + (0.6 if gassing and h2 > 250 else 0), 2),
                         round(r.uniform(120, 420), 0), round(r.uniform(1500, 3800), 0), round(r.uniform(6, 22), 1), round(r.uniform(0.01, 0.09), 3),
                         round(r.uniform(52, 78), 0), round(r.uniform(0.05, 0.9) + (end.year - e["year"]) * 0.01, 2), interp,
                         "3" if gassing and h2 > 250 else ("2" if h2 > 100 else "1")])
            truth.append(dict(source="lims", record=sample, equipment_id=e["equipment_id"]))
            d += dt.timedelta(days=r.randint(150, 400) if not gassing else 92)
    _write_csv(os.path.join(root, "lims", f"oil_samples_{stamp}.csv"),
               ["lab_sample_no", "laboratory", "client_reference", "serial_number", "sample_date", "sample_point", "h2_ppm", "ch4_ppm", "c2h6_ppm", "c2h4_ppm",
                "c2h2_ppm", "co_ppm", "co2_ppm", "moisture_ppm", "acidity_mgkoh_g", "breakdown_kv", "furan_2fal_ppm", "lab_interpretation", "condition_code"], rows)
    return len(rows)


# ---------------------------------------------------------------------------------------------- thermography
def thermal_findings(plant, end):
    """Annual thermal surveys of each zone substation and of the reclosers on its feeders. Most findings are small; the KNV F1
    recloser's load-side connection warms year on year after the stopped 2022 job."""
    out = []
    comp_words = {"BUSHING": "bushing", "CIRCUIT_BREAKER": "cable termination", "RECLOSER": "load side connection", "ISOLATOR": "contact",
                  "CAPACITOR_BANK": "capacitor can", "TRANSFORMER": "tank wall"}
    for s in [x for x in plant.sites if x["kind"] == "zone_substation"]:
        r = rng_for(plant.seed, "thermal", s["site_id"])
        kit = [e for e in plant.equipment if e["site_id"] == s["site_id"] and e["eq_class"] in ("BUSHING", "CIRCUIT_BREAKER", "RECLOSER", "ISOLATOR", "CAPACITOR_BANK")
               and (e["eq_class"] != "CIRCUIT_BREAKER" or e.get("bay"))]
        for year in range(2022, end.year + 1):
            when = dt.date(year, 3, r.randint(4, 20))
            if when > end:
                continue
            sid = f"TS-{s['code']}-{year}"
            picks = r.sample(kit, k=min(len(kit), r.randint(2, 4)))
            if s["code"] == "KNV":
                picks = [plant.get("KNV-F01-R01")] + [p for p in picks if p["equipment_id"] != "KNV-F01-R01"][:2]
            for i, e in enumerate(picks, 1):
                ambient = r.uniform(22, 31)
                if e["equipment_id"] == "KNV-F01-R01":
                    rise = {2022: 6.0, 2023: 13.0, 2024: 22.0, 2025: 37.0, 2026: 44.0}.get(year, 10)
                else:
                    rise = r.choice([r.uniform(1.5, 6), r.uniform(1.5, 6), r.uniform(6, 14), r.uniform(14, 30) if r.random() < 0.15 else r.uniform(2, 8)])
                ref = ambient + r.uniform(4, 9)
                mx = ref + rise
                sev = "Priority 1" if rise > 40 else "Priority 2" if rise > 20 else "Priority 3" if rise > 10 else "Priority 4"
                desig = e["designation"] or (plant.get(e["parent_id"])["designation"] if e.get("parent_id") else "")
                phase = r.choice(["A", "B", "C"])
                text = (f"{desig} {comp_words.get(e['eq_class'], 'component')} {phase} phase" if s["code"] != "KNV" or i > 1
                        else f"RC-101 load side connection {phase} phase (F1)")
                if e["eq_class"] == "BUSHING":
                    text = f"{plant.get(e['parent_id'])['designation']} {'HV' if 'HV' in e['equipment_id'] else 'LV'} bushing {phase} phase"
                out.append(dict(survey_id=sid, site=s, site_text=s["name"].replace(" zone substation", " ZS"), when=when, n=i, equipment=e, text=text,
                                max_c=round(mx, 1), ref_c=round(ref, 1), delta_c=round(rise, 1), ambient_c=round(ambient, 1), load_pct=round(r.uniform(35, 85)),
                                severity=sev, kind=e["eq_class"],
                                action={"Priority 1": "Repair immediately", "Priority 2": "Repair at the next opportunity",
                                        "Priority 3": "Monitor, repair when convenient", "Priority 4": "Monitor at the next survey"}[sev]))
    return out


def write_thermal(findings, root, stamp, truth):
    rows = []
    for f in findings:
        img = f"inspection/thermography/{f['survey_id']}/IR_{f['n']:04d}.jpg"
        vis = f"inspection/thermography/{f['survey_id']}/DC_{f['n']:04d}.jpg"
        f["ir_file"], f["vis_file"] = img, vis
        rows.append([f["survey_id"], f["site_text"], f["when"].isoformat(), img, vis, f["text"], f["max_c"], f["ref_c"], f["delta_c"], f["ambient_c"], 0.95,
                     f["load_pct"], f["severity"], f["action"]])
        truth.append(dict(source="thermal", record=f"{f['survey_id']}/{f['n']}", equipment_id=f["equipment"]["equipment_id"]))
    _write_csv(os.path.join(root, "inspection", "thermography", f"surveys_{stamp}.csv"),
               ["survey_id", "site", "survey_date", "ir_image", "visible_image", "component", "max_temp_c", "reference_temp_c", "delta_t_c", "ambient_c",
                "emissivity", "load_pct", "severity", "recommendation"], rows)
    return len(rows)


# ---------------------------------------------------------------------------------------------- safety
INCIDENT_KINDS = [
    ("Arc flash", "High", "Inadequate isolation and switching sequence", "Updated switching procedure; second-person verification of isolation",
     "Recloser replacement", "RECLOSER"),
    ("Electrical shock", "Medium", "Induced voltage on an isolated line", "Confirm earthing per DN-ENG-0022 before contact", "Line maintenance", "GAS_SWITCH"),
    ("Fall from platform", "Medium", "Elevated work platform outrigger on soft ground", "Ground assessment before set-up", "Pole top work", "RECLOSER"),
    ("Vehicle strike at gate", "Low", "Reversing without a spotter", "Spotter required inside substation", "Site access", "CIRCUIT_BREAKER"),
    ("Near miss: third-party contact", "Medium", "Excavator working inside the exclusion zone", "Dial before you dig check and site supervision",
     "Third-party works", "GAS_SWITCH"),
    ("Oil spill", "Low", "Drain valve left partly open after sampling", "Valve position check on the sampling checklist", "Oil sampling", "TRANSFORMER"),
    ("Dropped object", "Low", "Tool not tethered at height", "Tool lanyards at height", "Pole top work", "RECLOSER"),
    ("Voltage transient after capacitor switching", "Medium", "Incorrect closing sequence", "Pre-switching voltage check and staged energisation",
     "Capacitor switching", "CAPACITOR_BANK"),
]


def write_safety(plant, root, stamp, end, stop_wo, truth):
    """The safety system's incidents (where it happened, in words) and the lessons learned from them."""
    incidents, lessons = [], []
    r = rng_for(plant.seed, "safety_incidents")
    zones = [s for s in plant.sites if s["kind"] == "zone_substation"]
    n = 0
    # the showcase incidents first
    fixed = [
        ("SR-2022-0134", dt.date(2022, 3, 12), "ZS-KNV", "KNV-F01-R01", "Kanimbla View, feeder 1 recloser", "RC-101 (F1)", 0, stop_wo),
        ("SR-2019-0041", dt.date(2019, 6, 14), "ZS-KNV", "ZS-KNV-CAP1", "Kanimbla View ZS, 22 kV capacitor bank", "CAP-201, feeder 2 transient", 7, ""),
        ("SR-2017-0088", dt.date(2017, 9, 3), "ZS-KNV", "KNV-F03-G02", "Feeder 3, Megalong Road crossing", "", 4, ""),
    ]
    for no, when, site_id, eq, where, asset_text, kind_i, wo in fixed:
        k = INCIDENT_KINDS[kind_i]
        site = next(s for s in plant.sites if s["site_id"] == site_id)
        incidents.append([no, when.isoformat(), site["name"], where, asset_text, k[4], k[0], f"{k[0]} during {k[4].lower()}.", k[2], k[1], k[3],
                          f"LL-{when.year}-{n + 1:02d}", wo, "Closed"])
        truth.append(dict(source="incident", record=no, equipment_id=eq))
        lessons.append([f"LL-{when.year}-{n + 1:02d}", f"{k[0]}: {k[4].lower()}", f"{k[2]}. {k[3]}.", k[5], k[4], k[3],
                        {0: "DN-OPS-5678", 7: "DN-ENG-0610", 4: "DN-HSE-0011"}[kind_i], (when + dt.timedelta(days=40)).isoformat()])
        n += 1
    for y in range(2016, end.year + 1):
        for _ in range(r.randint(3, 6)):
            k = r.choice(INCIDENT_KINDS)
            site = r.choice(zones)
            cands = [e for e in plant.equipment if e["site_id"] == site["site_id"] and e["eq_class"] == k[5]]
            if not cands:
                continue
            e = r.choice(cands)
            when = dt.date(y, r.randint(1, 12), r.randint(1, 28))
            if when > end:
                continue
            n += 1
            no = f"SR-{y}-{r.randint(1000, 9999):04d}"
            style = r.random()
            asset_text = (e["designation"] or "") if style < 0.45 else (e.get("legacy_tag") or "") if style < 0.6 else ""
            fno = e.get("feeder_id", "")[-1:] if e.get("feeder_id") else ""
            where = f"{site['name'].replace(' zone substation', '')}{', feeder ' + fno if fno else ' ZS'}"
            incidents.append([no, when.isoformat(), site["name"], where, asset_text, k[4], k[0], f"{k[0]} during {k[4].lower()}.", k[2], k[1], k[3],
                              "", "", "Closed"])
            truth.append(dict(source="incident", record=no, equipment_id=e["equipment_id"]))
    _write_csv(os.path.join(root, "safety", f"incidents_{stamp}.csv"),
               ["incident_no", "event_date", "site", "location", "asset_reference", "job_type", "event_type", "description", "cause", "severity",
                "controls", "lesson_no", "work_order", "status"], incidents)
    _write_csv(os.path.join(root, "safety", f"lessons_{stamp}.csv"),
               ["lesson_no", "title", "summary", "applies_to_class", "applies_to_job", "controls", "standard", "issued_on"], lessons)
    return dict(incidents=len(incidents), lessons=len(lessons)), lessons


# ---------------------------------------------------------------------------------------------- finance
def write_finance(plant, root, stamp, end, truth):
    """The fixed asset register. Replacement cost and remaining life per item; the site civil works and protection as group assets."""
    rows = []
    crc = {"TRANSFORMER": (2.4e6, 4.8e6), "CIRCUIT_BREAKER": (120e3, 380e3), "ISOLATOR": (35e3, 80e3), "BUSBAR": (220e3, 640e3),
           "CAPACITOR_BANK": (480e3, 820e3), "RECLOSER": (42e3, 68e3), "GAS_SWITCH": (18e3, 32e3), "DC_SYSTEM": (60e3, 140e3),
           "STATION_TRANSFORMER": (40e3, 90e3), "FIRE_SYSTEM": (180e3, 420e3), "OIL_SEPARATOR": (90e3, 210e3)}
    life = {"TRANSFORMER": 50, "CIRCUIT_BREAKER": 40, "ISOLATOR": 45, "BUSBAR": 50, "CAPACITOR_BANK": 30, "RECLOSER": 25, "GAS_SWITCH": 35,
            "DC_SYSTEM": 15, "STATION_TRANSFORMER": 40, "FIRE_SYSTEM": 30, "OIL_SEPARATOR": 50}
    cls_of = {"TRANSFORMER": "ZS_PLANT", "CIRCUIT_BREAKER": "ZS_SWITCHGEAR", "ISOLATOR": "ZS_SWITCHGEAR", "BUSBAR": "ZS_SWITCHGEAR",
              "CAPACITOR_BANK": "ZS_PLANT", "RECLOSER": "OH_SWITCHGEAR", "GAS_SWITCH": "OH_SWITCHGEAR", "DC_SYSTEM": "ZS_SECONDARY",
              "STATION_TRANSFORMER": "ZS_PLANT", "FIRE_SYSTEM": "ZS_CIVIL", "OIL_SEPARATOR": "ZS_CIVIL"}
    k = 4000000000
    for e in plant.equipment:
        if e["eq_class"] not in crc or e.get("parent_id"):
            continue
        r = rng_for(plant.seed, "finance", e["equipment_id"])
        k += 1
        lo, hi = crc[e["eq_class"]]
        if e["eq_class"] == "TRANSFORMER":
            lo, hi = lo * e["rating"] / 30, hi * e["rating"] / 30
        c = r.uniform(lo, hi)
        age = end.year - e["year"]
        L = life[e["eq_class"]]
        rem = max(0, L - age)
        wdv = c * rem / L
        site = next(s for s in plant.sites if s["site_id"] == e["site_id"])
        missing = r.random() < 0.06
        nxt = ""
        ref = "Repex" if rem <= 5 else ""
        if e["equipment_id"] == "KNV-F01-R01":
            nxt, ref = "FY2027", "Repex (condition based)"
        elif rem <= 3:
            nxt = f"FY{end.year + 1 + r.randint(0, 2)}"
        if e["equipment_id"] == "ZS-KNV-TX1":
            nxt, ref = "FY2029", "RIT-D 2028"
        rows.append([f"{k:010d}", "0", cls_of[e["eq_class"]], f"{site['name']} {e['designation'] or ''} {e['description']}"[:50],
                     "" if missing else e["equnr"], site["name"], f"{e['year']}0701", round(c * (0.55 + 0.01 * min(age, 30)), 0), round(c, 0), round(wdv, 0),
                     L, rem, round(c * r.uniform(0.006, 0.02), 0), "", nxt, ref])
        truth.append(dict(source="finance", record=f"{k:010d}", equipment_id=e["equipment_id"], key="missing" if missing else "equnr"))
    for s in plant.sites:   # group assets: civil works, protection and control
        r = rng_for(plant.seed, "finance_site", s["site_id"])
        for txt, base, L in (("Civil works and buildings", r.uniform(3.2e6, 7.5e6), 60), ("Protection, control and communications", r.uniform(1.1e6, 2.6e6), 20)):
            k += 1
            age = end.year - max(s["commissioned"], 2006 if "Protection" in txt else s["commissioned"])
            rows.append([f"{k:010d}", "0", "ZS_CIVIL" if "Civil" in txt else "ZS_SECONDARY", f"{s['name']} {txt}"[:50], "", s["name"],
                         f"{s['commissioned']}0701", round(base * 0.6, 0), round(base, 0), round(base * max(0, L - age) / L, 0), L, max(0, L - age),
                         round(base * 0.008, 0), "", "", ""])
            truth.append(dict(source="finance", record=f"{k:010d}", site_id=s["site_id"], key="group"))
    _write_csv(os.path.join(root, "finance", f"fixed_assets_{stamp}.csv"),
               ["ANLN1", "ANLN2", "ANLKL", "TXT50", "EQUNR", "site", "AKTIV", "acquisition_value_aud", "replacement_cost_aud", "written_down_value_aud",
                "useful_life_years", "remaining_life_years", "annual_maintenance_budget_aud", "last_overhaul", "next_replacement", "investment_reference"], rows)
    return len(rows)


# ---------------------------------------------------------------------------------------------- stores
MATERIALS = [
    ("M100101", "Recloser, NOJA OSM38 with RC10 controller", "SWGR", "NOJA OSM38", "EA", 58400), ("M100102", "Recloser, Schneider U-Series with ADVC3", "SWGR", "Schneider U-Series", "EA", 61200),
    ("M100110", "Recloser control battery 12 V 26 Ah", "SPARES", "RECLOSER", "EA", 420), ("M100120", "Gas switch, Schneider RL27", "SWGR", "Schneider RL27", "EA", 24800),
    ("M100130", "Vacuum circuit breaker truck, ABB VD4 22 kV", "SWGR", "ABB VD4", "EA", 138000), ("M100140", "Protection relay SEL-751", "PROT", "SEL-751", "EA", 7900),
    ("M100150", "Transformer oil, inhibited, 205 L drum", "OIL", "TRANSFORMER", "DRUM", 1350), ("M100160", "HV bushing 66 kV condenser type", "SPARES", "TRANSFORMER", "EA", 18400),
    ("M100170", "Silica gel breather cartridge", "SPARES", "TRANSFORMER", "EA", 260), ("M100180", "Capacitor unit 139 kVAr", "SPARES", "CAPACITOR_BANK", "EA", 3900),
    ("M100190", "Insulator, polymer pin 22 kV", "LINE", "LINE", "EA", 86), ("M100200", "Connector, compression, AAC Mars", "LINE", "LINE", "EA", 34),
    ("M100210", "Earthing kit, portable 22 kV", "TOOLS", "EARTHING", "EA", 2100), ("M100220", "Fuse link, 40 A expulsion", "SPARES", "FUSE", "EA", 48),
    ("M100230", "Cross-arm, hardwood 2.4 m", "LINE", "POLE", "EA", 310), ("M100240", "Surge arrester, 22 kV metal oxide", "SPARES", "SURGE_ARRESTER", "EA", 410),
    ("M100250", "Primary injection test set", "TOOLS", "TEST", "EA", 0), ("M100260", "Thermal imaging camera", "TOOLS", "TEST", "EA", 0),
]


def write_stores(plant, root, stamp):
    depots = [d["code"] for d in plant.net.cfg["depots"]]
    stock = []
    for m in MATERIALS:
        r = rng_for(plant.seed, "stock", m[0])
        for d in depots:
            q = r.choice([0, 1, 2, 3, 5, 8, 12, 20]) if m[2] in ("SWGR", "PROT") else r.randint(0, 60)
            if m[0] == "M100101" and d == "RNG":
                q = 1
            stock.append([m[0], d, "0001", q, r.randint(0, min(q, 2)) if q else 0])
    _write_csv(os.path.join(root, "stores", f"materials_{stamp}.csv"), ["MATNR", "MAKTX", "MATKL", "used_for", "MEINS", "unit_price_aud"], MATERIALS)
    _write_csv(os.path.join(root, "stores", f"stock_{stamp}.csv"), ["MATNR", "WERKS", "LGORT", "LABST", "reserved"], stock)
    return len(stock)


# ---------------------------------------------------------------------------------------------- environment and approvals
def write_environment(plant, root, stamp, end, truth):
    """Council and state register entries per site (by address and lot) and the mapped features around each site."""
    rows, feats = [], []
    for s in plant.sites:
        r = rng_for(plant.seed, "environment", s["site_id"])
        rural = s["area"] == "RNG"
        entries = [("Bushfire", f"Bush fire prone land, {'BAL-29' if rural else 'BAL-12.5'}", "NSW RFS bush fire prone land map", "Current", ""),
                   ("Planning approval", "Zone substation development consent", f"DA-{s['commissioned']}-{r.randint(100, 999)}", "Current", "")]
        if rural or r.random() < 0.3:
            entries.append(("Biodiversity", "Threatened ecological community within 200 m (Blue Mountains Shale Cap Forest)" if rural
                            else "Native vegetation patch adjoining the site", "BC Act 2016 listing", "Current", ""))
        if r.random() < 0.25 or s["site_id"] == "ZS-KNV":
            entries.append(("Heritage", "Local heritage item adjoining: former railway gatehouse", f"LEP heritage item I{r.randint(100, 990)}", "Current", ""))
        if s["site_id"] == "ZS-KNV":
            entries.append(("Access", "Road works on the access road: lane closures and traffic control needed", "Council road occupancy RO-2026-118",
                            "Current", "2027-10-31"))
        if r.random() < 0.35:
            entries.append(("Neighbours", "Residential neighbours within 100 m: notify before night works", "Community notification register", "Current", ""))
        for typ, detail, ref, status, until in entries:
            rid = f"ENV-{s['code']}-{len(rows) + 1:04d}"
            rows.append([rid, s["name"].replace(" zone substation", "").replace(" transmission substation", "") + " substation", s["address"], s["lot"], typ,
                         detail, ref, status, until])
            truth.append(dict(source="environment", record=rid, site_id=s["site_id"]))
        # mapped features: a watercourse with its buffer, the access route, and the habitat or heritage where listed
        lat, lon = s["lat"], s["lon"]
        w0, w1 = move(lat, lon, r.uniform(0, 360), 180), move(lat, lon, r.uniform(0, 360), 260)
        feats.append(dict(type="Feature", properties=dict(site=s["name"], layer="watercourse", name=f"{r.choice(['Kanimbla', 'Grose', 'Mulgoa', 'Cattai', 'Ourimbah'])} Creek tributary",
                                                         buffer_m=100), geometry=dict(type="LineString", coordinates=[[w0[1], w0[0]], [w1[1], w1[0]]])))
        g = move(lat, lon, r.uniform(0, 360), 70)
        feats.append(dict(type="Feature", properties=dict(site=s["name"], layer="access_route", name="Access road to the substation gate"),
                          geometry=dict(type="LineString", coordinates=[[lon, lat], [g[1], g[0]]])))
        if rural or s["site_id"] == "ZS-KNV":
            c = move(lat, lon, r.uniform(0, 360), 150)
            ring = [move(c[0], c[1], b, 90) for b in range(0, 360, 45)]
            feats.append(dict(type="Feature", properties=dict(site=s["name"], layer="habitat", name="Threatened ecological community"),
                              geometry=dict(type="Polygon", coordinates=[[[p[1], p[0]] for p in ring + ring[:1]]])))
        if s["site_id"] == "ZS-KNV":
            a, b = move(lat, lon, 30, 60), move(lat, lon, 30, 420)
            feats.append(dict(type="Feature", properties=dict(site=s["name"], layer="road_works", name="Road works, lane closures until Oct 2027"),
                              geometry=dict(type="LineString", coordinates=[[a[1], a[0]], [b[1], b[0]]])))
    _write_csv(os.path.join(root, "environment", f"site_constraints_{stamp}.csv"),
               ["record_id", "site_name", "address", "lot", "constraint_type", "detail", "reference", "status", "valid_until"], rows)
    path = os.path.join(root, "environment", f"features_{stamp}.geojson")
    with open(path, "w") as f:
        json.dump(dict(type="FeatureCollection", features=feats), f)
    return len(rows)


# ---------------------------------------------------------------------------------------------- studies and protection
def study_results(plant, end):
    """Fault level and voltage study per zone substation (the planning study tool's bus results)."""
    out = []
    for s in [x for x in plant.sites if x["kind"] == "zone_substation"]:
        r = rng_for(plant.seed, "study", s["site_id"])
        year = end.year - r.randint(0, 2)
        for bus in ("A", "B"):
            for scen in ("System normal", "N-1, one transformer out", "Capacitor bank switching"):
                f3 = r.uniform(5.5, 11.5) * (1.12 if scen == "System normal" else 0.82)
                rise = (r.uniform(2.6, 4.2) if s["site_id"] == "ZS-KNV" and bus == "B" else r.uniform(0.8, 2.2)) if scen == "Capacitor bank switching" else 0.0
                out.append(dict(site=s, study_id=f"PS-{s['code']}-{year}", bus_text=f"{s['code']} {s['kv_lv']}kV BUS {bus}", bus=bus, scenario=scen,
                                f3=round(f3, 2), f1=round(f3 * r.uniform(0.6, 0.9), 2), rating=25.0, vpu=round(r.uniform(0.97, 1.03), 3),
                                rise=round(rise, 2), loading=round(r.uniform(48, 96) * (1.6 if "N-1" in scen else 1), 1), year=year))
    return out


def write_studies(results, root, stamp, truth):
    rows = []
    for x in results:
        finding = ("Voltage rise on capacitor switching above the 3 percent planning limit: stage the bank energisation." if x["rise"] > 3 else
                   "Loading above firm rating with one transformer out." if x["loading"] > 100 else "Within limits.")
        x["finding"] = finding
        rows.append([x["study_id"], "DIgSILENT PowerFactory 2026", x["bus_text"], x["scenario"], x["f3"], x["f1"], x["rating"], x["vpu"], x["rise"],
                     x["loading"], finding])
        truth.append(dict(source="study", record=f"{x['study_id']}/{x['bus_text']}/{x['scenario']}", equipment_id=f"{x['site']['site_id']}-BUS{x['bus']}"))
    _write_csv(os.path.join(root, "studies", f"bus_results_{stamp}.csv"),
               ["study_id", "tool", "bus", "scenario", "fault_3ph_ka", "fault_1ph_ka", "switchgear_rating_ka", "voltage_pu", "voltage_rise_pct",
                "loading_pct", "finding"], rows)
    return len(rows)


def write_protection(plant, root, stamp, truth):
    """Relay settings from the protection settings database. The relay is named as the protection engineers name it."""
    rows = []
    for e in plant.equipment:
        if e["eq_class"] != "PROTECTION_RELAY":
            continue
        parent = plant.get(e["parent_id"])
        site = next(s for s in plant.sites if s["site_id"] == e["site_id"])
        r = rng_for(plant.seed, "settings", e["equipment_id"])
        name = f"{site['code']} {parent['designation'] or parent['equipment_id']} {('87T' if e['equipment_id'].endswith('87T') else 'REL')}"
        funcs = [("87T", "Differential", "Idiff> 0.3 pu, slope 30%")] if e["equipment_id"].endswith("87T") else \
            [("51", "Phase overcurrent", f"Ip {r.choice([300, 400, 480, 600])} A, TMS {r.choice([0.10, 0.15, 0.20])}, IEC SI"),
             ("51N", "Earth fault", f"Ie {r.choice([40, 60, 80])} A, TMS {r.choice([0.10, 0.15])}, IEC SI"),
             ("79", "Auto-reclose", "2 shots, dead times 1 s and 15 s") if parent["eq_class"] in ("CIRCUIT_BREAKER",) and parent.get("feeder_id") else
             ("50", "Instantaneous overcurrent", f"I>> {r.choice([2400, 3000, 3600])} A")]
        for code, fn, val in funcs:
            rows.append([name, e["model"], code, fn, val, f"{2018 + r.randint(0, 8)}-0{r.randint(1, 9)}-1{r.randint(0, 9)}", f"v{r.randint(2, 7)}", "Protection engineering"])
        truth.append(dict(source="protection", record=name, equipment_id=e["equipment_id"]))
    _write_csv(os.path.join(root, "protection", f"settings_{stamp}.csv"),
               ["relay", "relay_model", "ansi_code", "function", "setting", "applied_on", "settings_version", "approved_by"], rows)
    return len(rows)


def write_all(plant, root, stamp, end):
    """Every source of this module; returns (counts, the records the drawings and evidence need, the ground truth)."""
    truth = []
    serials = {e["equipment_id"]: dict(plant.characteristics(e))["SERIAL_NUMBER"] for e in plant.equipment if e["eq_class"] == "TRANSFORMER"}
    res, stop_wo = write_maintenance(plant, root, stamp, end)
    res["oil_samples"] = write_lims(plant, root, stamp, end, serials, truth)
    findings = thermal_findings(plant, end)
    res["thermal_findings"] = write_thermal(findings, root, stamp, truth)
    s, lessons = write_safety(plant, root, stamp, end, stop_wo, truth)
    res.update(s)
    res["fixed_assets"] = write_finance(plant, root, stamp, end, truth)
    res["stock_rows"] = write_stores(plant, root, stamp)
    res["site_constraints"] = write_environment(plant, root, stamp, end, truth)
    studies = study_results(plant, end)
    res["study_rows"] = write_studies(studies, root, stamp, truth)
    res["relay_settings"] = write_protection(plant, root, stamp, truth)
    return res, dict(findings=findings, studies=studies, lessons=lessons, serials=serials), truth

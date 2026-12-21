"""The national grid's source files: what a distributor's planners receive about the networks beyond its own, written into the landing
volume in each source's native shape.

- grid/ga/: the national electricity infrastructure layers (GeoJSON, GDA2020 longitude and latitude, in the shape of Geoscience
  Australia's layers): transmission substations (with converter stations and the distributor's bulk supply points, which the
  transmission company owns), transmission lines and major power stations.
- grid/aemo/interconnectors.csv: AEMO's interconnectors between the NEM regions (MMS INTERCONNECTOR ids and regions), with the
  indicative nominal limits and the line features that make each one; grid/aemo/regions.csv: the NEM regions (MMS REGION) and the
  separate systems beside them.
- grid/connection_points.csv: the distributor's register of its transmission connection points: the transmission node identity (TNI)
  AEMO registers, the marginal loss factor, the maximum demand in the connection agreement and the lines into each.
- grid/easement/<company>_easement_vegetation_<year>.csv: each transmission company's easement vegetation survey (aerial LiDAR) by
  line section of about 15 km: spans surveyed, spans needing work, the worst clearance against the required clearance.

The reference data is grid_ref.py (modelled from public knowledge of the networks; see there). Stdlib only; local or volume paths.
"""
import csv
import datetime as dt
import json
import math
import os
import random

import grid_ref as G

KIND_CLASS = {"substation": "Transmission Substation", "converter": "Converter Station"}
FUEL = {"black_coal": "Black coal", "brown_coal": "Brown coal", "gas": "Natural gas", "hydro": "Hydro", "pumped_hydro": "Pumped hydro",
        "wind": "Wind", "solar": "Solar", "battery": "Battery"}
STATUS = {"operating": "Operational", "under_construction": "Under construction", "planned": "Proposed"}
STATE_NAME = {"QLD": "Queensland", "NSW": "New South Wales", "ACT": "Australian Capital Territory", "VIC": "Victoria", "SA": "South Australia",
              "TAS": "Tasmania", "WA": "Western Australia", "NT": "Northern Territory"}
# the minimum vegetation clearance each company's easement standard sets, metres (indicative), and a typical span length, km
REQUIRED_M = {500: 6.4, 400: 5.8, 330: 5.5, 320: 5.2, 275: 5.0, 220: 4.5, 150: 3.5, 132: 3.0, 110: 3.0, 80: 2.5}
SPAN_KM = {500: 0.45, 400: 0.42, 330: 0.40, 320: 0.40, 275: 0.37, 220: 0.33, 150: 0.30, 132: 0.25, 110: 0.25, 80: 0.22}
SECTION_KM = 15.0


def _state(region, lat, lon):
    """The state a node sits in (the ACT is inside New South Wales' region)."""
    st = G.STATE_OF[region]
    if st == "NSW" and -35.93 < lat < -35.12 and 148.76 < lon < 149.40:
        return "ACT"
    return st


def km(a, b):
    la1, lo1 = map(math.radians, a)
    la2, lo2 = map(math.radians, b)
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(h))


def _route(code, pts):
    """A line's route: its ends and angle points, each long run bent at an angle tower or two (seeded by the line, so every export of the
    same line draws the same route). Transmission routes are straight runs between angle towers, turned round towns, ranges and water."""
    r = random.Random(f"route:{code}")
    out = [pts[0]]
    for a, b in zip(pts, pts[1:]):
        d = km(a, b)
        n = 0 if d < 6 else 1 if d < 40 else 2 if d < 120 else 3
        for i in range(1, n + 1):
            t = i / (n + 1) + r.uniform(-0.08, 0.08)
            off = r.uniform(-0.035, 0.035) * d   # sideways, km
            la, lo = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
            # perpendicular to the run, in degrees
            dy, dx = (b[0] - a[0]), (b[1] - a[1]) * math.cos(math.radians(la))
            norm = math.hypot(dx, dy) or 1
            la += (dx / norm) * off / 110.54
            lo += (-dy / norm) * off / (111.32 * math.cos(math.radians(la)))
            out.append((round(la, 5), round(lo, 5)))
        out.append(b)
    return out


def _length(path):
    return sum(km(a, b) for a, b in zip(path, path[1:]))


def _cut(path, step):
    """The route cut into sections of about `step` km: [(from_km, to_km, [points])]."""
    total = _length(path)
    n = max(1, round(total / step))
    edges = [total * i / n for i in range(n + 1)]
    out, acc, cur = [], 0.0, [path[0]]
    seg = [(a, b, km(a, b)) for a, b in zip(path, path[1:])]
    k = 1
    for a, b, d in seg:
        start = acc
        while k <= n and edges[k] <= start + d + 1e-9:
            t = (edges[k] - start) / d if d else 0
            p = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
            cur.append(p)
            out.append((edges[k - 1], edges[k], cur))
            cur, k = [p], k + 1
        cur.append(b)
        acc += d
    return [(f, t, [(round(x, 5), round(y, 5)) for x, y in pts]) for f, t, pts in out]


def _pressure(pts):
    """How much of an easement section needs vegetation work, from the forest it runs through (grid_ref.FOREST)."""
    mid = pts[len(pts) // 2]
    p = G.EASEMENT_BASE
    for _, la, lo, rad, extra in G.FOREST:
        d = km(mid, (la, lo))
        if d < rad:
            p += extra * (1 - (d / rad) ** 2)
    return min(p, 0.45)


def build(cfg):
    """Nodes, lines, interconnectors and connection points as one model (the writers export it in each source's shape)."""
    from network import Network
    net = Network(cfg)
    net._bulk_supply()   # the distributor's bulk supply points (position, capacity) as the network build places them
    nodes = {}
    for n in G.NODES:
        code, name, kind, region, kv, lat, lon = n[:7]
        fuel, mw, operator, status, note = (list(n[7:]) + [None] * 5)[:5]
        nodes[code] = dict(code=code, name=name, kind=kind, region=region, kv=kv, lat=lat, lon=lon, fuel=fuel, mw=mw,
                           operator=operator or (G.REGIONS[region][2] if kind != "power_station" else None), status=status or "operating",
                           note=note, state=_state(region, lat, lon))
    for b in net.bsps:   # the distributor's bulk supply points: the transmission company's 330/132 kV substations
        link = G.BSP_LINKS[b["bsp_id"]]
        short = b["name"].replace(" bulk supply point", "")
        nodes[b["bsp_id"]] = dict(code=b["bsp_id"], name=short, kind="substation", region="NSW1", kv="330/132", lat=round(b["lat"], 5),
                                  lon=round(b["lon"], 5), fuel=None, mw=None, operator=link["tnsp"], status="operating", note=link["note"],
                                  state="NSW", bsp_id=b["bsp_id"])
    lines = []
    for l in G.LINES:
        code, a, b, kv, circuits = l[:5]
        status, way, flag = (list(l[5:]) + [None] * 3)[:3]
        pts = [(nodes[a]["lat"], nodes[a]["lon"])] + list(way or []) + [(nodes[b]["lat"], nodes[b]["lon"])]
        path = _route(code, pts) if flag != "DC" else pts
        lines.append(dict(code=code, a=a, b=b, kv=kv, circuits=circuits, status=status or "operating", path=path,
                          current="DC" if flag == "DC" else "AC", cls="Underground" if flag == "cable" else
                          ("Submarine" if code in ("DC-BASS", "DC-MARI") else "Underground" if code in ("DC-MURR", "DC-TERR") else "Overhead")))
    for bsp, link in G.BSP_LINKS.items():   # the 330 kV lines into the bulk supply points
        for i, (other, circuits) in enumerate(link["lines"]):
            code = f"T330-{bsp[4:]}-{i + 1}"
            pts = [(nodes[other]["lat"], nodes[other]["lon"]), (nodes[bsp]["lat"], nodes[bsp]["lon"])]
            lines.append(dict(code=code, a=other, b=bsp, kv=330, circuits=circuits, status="operating", path=_route(code, pts), current="AC",
                              cls="Overhead", ours=True))
    for x in lines:
        x["km"] = round(_length(x["path"]), 1)
    return nodes, lines, net.bsps


def _line_name(x, nodes):
    a, b = nodes[x["a"]]["name"], nodes[x["b"]]["name"]
    kv = f"{x['kv']} kV" + (" HVDC" if x["current"] == "DC" else "")
    return f"{a} to {b} {kv}" + (" (No. 1 and No. 2)" if x["circuits"] == 2 else f" ({x['circuits']} circuits)" if x["circuits"] > 2 else "")


def _feature_id(code):
    return f"GA-{code}"


def _geojson(path, features, name):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump({"type": "FeatureCollection", "name": name, "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::7844"}},
                   "features": features}, f)


def write_all(cfg, root, stamp):
    nodes, lines, bsps = build(cfg)
    revised = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:]}"
    out = os.path.join(root, "grid")
    # ---- substations (with converter stations and the bulk supply points) and power stations
    subs, stations = [], []
    for n in nodes.values():
        props = dict(FEATUREID=_feature_id(n["code"]), NAME=n["name"], OPERATOR=n["operator"], STATE=STATE_NAME[n["state"]],
                     OPERATIONALSTATUS=STATUS[n["status"]], VOLTAGEKV=n["kv"], SPATIALCONFIDENCE=3, REVISED=revised, COMMENT=n["note"])
        geom = {"type": "Point", "coordinates": [n["lon"], n["lat"]]}
        if n["kind"] == "power_station":
            props.update(CLASS="Power Station", PRIMARYFUELTYPE=FUEL[n["fuel"]], GENERATIONMW=n["mw"], FEATURETYPE="Major Power Station")
            stations.append({"type": "Feature", "properties": props, "geometry": geom})
        else:
            props.update(CLASS=KIND_CLASS[n["kind"]], FEATURETYPE="Electricity Transmission Substation",
                         STORAGEMW=n["mw"] if n.get("fuel") == "battery" else None)
            subs.append({"type": "Feature", "properties": props, "geometry": geom})
    _geojson(os.path.join(out, "ga", "electricity_transmission_substations.geojson"), subs, "Electricity_Transmission_Substations")
    _geojson(os.path.join(out, "ga", "major_power_stations.geojson"), stations, "Major_Power_Stations")
    # ---- lines
    feats = []
    for x in lines:
        a, b = nodes[x["a"]], nodes[x["b"]]
        props = dict(FEATUREID=_feature_id(x["code"]), NAME=_line_name(x, nodes), OPERATOR=G.REGIONS[a["region"]][2] if not x.get("ours") else "Transgrid",
                     CAPACITYKV=x["kv"], CIRCUITS=x["circuits"], CURRENTTYPE=x["current"], CLASS=x["cls"], OPERATIONALSTATUS=STATUS[x["status"]],
                     STATE=STATE_NAME[a["state"]] if a["state"] == b["state"] else f"{STATE_NAME[a['state']]}; {STATE_NAME[b['state']]}",
                     FROM_SUBSTATION=a["name"], TO_SUBSTATION=b["name"], LENGTH_KM=x["km"], SPATIALCONFIDENCE=3, REVISED=revised,
                     FEATURETYPE="Electricity Transmission Line")
        feats.append({"type": "Feature", "properties": props, "geometry": {"type": "LineString", "coordinates": [[p[1], p[0]] for p in x["path"]]}})
    _geojson(os.path.join(out, "ga", "electricity_transmission_lines.geojson"), feats, "Electricity_Transmission_Lines")
    # ---- AEMO interconnectors
    os.makedirs(os.path.join(out, "aemo"), exist_ok=True)
    with open(os.path.join(out, "aemo", "interconnectors.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["INTERCONNECTORID", "NAME", "REGIONFROM", "REGIONTO", "TYPE", "STATUS", "NOMINAL_FROM_TO_MW", "NOMINAL_TO_FROM_MW",
                    "DESCRIPTION", "LINE_FEATUREIDS", "LASTCHANGED"])
        for ic in G.INTERCONNECTORS:
            w.writerow([ic["id"], ic["name"], ic["frm"], ic["to"], ic["type"], STATUS[ic["status"]], ic["fwd"], ic["rev"], ic["note"],
                        ";".join(_feature_id(c) for c in ic["lines"]), f"{revised} 00:00:00"])
    # ---- regions (the MMS REGION table for the NEM, with the separate systems beside it)
    with open(os.path.join(out, "aemo", "regions.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["REGIONID", "DESCRIPTION", "MARKET", "TRANSMISSION_OPERATOR", "LABEL_LAT", "LABEL_LON", "LASTCHANGED"])
        for rid, (name, market, op, (la, lo)) in G.REGIONS.items():
            w.writerow([rid, name, market, op, la, lo, f"{revised} 00:00:00"])
    # ---- the distributor's connection points
    with open(os.path.join(out, "connection_points.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["CONNECTION_POINT_ID", "BSP_ID", "TNSP", "TNSP_SUBSTATION", "VOLTAGE_KV", "CONNECTION_TYPE", "LINE_FEATUREIDS",
                    "AGREED_MAX_DEMAND_MW", "MLF_2026_27", "AGREEMENT_DATE", "NOTE"])
        for b in bsps:
            link = G.BSP_LINKS[b["bsp_id"]]
            ids = [_feature_id(x["code"]) for x in lines if x.get("ours") and x["b"] == b["bsp_id"]]
            w.writerow([link["tni"], b["bsp_id"], link["tnsp"], f"{nodes[b['bsp_id']]['name']} 330/132 kV", 330, link["mode"], ";".join(ids),
                        link["agreed_mw"], f"{link['mlf']:.4f}", link["agreement"], link["note"]])
    # ---- easement vegetation surveys, one file per transmission company
    year = int(stamp[:4])
    by_op = {}
    for x in lines:
        if x["cls"] != "Overhead" or x["current"] != "AC" or x["status"] != "operating":
            continue   # cables and HVDC links have no vegetated easement; lines not yet built have no survey
        op = G.REGIONS[nodes[x["a"]]["region"]][2] if not x.get("ours") else "Transgrid"
        r = random.Random(f"easement:{x['code']}:{year}")
        for i, (f0, f1, pts) in enumerate(_cut(x["path"], SECTION_KM)):
            length = f1 - f0
            spans = max(1, round(length / SPAN_KM[x["kv"]]))   # a double-circuit line carries both circuits on the same towers
            p = min(0.5, _pressure(pts) * r.uniform(0.7, 1.3))
            need = sum(1 for _ in range(spans) if r.random() < p)
            req = REQUIRED_M[x["kv"]]
            worst = round(req * (r.uniform(0.35, 0.95) if need else r.uniform(1.05, 1.9)), 2)
            surveyed = dt.date(year, 1, 1) + dt.timedelta(days=int(r.uniform(20, 280)))
            by_op.setdefault(op, []).append([f"{x['code']}-S{i + 1:02d}", _feature_id(x["code"]), _line_name(x, nodes), x["kv"], i + 1,
                                             round(f0, 2), round(f1, 2), round(length, 2), spans, need, worst, req, surveyed.isoformat(),
                                             "Aerial LiDAR, helicopter", "LINESTRING (" + ", ".join(f"{p[1]} {p[0]}" for p in pts) + ")"])
    os.makedirs(os.path.join(out, "easement"), exist_ok=True)
    files = []
    for op, rows in sorted(by_op.items()):
        fn = os.path.join(out, "easement", f"{op.lower().replace(' ', '_')}_easement_vegetation_{year}.csv")
        with open(fn, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["SECTION_ID", "LINE_FEATUREID", "LINE_NAME", "VOLTAGE_KV", "SECTION_NO", "FROM_KM", "TO_KM", "LENGTH_KM", "SPANS",
                        "SPANS_NEEDING_WORK", "WORST_CLEARANCE_M", "REQUIRED_CLEARANCE_M", "SURVEY_DATE", "METHOD", "GEOMETRY_WKT"])
            w.writerows(rows)
        files.append(os.path.basename(fn))
    return dict(substations=len(subs), power_stations=len(stations), lines=len(feats), interconnectors=len(G.INTERCONNECTORS),
                connection_points=len(bsps), easement_sections=sum(len(v) for v in by_op.values()), easement_files=files)

"""The zoom out: from any asset or site, up through the network that supplies it, to the national grid.

Every asset sits on a supply path: a premises on its distribution substation, on its feeder; the feeder on its zone substation; the zone
substation on its sub-transmission circuits from a transmission substation; that on its 132 kV circuits from a bulk supply point, where
the distributor's network meets the transmission company's 330 kV network; and that network, through the interconnectors, joins the
regions of the National Electricity Market. context() resolves an asset to that path and to the zoom levels it passes through (each
with the extent to frame and a caption saying how the asset connects at that level), for the network and for vegetation (the share of
spans needing cutting, rolled up as the view widens). backbone(), network() and vegetation() are the map layers, read once and cached.

The national grid is the gold grid marts (pipelines/grid.py): modelled from public knowledge of the networks, locations approximate.
"""
import json
import math
import threading
import time

from core import pq

AUSTRALIA = [[-43.8, 112.8], [-10.4, 153.8]]
LEVELS = ["site", "feeder", "zone", "subtransmission", "transmission", "state", "national"]
LABEL = {"network": {"site": "Site", "feeder": "Feeder", "zone": "Zone area", "subtransmission": "Sub-transmission",
                     "transmission": "Transmission", "state": "State grid", "national": "National grid"},
         "vegetation": {"site": "Span", "feeder": "Feeder", "zone": "Zone area", "subtransmission": "District",
                        "transmission": "Our network", "state": "State easements", "national": "National easements"}}
# the vegetation scale: share of spans needing cutting now (high risk or cut required), shared by every level of the zoom out
NEED_SCALE = [0.10, 0.20, 0.30, 0.40]
TTL = 600


class NotFound(Exception):
    pass


_memo, _memo_lock = {}, threading.Lock()


_building = {}   # key -> threading.Event, set when the build under way finishes


def _cached(key, fn, ttl=TTL):
    """The processed layers, kept for ttl seconds (the synced marts change only when the sync runs). One build at a time for a key:
    requests that arrive while it builds wait for that build rather than starting their own (a cold app's first page asks for the backbone,
    the network and a context at once, and the context needs both). Once built, an expired copy is served while a fresh one builds in the
    background, so no request waits on a rebuild; the layers are built when the app starts (warm())."""
    while True:
        with _memo_lock:
            hit = _memo.get(key)
            if hit and time.time() - hit[0] < ttl:
                return hit[1]
            ev = _building.get(key)
            mine = ev is None
            if mine:
                ev = _building[key] = threading.Event()
        if not mine:
            if hit:
                return hit[1]   # a fresh copy is on its way: the one we have will do meanwhile
            ev.wait(180)
            continue            # built (or it failed, and this request builds it itself)
        if hit:
            threading.Thread(target=_build, args=(key, fn, ev), daemon=True).start()
            return hit[1]
        return _build(key, fn, ev, raise_errors=True)


def _build(key, fn, ev, raise_errors=False):
    try:
        out = fn()
        with _memo_lock:
            _memo[key] = (time.time(), out)
        return out
    except Exception as e:  # noqa: BLE001 - a background rebuild keeps the copy it had; a first build reports the failure
        print(f"grid layer {key} build failed: {e}", flush=True)
        if raise_errors:
            raise
    finally:
        with _memo_lock:
            _building.pop(key, None)
        ev.set()


def warm():
    """Build the zoom out's layers in the background as the app starts, so the first zoom out after a deploy does not wait for them."""
    def go():
        for f in (backbone, network, vegetation):
            try:
                f()
            except Exception as e:  # noqa: BLE001 - the zoom out builds it on demand instead
                print(f"grid warm-up: {f.__name__} failed: {e}", flush=True)
    threading.Thread(target=go, daemon=True).start()


def _r(v, n=5):
    return None if v is None else round(float(v), n)


def _geo(v):
    return json.loads(v) if isinstance(v, str) else v


def _coords(g):
    """Every [lon, lat] in a GeoJSON geometry."""
    if not g:
        return []
    c = g.get("coordinates") if isinstance(g, dict) else g
    if c and isinstance(c[0], (int, float)):
        return [c]
    out = []
    for x in c or []:
        out += _coords(x)
    return out


def _path(g):
    """A GeoJSON LineString as [[lat, lon], ...], five decimals (a metre)."""
    return [[_r(y), _r(x)] for x, y in _coords(_geo(g))]


def _bounds(points, pad=0.12, min_deg=0.004):
    """[[south, west], [north, east]] round the points ([lat, lon]), padded by a share of the extent (at least min_deg)."""
    pts = [p for p in points if p and p[0] is not None]
    if not pts:
        return None
    s, n = min(p[0] for p in pts), max(p[0] for p in pts)
    w, e = min(p[1] for p in pts), max(p[1] for p in pts)
    dy, dx = max(n - s, min_deg), max(e - w, min_deg)
    return [[_r(s - dy * pad, 4), _r(w - dx * pad, 4)], [_r(n + dy * pad, 4), _r(e + dx * pad, 4)]]


def _box(lat, lon, metres):
    dy, dx = metres / 110540, metres / (111320 * math.cos(math.radians(lat)))
    return [[_r(lat - dy, 5), _r(lon - dx, 5)], [_r(lat + dy, 5), _r(lon + dx, 5)]]


def _km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(h))


def _n(x):
    return f"{int(round(x or 0)):,}"


def _plural(n, one, many):
    return f"{_n(n)} {one if round(n or 0) == 1 else many}"


def _join(xs):
    xs = [x for x in xs if x]
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1] if xs else ""


def _hull(points):
    """Convex hull of [lat, lon] points (monotone chain), for the network's footprint at the wider levels."""
    pts = sorted(set((round(p[1], 4), round(p[0], 4)) for p in points))
    if len(pts) < 3:
        return [[y, x] for x, y in pts]
    cross = lambda o, a, b: (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lo, up = [], []
    for p in pts:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], p) <= 0:
            lo.pop()
        lo.append(p)
    for p in reversed(pts):
        while len(up) >= 2 and cross(up[-2], up[-1], p) <= 0:
            up.pop()
        up.append(p)
    return [[y, x] for x, y in lo[:-1] + up[:-1]]


# ---------------------------------------------------------------------------------------------- layers
def backbone():
    """The national grid: regions, nodes, lines (routes as [lat, lon] paths), interconnectors and the distributor's connection points."""
    return _cached("backbone", _backbone, 3600)


def _backbone():
    regions = pq("""SELECT region_id, name, market, transmission_operator, label_lat, label_lon, nodes, generation_mw, line_km, interconnectors
                    FROM gld_grid_region ORDER BY region_id""", ttl=3600)
    nodes = pq("""SELECT node_id, name, kind, class_label, operator, region_id, region_name, status, voltage_kv, max_kv, fuel, capacity_mw, note,
                         lat, lon, lines, is_ours, bsp_id, connection_point_id, mlf FROM gld_grid_node ORDER BY node_id""", ttl=3600)
    lines = pq("""SELECT line_id, name, operator, kv, circuits, current_type, class_label, status, from_node, to_node, region_from, region_to,
                         length_km, interconnector_id, into_bsp, geo FROM gld_grid_line ORDER BY line_id""", ttl=3600)
    ics = pq("""SELECT interconnector_id, name, region_from, region_to, current_type, status, nominal_from_to_mw, nominal_to_from_mw,
                       description, line_ids, route_km FROM gld_grid_interconnector ORDER BY interconnector_id""", ttl=3600)
    conns = pq("""SELECT connection_point_id, bsp_id, bsp_name, tnsp, tnsp_substation, voltage_kv, connection_type, line_ids, line_names, circuits_in,
                         agreed_max_demand_mw, mlf, agreement_date, note, capacity_mva FROM gld_grid_connection ORDER BY bsp_id""", ttl=3600)
    out_lines = [dict({k: v for k, v in l.items() if k != "geo"}, path=_path(l["geo"])) for l in lines]
    return dict(regions=[dict(r, interconnectors=_geo(r["interconnectors"]) or []) for r in regions], nodes=[dict(n) for n in nodes],
                lines=out_lines, interconnectors=[dict(i, line_ids=_geo(i["line_ids"]) or []) for i in ics],
                connections=[dict(c, line_ids=_geo(c["line_ids"]) or [], line_names=_geo(c["line_names"]) or []) for c in conns],
                australia=AUSTRALIA)


def network():
    """The distributor's network for the zoom out: feeders, zone substations, sub-transmission, transmission substations, 132 kV circuits,
    bulk supply points, the normally open points between feeders, and the footprint of each area."""
    return _cached("network", _network)


def _network():
    feeders = pq("""SELECT f.feeder_id, f.feeder_name, f.zs_id, f.area, f.area_label, f.status, f.customers, f.dist_substations, g.geo
                    FROM gld_feeder_state f JOIN gld_feeder_geo g USING (feeder_id) ORDER BY f.feeder_id""", ttl=TTL)
    zones = pq("""SELECT a.asset_id zs_id, a.name, a.lat, a.lon, s.area, s.supply_circuits, s.single_fed, s.ts_ids, s.circuit_km,
                         coalesce(t.status, 'green') status, coalesce(c.customers, 0) customers, coalesce(c.feeders, 0) feeders
                  FROM gld_asset a JOIN gld_zone_supply s ON s.zs_id = a.asset_id
                  LEFT JOIN (SELECT zs_id, CASE WHEN bool_or(status = 'red') THEN 'red' WHEN bool_or(status = 'amber') THEN 'amber' ELSE 'green' END status
                             FROM gld_zone_transformer_state GROUP BY zs_id) t ON t.zs_id = a.asset_id
                  LEFT JOIN (SELECT zs_id, sum(customers) customers, count(*) feeders FROM gld_feeder_state GROUP BY zs_id) c ON c.zs_id = a.asset_id
                  WHERE a.asset_class = 'zone_substation' ORDER BY a.asset_id""", ttl=TTL)
    stx = pq("SELECT line_id, ts_id, bsp_id, zs_id, circuit, kv, route_km, rating_mva, geo FROM gld_subtransmission ORDER BY line_id", ttl=TTL)
    ts = pq("""SELECT ts_id, name, area, kv, secondary_kv, transformers, transformer_mva, firm_mva, bsp_id, lat, lon, zone_count, customers, status
               FROM gld_transmission_substation ORDER BY ts_id""", ttl=TTL)
    tl = pq("SELECT line_id, bsp_id, ts_id, circuit, kv, route_km, geo FROM gld_transmission_line ORDER BY line_id", ttl=TTL)
    bsps = pq("SELECT bsp_id, name, area, kv, capacity_mva, transformers, firm_mva, lat, lon, transmission_substations FROM gld_bulk_supply ORDER BY bsp_id", ttl=TTL)
    ties = pq("""SELECT t.nop, t.feeder_id, t.tie_feeder, t.tie_zs_id, t.other_zone, t.transfer_amps, a.lat, a.lon
                 FROM gld_feeder_tie t JOIN gld_asset a ON a.asset_id = t.nop WHERE a.lat IS NOT NULL""", ttl=TTL)
    areas = {}
    for f in feeders:
        areas.setdefault((f["area"], f["area_label"]), []).extend([[y, x] for x, y in _coords(_geo(f["geo"]))[::6]])
    return dict(feeders=[dict(f, geo=_geo(f["geo"])) for f in feeders],
                zones=[dict(z, ts_ids=_geo(z["ts_ids"]) or []) for z in zones],
                subtransmission=[dict(l, geo=_geo(l["geo"])) for l in stx], transmission=[dict(t) for t in ts],
                lines_132=[dict(l, geo=_geo(l["geo"])) for l in tl], bsps=[dict(b) for b in bsps], ties=[dict(t) for t in ties],
                areas=[dict(area=a, label=lbl, hull=_hull(p)) for (a, lbl), p in sorted(areas.items())])


def vegetation():
    """Vegetation needed at every scale: the H3 cells (four resolutions), each feeder's share, and the transmission easements by section."""
    return _cached("vegetation", _vegetation)


def _vegetation():
    hexes = pq("""SELECT res, h3, bays, high_risk, cut_required, planned, need_share, high_risk_share, bushfire_bays, hazard_trees,
                         customers_at_intrusion, lat, lon, geo FROM gld_veg_hex ORDER BY res, h3""", ttl=TTL)
    feeders = pq("""SELECT feeder_id, zs_id, bays, high_risk, cut_required, planned, bushfire_bays, hazard_trees, customers_at_intrusion,
                           round(((high_risk + cut_required)::numeric / nullif(bays, 0)), 4)::float need_share
                    FROM gld_veg_feeder ORDER BY feeder_id""", ttl=TTL)
    ease = pq("""SELECT section_id, line_id, line_name, operator, kv, region_id, section_no, length_km, spans, spans_needing_work, need_share,
                        worst_clearance_m, required_clearance_m, survey_date, geo FROM gld_grid_easement_veg ORDER BY section_id""", ttl=TTL)
    cells = {}
    for x in hexes:
        ring = [[_r(y, 5), _r(lo, 5)] for lo, y in _coords(_geo(x["geo"]))]
        cells.setdefault(str(x["res"]), []).append(dict({k: v for k, v in x.items() if k not in ("geo", "res")}, ring=ring))
    return dict(scale=NEED_SCALE, hexes=cells, feeders=[dict(f) for f in feeders],
                easements=[dict({k: v for k, v in e.items() if k != "geo"}, path=_path(e["geo"]),
                                survey_date=str(e["survey_date"]) if e["survey_date"] else None) for e in ease])


# ---------------------------------------------------------------------------------------------- one asset's way up to the grid
def _veg_of(feeders):
    rows = [f for f in vegetation()["feeders"] if f["feeder_id"] in set(feeders)]
    bays = sum(f["bays"] or 0 for f in rows)
    need = sum((f["high_risk"] or 0) + (f["cut_required"] or 0) for f in rows)
    return dict(bays=bays, need=need, high_risk=sum(f["high_risk"] or 0 for f in rows), planned=sum(f["planned"] or 0 for f in rows),
                need_share=round(need / bays, 4) if bays else None, bushfire_bays=sum(f["bushfire_bays"] or 0 for f in rows),
                hazard_trees=sum(f["hazard_trees"] or 0 for f in rows), customers_at_intrusion=sum(f["customers_at_intrusion"] or 0 for f in rows))


def _ease_of(regions=None):
    rows = [e for e in vegetation()["easements"] if regions is None or e["region_id"] in regions]
    spans = sum(e["spans"] or 0 for e in rows)
    need = sum(e["spans_needing_work"] or 0 for e in rows)
    worst = sorted(rows, key=lambda e: -(e["need_share"] or 0))[:3]
    return dict(sections=len(rows), spans=spans, need=need, need_share=round(need / spans, 4) if spans else None,
                km=round(sum(e["length_km"] or 0 for e in rows)), worst=[dict(line=e["line_name"], operator=e["operator"], need_share=e["need_share"]) for e in worst])


def _veg_text(v, what):
    if not v or not v.get("bays"):
        return f"{what}: no surveyed spans."
    hr = f", {_plural(v['high_risk'], 'at high risk', 'at high risk')}" if v.get("high_risk") else ""
    return (f"{what}: {_plural(v['bays'], 'surveyed span', 'surveyed spans')}, {round(100 * (v['need_share'] or 0))}% needing cutting now "
            f"({_n(v['need'])}{hr}); {_n(v['planned'])} more will grow in within 12 months.")


def _pct(x):
    return f"{round(100 * (x or 0))}%"


def _lc(t):
    """A label inside a sentence: its first letter lower case, an acronym in it kept (Pole-mounted SWER: pole-mounted SWER)."""
    return t[:1].lower() + t[1:] if t else t


def context(kind, eid):
    """The supply path of one asset (premises, span or pole, distribution substation, feeder, zone substation, transmission substation,
    bulk supply point, or the whole network) and the zoom levels from it to the national grid, each with its extent and captions."""
    net, grid = network(), backbone()
    F = {f["feeder_id"]: f for f in net["feeders"]}
    Z = {z["zs_id"]: z for z in net["zones"]}
    T = {t["ts_id"]: t for t in net["transmission"]}
    B = {b["bsp_id"]: b for b in net["bsps"]}
    N = {n["node_id"]: n for n in grid["nodes"]}
    origin, feeder_ids, zone_ids, ds = None, [], [], []
    kind = (kind or "").lower()
    if kind == "any":   # whatever the id is: a bulk supply point, a site, a feeder (or its breaker), a premises, or any asset
        kind = ("bsp" if eid in B else "ts" if eid in T else "zone" if eid in Z else "feeder" if (eid in F or eid.endswith("-CB01") and eid[:-5] in F)
                else "nmi" if eid.isdigit() and len(eid) == 10 else "asset")
    if kind == "nmi":
        r = pq("SELECT nmi, address, ds_id, feeder_id, zs_id, lat, lon FROM gld_nmi WHERE nmi = %(i)s", {"i": eid}, ttl=TTL)
        if not r:
            raise NotFound(eid)
        r = r[0]
        origin = dict(kind="nmi", id=eid, name=r["address"] or f"NMI {eid}", lat=r["lat"], lon=r["lon"], ds_id=r["ds_id"])
        feeder_ids, zone_ids = [r["feeder_id"]], [r["zs_id"]]
    elif kind in ("span", "pole", "asset"):
        r = pq("SELECT asset_id, asset_class, asset_class_label, name, feeder_id, zs_id, lat, lon FROM gld_asset WHERE asset_id = %(i)s", {"i": eid}, ttl=TTL)
        if not r:   # not in the network register: a site's transformer, or plant only the engineering register holds (its site or feeder)
            tx = pq("SELECT zs_id FROM gld_zone_transformer_state WHERE transformer_id = %(i)s", {"i": eid}, ttl=TTL)
            if tx:
                return context("zone", tx[0]["zs_id"])
            tt = pq("SELECT ts_id FROM gld_transmission_transformer_state WHERE transformer_id = %(i)s", {"i": eid}, ttl=TTL)
            if tt:
                return context("ts", tt[0]["ts_id"])
            try:
                e = pq("SELECT feeder_id, site_id FROM gld_eng_equipment WHERE equipment_id = %(i)s", {"i": eid}, ttl=TTL)
            except Exception:  # noqa: BLE001 - a deployment without the engineering marts
                e = []
            if e and (e[0]["feeder_id"] in F or e[0]["site_id"] in Z or e[0]["site_id"] in T):
                f, site = e[0]["feeder_id"], e[0]["site_id"]
                return context("feeder", f) if f in F else context("zone" if site in Z else "ts", site)
            raise NotFound(eid)
        r = r[0]
        if r["asset_class"] == "zone_substation":
            return context("zone", eid)
        if r["asset_class"] == "transmission_substation":
            return context("ts", eid)
        if r["asset_class"] in ("zone_transformer", "transmission_transformer"):   # a site's transformer: the zoom out starts at its site
            site = (r["zs_id"] if r["asset_class"] == "zone_transformer" else None) or next((t for t in T if eid.startswith(t)), None)
            if site:
                return context("zone" if site in Z else "ts", site)
        if r["asset_class"] == "distribution_substation" or pq("SELECT 1 FROM gld_ds_state WHERE ds_id = %(i)s", {"i": eid}, ttl=TTL):
            return context("ds", eid)
        sp = r["asset_class"] == "overhead_span"
        nm = (f"Span {eid}" if sp else f"{r['asset_class_label']} {r['name'] or eid}" if r["asset_class_label"] and (r["name"] or eid) != r["asset_class_label"] else r["name"] or eid)
        origin = dict(kind="span" if sp else "asset", id=eid, name=nm + (f" on {r['feeder_id']}" if r["feeder_id"] and not nm.endswith(r["feeder_id"]) else ""),
                      label=r["asset_class_label"], lat=r["lat"], lon=r["lon"])
        feeder_ids, zone_ids = [r["feeder_id"]] if r["feeder_id"] else [], [r["zs_id"]] if r["zs_id"] else []
    elif kind == "ds":
        r = pq("""SELECT d.ds_id, d.feeder_id, d.zs_id, d.lat, d.lon, d.ds_type, l.label AS ds_type_label, d.kva, d.customers FROM gld_ds_state d
                  LEFT JOIN ref_label l ON l.domain = 'ds_type' AND l.code = d.ds_type WHERE d.ds_id = %(i)s""", {"i": eid}, ttl=TTL)
        if not r:
            raise NotFound(eid)
        r = r[0]
        origin = dict(kind="ds", id=eid, name=f"Distribution substation {eid}", lat=r["lat"], lon=r["lon"], kva=r["kva"], customers=r["customers"], ds_type=r["ds_type"],
                      ds_type_label=r["ds_type_label"])
        feeder_ids, zone_ids = [r["feeder_id"]], [r["zs_id"]]
    elif kind == "feeder":
        fid = eid[:-5] if eid.endswith("-CB01") else eid
        if fid not in F:
            raise NotFound(eid)
        f = F[fid]
        pts = [[y, x] for x, y in _coords(f["geo"])]
        origin = dict(kind="feeder", id=fid, name=f"Feeder {fid}", lat=Z[f["zs_id"]]["lat"], lon=Z[f["zs_id"]]["lon"], bounds=_bounds(pts, 0.08))
        feeder_ids, zone_ids = [fid], [f["zs_id"]]
    elif kind == "zone":
        if eid not in Z:
            raise NotFound(eid)
        z = Z[eid]
        origin = dict(kind="zone", id=eid, name=z["name"], lat=z["lat"], lon=z["lon"])
        zone_ids = [eid]
    elif kind == "ts":
        if eid not in T:
            raise NotFound(eid)
        t = T[eid]
        origin = dict(kind="ts", id=eid, name=t["name"], lat=t["lat"], lon=t["lon"])
    elif kind == "bsp":
        if eid not in B:
            raise NotFound(eid)
        b = B[eid]
        origin = dict(kind="bsp", id=eid, name=b["name"], lat=b["lat"], lon=b["lon"])
    elif kind == "node":   # a node of the national grid that is not ours: a power station, another company's substation, a converter station
        n = N.get(eid)
        if not n or n.get("is_ours"):
            raise NotFound(eid)
        origin = dict(kind="node", id=eid, name=n["name"], lat=n["lat"], lon=n["lon"], node_kind=n["kind"], fuel=n.get("fuel"))
    elif kind == "network":
        allp = [[z["lat"], z["lon"]] for z in net["zones"]] + [[b["lat"], b["lon"]] for b in net["bsps"]]
        origin = dict(kind="network", id="all", name="Our network", lat=sum(p[0] for p in allp) / len(allp), lon=sum(p[1] for p in allp) / len(allp))
    else:
        raise NotFound(f"{kind}/{eid}")

    # ---- up the supply path
    stx = [l for l in net["subtransmission"] if l["zs_id"] in zone_ids]
    ts_ids = sorted({l["ts_id"] for l in stx}) if zone_ids else ([eid] if kind == "ts" else [])
    tl = [l for l in net["lines_132"] if l["ts_id"] in ts_ids] if ts_ids else [l for l in net["lines_132"] if kind == "bsp" and l["bsp_id"] == eid]
    bsp_ids = sorted({l["bsp_id"] for l in tl}) if tl else ([eid] if kind == "bsp" else sorted(B) if kind == "network" else [])
    if kind == "bsp":
        ts_ids = sorted({l["ts_id"] for l in tl})
    if kind == "network":
        ts_ids, tl = sorted(T), net["lines_132"]
    conns = [c for c in grid["connections"] if c["bsp_id"] in bsp_ids]
    gl_in = [l for l in grid["lines"] if l["into_bsp"] in bsp_ids]
    nbr = sorted({l["from_node"] for l in gl_in} | {l["to_node"] for l in gl_in})
    nbr = [n for n in nbr if n and not (N.get(n) or {}).get("is_ours")]
    # the zones each level reaches (for the vegetation figures): the transmission substations' zones, the bulk supply points' zones
    ts_zones = sorted({l["zs_id"] for l in net["subtransmission"] if l["ts_id"] in ts_ids})
    bsp_zones = sorted({z["zs_id"] for z in net["zones"] if set(z["ts_ids"]) & {t for t in T if T[t]["bsp_id"] in bsp_ids}})
    feeders_of = lambda zs: [f for f in F if F[f]["zs_id"] in zs]

    # ---- the levels, from the asset up
    pts = lambda geos: [[y, x] for g in geos for x, y in _coords(g)]
    levels = []

    region = "NSW1"   # the market region the view is about (ours; a grid node's own when the zoom starts from one)

    def add(key, bounds, caption, veg=None, veg_caption=None):
        if bounds:
            veg_label = LABEL["vegetation"][key]
            if key == "site" and not (o["kind"] == "span" or o.get("asset_class") == "overhead_span"):
                veg_label = "Site"   # the first level is a span only when the zoom starts from a span
            label = LABEL["network"][key]
            if key == "transmission" and o["kind"] == "node":   # a grid node's own lines, not our network
                label = veg_label = "Connections"
            levels.append(dict(key=key, label=label, veg_label=veg_label, bounds=bounds, caption=caption,
                               veg=veg, veg_caption=veg_caption))

    o = origin
    if o["kind"] in ("nmi", "span", "asset", "ds"):
        f = F.get(feeder_ids[0]) if feeder_ids else None
        what = {"nmi": "This premises", "span": f"Span {eid}", "asset": f"{o.get('label') or 'This asset'} {eid}",
                "ds": f"{eid}, a {_n(o.get('kva'))} kVA {_lc(o.get('ds_type_label') or 'distribution')} substation"}[o["kind"]]
        if o["kind"] == "nmi" and o.get("ds_id"):
            what += f" takes supply from distribution substation {o['ds_id']}"
        cap = f"{what} on feeder {feeder_ids[0]}" + (f" ({f['feeder_name']})" if f and f.get("feeder_name") else "") + "." if feeder_ids else f"{what}."
        site_veg = None
        if o["kind"] == "span":
            b = pq("""SELECT risk_tier, risk_tier_label, clearance_m, clearance_12m_m, required_clearance_m, bushfire_prone, dominant_species
                      FROM gld_veg_bay WHERE bay_id = %(i)s""", {"i": eid}, ttl=TTL)
            if b:
                b = b[0]
                site_veg = dict(tier=b["risk_tier"], label=b["risk_tier_label"], clearance_m=b["clearance_m"], required_m=b["required_clearance_m"])
                vcap = (f"Span {eid}: {b['risk_tier_label'].lower()}, {b['clearance_m']:.2f} m from vegetation against {b['required_clearance_m']:.1f} m "
                        f"required{' on bushfire-prone land' if b['bushfire_prone'] else ''}" + (f" ({b['dominant_species']})" if b["dominant_species"] else "") + ".")
            else:
                vcap = f"Span {eid} has no LiDAR result."
        else:
            vcap = cap
        add("site", _box(o["lat"], o["lon"], 140), cap, site_veg, vcap)
    elif o["kind"] == "zone":
        z = Z[eid]
        tx = pq("SELECT count(*) n, sum(rating_mva) mva FROM gld_zone_transformer_state WHERE zs_id = %(z)s", {"z": eid}, ttl=TTL)
        tx = tx[0] if tx else {}
        cap = (f"{z['name']}: {_plural(tx.get('n'), 'transformer', 'transformers')} ({_n(tx.get('mva'))} MVA), {_plural(z['feeders'], 'feeder', 'feeders')} "
               f"and {_plural(z['customers'], 'customer', 'customers')}.")
        add("site", _box(o["lat"], o["lon"], 160), cap, None, cap)
    elif o["kind"] == "ts":
        t = T[eid]
        cap = (f"{t['name']}: {t['transformers']} × {t['transformer_mva']} MVA transformers stepping {t['kv']} kV down to {t['secondary_kv']} kV for "
               f"{_plural(t['zone_count'], 'zone substation', 'zone substations')} and {_plural(t['customers'], 'customer', 'customers')}.")
        add("site", _box(o["lat"], o["lon"], 200), cap, None, cap)
    elif o["kind"] == "bsp":
        b = B[eid]
        c = next((c for c in grid["connections"] if c["bsp_id"] == eid), None)
        cap = (f"The {b['name']}: {c['tnsp'] if c else 'the transmission company'}'s 330/132 kV substation where our network takes supply "
               f"({b['transformers']} transformers, {_n(b['capacity_mva'])} MVA), supplying {_plural(b['transmission_substations'], 'transmission substation', 'transmission substations')}.")
        add("site", _box(o["lat"], o["lon"], 260), cap, None, cap)
    elif o["kind"] == "node":
        n = N[eid]
        region = n["region_id"]
        rg = next((r for r in grid["regions"] if r["region_id"] == region), {}) or {}
        mine = [l for l in grid["lines"] if eid in (l["from_node"], l["to_node"])]
        ends = [N[x] for x in sorted({l["from_node"] for l in mine} | {l["to_node"] for l in mine}) if x in N and x != eid]
        plant = n["kind"] == "power_station"
        op = n.get("operator") or ""
        owner = f"{op}{chr(39) if op.endswith('s') else chr(39) + 's'} " if op else ""   # Snowy Hydro's, Energy Infrastructure Investments'
        later = "" if n["status"] == "Operational" else f" It is {n['status'].lower()}, not yet running."
        if plant:
            fuel = (n["fuel"] or "").lower()
            what = {"wind": "wind farm", "solar": "solar farm", "battery": "battery", "pumped hydro": "pumped hydro scheme"}.get(fuel, f"{fuel} power station")
            cap = f"{n['name']}: {owner}{_n(n['capacity_mw'])} MW {what}, connected to the grid at {n['max_kv']} kV.{later}"
        else:
            v = str(n["voltage_kv"] or "")
            volts = v.replace(" DC", "").strip() + " kV"   # (an HVDC converter station says DC itself)
            cap = (f"{n['name']}: {owner}{volts} {'HVDC converter station' if n['kind'] == 'converter' else 'substation'}, "
                   f"with {_plural(len(mine), 'line', 'lines')}.{later}")
        add("site", _box(o["lat"], o["lon"], 600 if plant else 250), cap, None, cap)
        geo = [p for l in mine for p in (l.get("path") or [])] + [[x["lat"], x["lon"]] for x in ends] + [[o["lat"], o["lon"]]]
        names = _join([l["name"] for l in mine[:4]]) + (f" and {len(mine) - 4} more" if len(mine) > 4 else "")
        e = _ease_of({region})
        add("transmission", _bounds(geo, 0.12), f"{n['name']} connects into the grid over {_plural(len(mine), 'line', 'lines')}: {names}.",
            None, f"The easements of {rg.get('transmission_operator') or 'the transmission company'}: {_plural(e['sections'], 'surveyed section', 'surveyed sections')}, "
                  f"{_pct(e['need_share'])} of spans needing vegetation work.")
        state_nodes = [[x["lat"], x["lon"]] for x in grid["nodes"] if x["region_id"] == region]
        add("state", _bounds(state_nodes, 0.05),
            f"{rg.get('name') or n['region_name']}: {rg.get('transmission_operator') or 'the transmission company'}'s network, {_n(rg.get('line_km'))} km of "
            f"line and {_n(rg.get('generation_mw'))} MW of generation in the model.", e,
            f"{rg.get('transmission_operator') or 'The transmission company'}'s easements: {_plural(e['sections'], 'surveyed section', 'surveyed sections')} over "
            f"{_n(e['km'])} km, {_pct(e['need_share'])} of spans needing vegetation work.")
        ics = [i for i in grid["interconnectors"] if i["status"] == "Operational" and region in (i["region_from"], i["region_to"])]
        e2 = _ease_of(None)
        add("national", AUSTRALIA,
            (f"{rg.get('name') or n['region_name']} is joined to the rest of the National Electricity Market by "
             + _join([f"{i['name']} ({i['current_type']}, about {_n(max(i['nominal_from_to_mw'], i['nominal_to_from_mw']))} MW)" for i in ics]) + "."
             if ics else f"{rg.get('name') or n['region_name']} runs its own system, outside the National Electricity Market."),
            e2, f"Every transmission company's easements: {_n(e2['km'])} km surveyed, {_pct(e2['need_share'])} of spans needing vegetation work.")
        gl_in = [l for l in mine if l.get("path")]   # its lines glow on the map, as a site's supply path does
        nbr = [eid] + [x["node_id"] for x in ends]
    if feeder_ids:
        f = F[feeder_ids[0]]
        ties = [t for t in net["ties"] if t["feeder_id"] == f["feeder_id"]]
        tie_txt = (f" Normally open points can transfer it to {_join(sorted({t['tie_feeder'] for t in ties}))}." if ties else "")
        add("feeder", _bounds(pts([f["geo"]]), 0.08),
            f"Feeder {f['feeder_id']} ({f['feeder_name']}) leaves {Z[f['zs_id']]['name']} and supplies {_plural(f['customers'], 'customer', 'customers')} "
            f"through {_plural(f['dist_substations'], 'distribution substation', 'distribution substations')}.{tie_txt}",
            _veg_of(feeder_ids), _veg_text(_veg_of(feeder_ids), f"Feeder {f['feeder_id']}"))
    if zone_ids:
        z = Z[zone_ids[0]]
        zf = feeders_of(zone_ids)
        circ = [l for l in stx if l["zs_id"] == z["zs_id"]]
        tsn = _join(sorted({T[l["ts_id"]]["name"] for l in circ}))
        kv = circ[0]["kv"] if circ else None
        km = sum(l["route_km"] or 0 for l in circ)
        single = " It has a single supply circuit: losing it takes the zone off supply until the feeders are transferred." if len(circ) == 1 else ""
        add("zone", _bounds(pts([F[x]["geo"] for x in zf]) + [[z["lat"], z["lon"]]], 0.06),
            f"{z['name']} supplies {_plural(len(zf), 'feeder', 'feeders')} and {_plural(z['customers'], 'customer', 'customers')}. "
            f"It takes supply at {kv} kV over {_plural(len(circ), 'circuit', 'circuits')} from {tsn} ({km:.1f} km of route).{single}",
            _veg_of(zf), _veg_text(_veg_of(zf), z["name"]))
    if ts_ids and kind not in ("network", "bsp"):
        tss = [T[t] for t in ts_ids]
        lines = [l for l in net["subtransmission"] if l["ts_id"] in ts_ids]
        geo_pts = pts([l["geo"] for l in lines]) + [[t["lat"], t["lon"]] for t in tss] + [[Z[z]["lat"], Z[z]["lon"]] for z in ts_zones]
        parts = []
        for t in tss:
            zs = sorted({Z[l["zs_id"]]["name"] for l in lines if l["ts_id"] == t["ts_id"]})
            parts.append(f"{t['name']} ({t['transformers']} × {t['transformer_mva']} MVA) steps {t['kv']} kV down to {t['secondary_kv']} kV for {_join(zs)}")
        add("subtransmission", _bounds(geo_pts, 0.1), ". ".join(parts) + ".", _veg_of(feeders_of(ts_zones)),
            _veg_text(_veg_of(feeders_of(ts_zones)), "The zones on " + _join([t["name"] for t in tss])))
    if bsp_ids:
        bs = [B[b] for b in bsp_ids]
        geo_pts = (pts([l["geo"] for l in tl]) + [[B[b]["lat"], B[b]["lon"]] for b in bsp_ids] + [[T[t]["lat"], T[t]["lon"]] for t in ts_ids]
                   + [[N[n]["lat"], N[n]["lon"]] for n in nbr if n in N])
        if kind == "network":
            geo_pts += [[z["lat"], z["lon"]] for z in net["zones"]]
        parts = []
        for t in ([T[x] for x in ts_ids] if kind not in ("network", "bsp") else []):
            mine = [l for l in tl if l["ts_id"] == t["ts_id"]]
            parts.append(f"{t['name']} takes supply at 132 kV over {_plural(len(mine), 'circuit', 'circuits')} "
                         f"({min(l['route_km'] for l in mine):.1f} km) from the {B[mine[0]['bsp_id']]['name']}" if mine else "")
        for c in conns:
            parts.append(f"The {c['bsp_name']} is {c['tnsp']}'s {c['tnsp_substation']} substation: connection point {c['connection_point_id']}, "
                         f"marginal loss factor {c['mlf']:.4f}, agreed maximum demand {_n(c['agreed_max_demand_mw'])} MW")
        cap = ". ".join(p for p in parts if p) + "."
        if kind == "network":
            cap = (f"Our network takes supply from the transmission network at {_plural(len(bsp_ids), 'bulk supply point', 'bulk supply points')} and "
                   f"steps it down through {_plural(len(ts_ids), 'transmission substation', 'transmission substations')} to "
                   f"{_plural(len(net['zones']), 'zone substation', 'zone substations')} and {_plural(len(net['feeders']), 'feeder', 'feeders')}.")
        v = _veg_of(feeders_of(bsp_zones if kind != "network" else list(Z)))
        add("transmission", _bounds(geo_pts, 0.12), cap, v, _veg_text(v, "Our network under " + _join([b["name"] for b in bs]) if kind != "network" else "Our network"))
        # the state: how the bulk supply point is connected, and the large power stations nearest it
        here = [sum(b["lat"] for b in bs) / len(bs), sum(b["lon"] for b in bs) / len(bs)]
        gens = sorted([n for n in grid["nodes"] if n["kind"] == "power_station" and n["region_id"] == "NSW1" and (n["capacity_mw"] or 0) >= 700
                       and n["status"] == "Operational"], key=lambda n: _km(here, [n["lat"], n["lon"]]))[:3]
        gtxt = _join([f"{g['name']} ({_n(g['capacity_mw'])} MW, {(g['fuel'] or '').lower()}, {round(_km(here, [g['lat'], g['lon']]))} km)" for g in gens])
        notes = " ".join(c["note"] for c in conns[:2])
        state_nodes = [[n["lat"], n["lon"]] for n in grid["nodes"] if n["region_id"] == "NSW1"]
        e = _ease_of({"NSW1"})
        add("state", _bounds(state_nodes, 0.05),
            f"{notes} Transgrid's 500 and 330 kV network carries power across New South Wales; the large power stations nearest are {gtxt}.",
            dict(e, ours=v), f"Transgrid's easements: {_plural(e['sections'], 'surveyed section', 'surveyed sections')} over {_n(e['km'])} km, "
                             f"{_pct(e['need_share'])} of spans needing vegetation work. Our network: {_pct(v.get('need_share'))} of its spans.")
        ics = [i for i in grid["interconnectors"] if i["status"] == "Operational"]
        nsw = [f"{i['name']} ({i['current_type']}, about {_n(max(i['nominal_from_to_mw'], i['nominal_to_from_mw']))} MW)" for i in ics if "NSW1" in (i["region_from"], i["region_to"])]
        other = [i["name"] for i in ics if "NSW1" not in (i["region_from"], i["region_to"])]
        e2 = _ease_of(None)
        add("national", AUSTRALIA,
            f"New South Wales (NSW1) is joined to the rest of the National Electricity Market by {_join(nsw)}. "
            f"{_join(other)} join Victoria, South Australia and Tasmania. Western Australia, the Pilbara, the Northern Territory and Mount Isa "
            "run their own systems.",
            dict(e2, ours=_veg_of(list(F))), f"Every transmission company's easements: {_n(e2['km'])} km surveyed, {_pct(e2['need_share'])} of spans "
                                             f"needing vegetation work, most in the forested ranges ({_join([w['line'] for w in e2['worst'][:2]])}).")
    # ---- what the map rings and the path it draws (supply flows from the grid towards the asset)
    path = ([dict(level="transmission", kind="grid", id=l["line_id"], name=l["name"], kv=l["kv"], path=l["path"]) for l in gl_in]
            + [dict(level="transmission", kind="132", id=l["line_id"], name=f"132 kV circuit {l['circuit']} to {T[l['ts_id']]['name']}", kv=132,
                    path=[[y, x] for x, y in _coords(l["geo"])]) for l in tl]
            + [dict(level="subtransmission", kind="stx", id=l["line_id"], name=f"{l['kv']} kV circuit {l['circuit']} to {Z[l['zs_id']]['name']}", kv=l["kv"],
                    path=[[y, x] for x, y in _coords(l["geo"])]) for l in stx])
    if feeder_ids:   # the origin's feeder's distribution substations, for the feeder and site levels
        ds = pq("""SELECT d.ds_id, d.feeder_id, d.lat, d.lon, d.ds_type, l.label AS ds_type_label, d.kva, d.customers, d.status FROM gld_ds_state d
                   LEFT JOIN ref_label l ON l.domain = 'ds_type' AND l.code = d.ds_type WHERE d.feeder_id = ANY(%(f)s)""", {"f": feeder_ids}, ttl=TTL)
    order = {k: i for i, k in enumerate(LEVELS)}
    levels.sort(key=lambda l: order[l["key"]])
    # each level holds everything the one below it showed, so stepping up the ladder always widens the view (a rural zone's feeders can
    # spread further than the sub-transmission circuits above them)
    for lo, hi in zip(levels, levels[1:]):
        (s0, w0), (n0, e0) = lo["bounds"]
        (s1, w1), (n1, e1) = hi["bounds"]
        s1, w1, n1, e1 = min(s0, s1), min(w0, w1), max(n0, n1), max(e0, e1)
        grow = math.sqrt(3.0 * (n0 - s0) * (e0 - w0) / max(1e-12, (n1 - s1) * (e1 - w1)))   # and a clear step wider (three times the area)
        if grow > 1:
            cy, cx, hy, hx = (s1 + n1) / 2, (w1 + e1) / 2, (n1 - s1) / 2 * grow, (e1 - w1) / 2 * grow
            s1, n1, w1, e1 = cy - hy, cy + hy, cx - hx, cx + hx
        hi["bounds"] = [[_r(s1, 4), _r(w1, 4)], [_r(n1, 4), _r(e1, 4)]]
    return dict(origin=origin, levels=levels, path=path, need_scale=NEED_SCALE,
                highlight=dict(feeders=feeder_ids, zones=zone_ids, ts=ts_ids, bsps=bsp_ids, grid_nodes=nbr, grid_lines=[l["line_id"] for l in gl_in],
                               connections=[c["connection_point_id"] for c in conns], region=region),
                ds=[dict(d) for d in ds])

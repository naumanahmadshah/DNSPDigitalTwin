"""Substation plant and equipment hierarchy: what is inside each zone and transmission substation, and what each item is made of.

The network model (network.py) stops at the transformers and the feeder circuit breakers. A distributor's records go further:
- Switchyard plant per site: incoming line isolators and circuit breakers, transformer HV and LV circuit breakers, busbars, the bus
  section breaker, a capacitor bank at some sites, and the station services (station transformer, DC system, fire protection, oil
  separator).
- Components of the main plant: a power transformer's bushings, tap changer, radiators, fans, conservator, Buchholz relay, pressure
  relief device, temperature and level indicators, breather, gas monitor and protection relay; a circuit breaker's mechanism, relay
  and current transformers; a recloser's controller, battery, current transformers and surge arresters; a gas switch's actuator.
- Operating designations, the switching numbers printed on drawings and used in switching (unique only within a site, as in the
  field: CB-212 exists at every 22 kV site), and legacy tags, the numbering used before the 2015 renumbering.

Written in the native shapes of the systems that hold them:
- sap/EQUI/EQUI_<stamp>_000002.csv  the new equipment (switchyard plant and components), same layout as the first change file
- sap/EQUZ/EQUZ_<stamp>_000001.csv  equipment installation: superior equipment (HEQUI), functional location (TPLNR), technical id
                                    (TIDNR, the legacy tag)
- sap/IFLOT/IFLOT_<stamp>_000001.csv functional locations: site, bay and feeder, with their superior location
- sap/AUSP/AUSP_<stamp>_000001.csv  classification values: serial number, model, ratings, cooling, interrupter, criticality
- adms/designations/designations_<stamp>.csv  the ADMS switching designations, for most (not all) switching devices
- property/site_register_<stamp>.csv  the property register: each site's street address, title (lot and plan), area and zoning
Stdlib only. Every draw is seeded per entity, so a rebuild is identical.
"""
import csv
import os

from network import rng_for

PLANT_EQUNR_BASE = 60000000   # SAP equipment numbers of the switchyard plant and the components: a block of their own
HV_DIGIT = {132: "1", 66: "6", 33: "3"}
LV_DIGIT = {66: "6", 33: "3", 22: "2", 11: "1"}

# equipment class -> (SAP equipment category EQART, description)
CLASS = {
    "TRANSFORMER": ("ZTX", "Power transformer"), "CIRCUIT_BREAKER": ("CBR", "Circuit breaker"), "ISOLATOR": ("DIS", "Isolator"),
    "BUSBAR": ("BUS", "Busbar"), "CAPACITOR_BANK": ("CAP", "Capacitor bank"), "STATION_TRANSFORMER": ("STX", "Station services transformer"),
    "DC_SYSTEM": ("DCS", "DC battery system"), "FIRE_SYSTEM": ("FPS", "Fire protection system"), "OIL_SEPARATOR": ("OSP", "Oil separator"),
    "RECLOSER": ("RCL", "Recloser"), "GAS_SWITCH": ("GSW", "Gas switch"), "FUSE": ("FUS", "Fuse"), "SWER_ISOLATOR": ("ISO", "SWER isolator"),
    "NOP": ("GSW", "Normally open point"),
    "BUSHING": ("BSH", "Bushings"), "TAP_CHANGER": ("OLT", "On-load tap changer"), "RADIATOR": ("RAD", "Radiator bank"), "FAN": ("FAN", "Cooling fan"),
    "CONSERVATOR": ("CON", "Conservator"), "BUCHHOLZ": ("BUC", "Buchholz relay"), "PRESSURE_RELIEF": ("PRD", "Pressure relief device"),
    "TEMP_INDICATOR": ("TIN", "Temperature indicator"), "LEVEL_INDICATOR": ("LIN", "Oil level indicator"), "BREATHER": ("BRT", "Silica gel breather"),
    "GAS_MONITOR": ("GAM", "Online dissolved gas monitor"), "PROTECTION_RELAY": ("REL", "Protection relay"), "CURRENT_TRANSFORMER": ("CTR", "Current transformers"),
    "MECHANISM": ("MEC", "Operating mechanism"), "CONTROLLER": ("CTL", "Recloser controller"), "BATTERY": ("BAT", "Control battery"),
    "SURGE_ARRESTER": ("SAR", "Surge arresters"), "ACTUATOR": ("ACT", "Motor actuator"), "CAPACITOR_UNITS": ("CAN", "Capacitor units"),
}
CRITICALITY = {"TRANSFORMER": "A", "CIRCUIT_BREAKER": "A", "ISOLATOR": "B", "BUSBAR": "A", "CAPACITOR_BANK": "B", "STATION_TRANSFORMER": "B",
               "DC_SYSTEM": "A", "FIRE_SYSTEM": "B", "OIL_SEPARATOR": "C", "RECLOSER": "B", "GAS_SWITCH": "C", "FUSE": "C", "SWER_ISOLATOR": "C",
               "NOP": "B"}
MODELS = {   # make -> (model, interrupter or type)
    "ABB": ("ABB VD4", "Vacuum"), "Schneider": ("Schneider Evolis", "Vacuum"), "Siemens": ("Siemens 3AP1", "SF6"),
    "NOJA OSM": ("NOJA OSM38", "Vacuum"), "Schneider ADVC": ("Schneider U-Series", "Vacuum"),
    "Schneider RL": ("Schneider RL27", "SF6"), "Lucy": ("Lucy Sabre VRN2a", "SF6"), "Wilson SWER": ("Wilson SWER isolator", "Air"),
    "ABB EDO": ("ABB EDO fuse", "Expulsion"), "Schneider DO": ("Schneider DO fuse", "Expulsion"),
}
TX_MODELS = {"Wilson": "Wilson Power ONAN/ONAF", "Tyree": "Tyree TPT", "ABB": "ABB TrafoStar", "Siemens": "Siemens GEAFOL Oil",
             "Hyundai": "Hyundai HPT"}
CONTROLLERS = {"NOJA OSM": "NOJA RC10", "Schneider ADVC": "Schneider ADVC3"}
TX_COMPONENTS = [   # (suffix, class, description, model)
    ("BSH-HV", "BUSHING", "HV bushings (three phase)", "Condenser bushing, oil impregnated paper"),
    ("BSH-LV", "BUSHING", "LV bushings (three phase)", "Porcelain bushing"),
    ("OLTC", "TAP_CHANGER", "On-load tap changer", "MR OILTAP V"),
    ("RAD", "RADIATOR", "Radiator bank", "Pressed steel radiators"),
    ("FAN1", "FAN", "Cooling fan group 1", "Axial fan 1.1 kW"),
    ("FAN2", "FAN", "Cooling fan group 2", "Axial fan 1.1 kW"),
    ("CONS", "CONSERVATOR", "Conservator with air cell", "Conservator tank"),
    ("BUCH", "BUCHHOLZ", "Buchholz relay", "EMB BF80"),
    ("PRD", "PRESSURE_RELIEF", "Pressure relief device", "Qualitrol 208"),
    ("OTI", "TEMP_INDICATOR", "Top oil temperature indicator", "Qualitrol AKM 34"),
    ("WTI", "TEMP_INDICATOR", "Winding temperature indicator", "Qualitrol AKM 35"),
    ("OLI", "LEVEL_INDICATOR", "Conservator oil level indicator", "Magnetic level gauge"),
    ("BRTH", "BREATHER", "Silica gel breather", "MR MTraB"),
    ("87T", "PROTECTION_RELAY", "Transformer differential protection relay", "SEL-787"),
]


def _cls(e):
    return CLASS[e["eq_class"]]


class Plant:
    """Builds the plant from a built Network: sites, functional locations, equipment (switchyard, network devices, components)."""

    def __init__(self, net):
        self.net = net
        self.seed = net.seed
        self.sites, self.flocs, self.equipment = [], [], []
        self._eq_no = PLANT_EQUNR_BASE
        self._by_id = {}

    def next_equnr(self):
        self._eq_no += 1
        return f"{self._eq_no:018d}"

    def add(self, **e):
        e.setdefault("new", True)
        e.setdefault("parent_id", None)
        e.setdefault("designation", None)
        e.setdefault("legacy_tag", None)
        e.setdefault("normally_open", False)
        e.setdefault("in_service", True)
        if e["new"]:
            e["equnr"] = self.next_equnr()
        e.setdefault("criticality", CRITICALITY.get(e["eq_class"], "C"))
        self.equipment.append(e)
        self._by_id[e["equipment_id"]] = e
        return e

    def get(self, equipment_id):
        return self._by_id.get(equipment_id)

    # ------------------------------------------------------------------------------------------ build
    def build(self):
        for z in self.net.zones:
            self._zone(z)
        for t in self.net.tss:
            self._transmission(t)
        self._network_devices()
        self._components()
        return self

    def _site(self, site_id, kind, name, code, area, kv_hv, kv_lv, lat, lon, commissioned):
        loc = self.net._geo.locality(lat, lon) or dict(locality="", postcode="")
        r = rng_for(self.seed, "site_address", site_id)
        street = r.choice(["Grose Vale Road", "Bells Line of Road", "Castlereagh Road", "Old Bathurst Road", "Mulgoa Road", "Pacific Highway",
                           "Wisemans Ferry Road", "Northern Road", "Hawkesbury Valley Way", "Great Western Highway", "Wyong Road", "Terrigal Drive"])
        site = dict(site_id=site_id, kind=kind, name=name, code=code, area=area, kv_hv=kv_hv, kv_lv=kv_lv, lat=lat, lon=lon,
                    commissioned=commissioned, address=f"{r.randint(2, 380)} {street}, {loc['locality'].title()} NSW {loc['postcode']}".strip(),
                    suburb=loc["locality"].title(), postcode=loc["postcode"], lot=f"Lot {r.randint(1, 40)} DP{r.randint(200000, 1199999)}")
        self.sites.append(site)
        self.flocs.append(dict(floc=site_id, description=name, fltyp="S", parent=None, site_id=site_id, area=area))
        return site

    def _bay(self, site, bay, description):
        floc = f"{site['site_id']}-{bay}"
        self.flocs.append(dict(floc=floc, description=f"{site['name']}, {description}", fltyp="B", parent=site["site_id"], site_id=site["site_id"],
                               area=site["area"]))
        return floc

    def _legacy(self, site, text, year, keep=0.85):
        """The pre-2015 tag of equipment installed before the renumbering (most of it), as the old drawings and records wrote it."""
        if year >= 2015:
            return None
        r = rng_for(self.seed, "legacy", site["site_id"], text)
        return text if r.random() < keep else None

    def _zone(self, z):
        net, r = self.net, rng_for(self.seed, "plant", z["zs_id"])
        hv, lv = z["kv_primary"], z["kv_secondary"]
        H, L = HV_DIGIT[hv], LV_DIGIT[lv]
        site = self._site(z["zs_id"], "zone_substation", z["name"], z["code"], z["area"], hv, lv, z["lat"], z["lon"], z["commissioned"])
        code = z["code"]
        txs = [t for t in net.zs_transformers if t["zs_id"] == z["zs_id"]]
        cb_make = r.choice(["ABB", "Schneider", "Siemens"])
        # incoming subtransmission circuits: line isolator and incomer breaker each
        for k in range(1, z["supply_circuits"] + 1):
            bay = self._bay(site, f"IN{k}", f"{hv} kV incomer {k}")
            line = next(s for s in net.subtx_lines if s["to_id"] == z["zs_id"] and s["circuit"] == k)
            year = r.randint(max(1970, z["commissioned"]), 2022)
            self.add(equipment_id=f"{z['zs_id']}-IN{k}-QS", site_id=z["zs_id"], floc=bay, eq_class="ISOLATOR", bay=f"IN{k}",
                     description=f"{hv} kV line isolator, incomer {k} ({line['line_id']})", manufacturer="Hapam", model="Hapam SSB-II",
                     year=year, kv=hv, rating=1250, rating_unit="A", designation=f"QS-{H}0{k}", line_id=line["line_id"],
                     legacy_tag=self._legacy(site, f"{code}/{hv}QS{k}", year))
            year = r.randint(max(1985, z["commissioned"]), 2023)
            self.add(equipment_id=f"{z['zs_id']}-IN{k}-CB", site_id=z["zs_id"], floc=bay, eq_class="CIRCUIT_BREAKER", bay=f"IN{k}",
                     description=f"{hv} kV incomer circuit breaker {k}", manufacturer=cb_make, model=MODELS[cb_make][0] if hv < 66 else "Siemens 3AP1",
                     interrupter=MODELS[cb_make][1] if hv < 66 else "SF6", year=year, kv=hv, rating=1250, rating_unit="A", designation=f"CB-{H}0{k}",
                     legacy_tag=self._legacy(site, f"{code}/{hv}CB{k}", year))
        if z["supply_circuits"] > 1:   # the HV bus tie, normally open, so either incomer can carry the site
            self.add(equipment_id=f"{z['zs_id']}-HVBT-QS", site_id=z["zs_id"], floc=self._bay(site, "HVBT", f"{hv} kV bus tie"), eq_class="ISOLATOR",
                     bay="HVBT", description=f"{hv} kV bus tie isolator (normally open)", manufacturer="Hapam", model="Hapam SSB-II",
                     year=z["commissioned"], kv=hv, rating=1250, rating_unit="A", designation=f"QS-{H}00", normally_open=True)
        else:
            self.add(equipment_id=f"{z['zs_id']}-HVBUS", site_id=z["zs_id"], floc=self._bay(site, "HVBUS", f"{hv} kV busbar"), eq_class="BUSBAR",
                     bay="HVBUS", description=f"{hv} kV busbar", manufacturer="Site built", model="Tubular aluminium busbar", year=z["commissioned"],
                     kv=hv, rating=1250, rating_unit="A", designation=f"{hv} kV BUS")
        for t in txs:
            n = t["asset_id"][-1]
            bay = self._bay(site, f"TX{n}", f"transformer {n} bay")
            year = r.randint(max(1985, z["commissioned"]), 2023)
            self.add(equipment_id=f"{t['asset_id']}-HVCB", site_id=z["zs_id"], floc=bay, eq_class="CIRCUIT_BREAKER", bay=f"TX{n}",
                     description=f"{hv} kV transformer {n} circuit breaker", manufacturer=cb_make, model=MODELS[cb_make][0],
                     interrupter=MODELS[cb_make][1], year=year, kv=hv, rating=800, rating_unit="A", designation=f"CB-{H}1{n}",
                     legacy_tag=self._legacy(site, f"{code}/T{n}HV", year))
            self.add(equipment_id=t["asset_id"], site_id=z["zs_id"], floc=bay, eq_class="TRANSFORMER", bay=f"TX{n}", new=False, equnr=t["equnr"],
                     description=t["name"], manufacturer=t["manufacturer"], model=f"{TX_MODELS[t['manufacturer']]} {t['rating_mva']} MVA",
                     year=t["year"], kv=hv, kv_lv=lv, rating=t["rating_mva"], rating_unit="MVA", designation=f"T{n}", cooling=t["cooling"],
                     tap_range=t["tap_range"], legacy_tag=self._legacy(site, f"{code}/T{n}", t["year"], keep=1.0))
            year = r.randint(max(1985, z["commissioned"]), 2023)
            self.add(equipment_id=f"{t['asset_id']}-LVCB", site_id=z["zs_id"], floc=bay, eq_class="CIRCUIT_BREAKER", bay=f"TX{n}",
                     description=f"{lv} kV transformer {n} circuit breaker", manufacturer=cb_make, model=MODELS[cb_make][0],
                     interrupter=MODELS[cb_make][1], year=year, kv=lv, rating=2000, rating_unit="A", designation=f"CB-{L}0{n}",
                     legacy_tag=self._legacy(site, f"{code}/T{n}LV", year))
        for b in ("A", "B"):
            self.add(equipment_id=f"{z['zs_id']}-BUS{b}", site_id=z["zs_id"], floc=self._bay(site, f"BUS{b}", f"{lv} kV bus {b}"), eq_class="BUSBAR",
                     bay=f"BUS{b}", description=f"{lv} kV bus {b}", manufacturer="Site built", model="Metal-clad switchboard busbar",
                     year=z["commissioned"], kv=lv, rating=2000, rating_unit="A", designation=f"{lv} kV BUS {b}")
        year = r.randint(max(1985, z["commissioned"]), 2023)
        self.add(equipment_id=f"{z['zs_id']}-BSCB", site_id=z["zs_id"], floc=self._bay(site, "BS", f"{lv} kV bus section"), eq_class="CIRCUIT_BREAKER",
                 bay="BS", description=f"{lv} kV bus section circuit breaker", manufacturer=cb_make, model=MODELS[cb_make][0],
                 interrupter=MODELS[cb_make][1], year=year, kv=lv, rating=2000, rating_unit="A", designation=f"CB-{L}00",
                 legacy_tag=self._legacy(site, f"{code}/BS", year))
        # a capacitor bank on bus B at about half the sites (always at the showcase site), for voltage support
        if z["code"] == "KNV" or rng_for(self.seed, "capbank", z["zs_id"]).random() < 0.45:
            bay = self._bay(site, "CAP1", f"{lv} kV capacitor bank")
            year = r.randint(2000, 2021)
            self.add(equipment_id=f"{z['zs_id']}-CAP1-CB", site_id=z["zs_id"], floc=bay, eq_class="CIRCUIT_BREAKER", bay="CAP1",
                     description=f"{lv} kV capacitor bank circuit breaker", manufacturer=cb_make, model=MODELS[cb_make][0],
                     interrupter=MODELS[cb_make][1], year=year, kv=lv, rating=630, rating_unit="A", designation=f"CB-{L}27")
            self.add(equipment_id=f"{z['zs_id']}-CAP1", site_id=z["zs_id"], floc=bay, eq_class="CAPACITOR_BANK", bay="CAP1",
                     description=f"{lv} kV capacitor bank (5 MVAr)", manufacturer="Schneider", model="Schneider Propivar 5 MVAr", year=year,
                     kv=lv, rating=5, rating_unit="MVAr", designation=f"CAP-{L}01", legacy_tag=self._legacy(site, f"{code}/CAP1", year))
        st = self._bay(site, "SVC", "station services")
        self.add(equipment_id=f"{z['zs_id']}-STX", site_id=z["zs_id"], floc=st, eq_class="STATION_TRANSFORMER", bay="SVC",
                 description=f"Station services transformer {lv} kV/415 V", manufacturer="Wilson", model="Wilson 200 kVA", year=z["commissioned"],
                 kv=lv, rating=200, rating_unit="kVA", designation="STX-1")
        self.add(equipment_id=f"{z['zs_id']}-DC", site_id=z["zs_id"], floc=st, eq_class="DC_SYSTEM", bay="SVC",
                 description="110 V DC battery and charger", manufacturer="Alpha", model="Alpha 110 V 200 Ah", year=r.randint(2012, 2024),
                 kv=0.11, rating=200, rating_unit="Ah", designation="DC-1")
        self.add(equipment_id=f"{z['zs_id']}-FIRE", site_id=z["zs_id"], floc=st, eq_class="FIRE_SYSTEM", bay="SVC",
                 description="Transformer deluge fire protection system", manufacturer="Wormald", model="Wormald deluge", year=r.randint(1995, 2020),
                 kv=0, rating=0, rating_unit="", designation="FPS-1")
        self.add(equipment_id=f"{z['zs_id']}-OILSEP", site_id=z["zs_id"], floc=st, eq_class="OIL_SEPARATOR", bay="SVC",
                 description="Oil containment and separator", manufacturer="Humes", model="Humes oil separator 30 kL", year=r.randint(1990, 2018),
                 kv=0, rating=30, rating_unit="kL", designation="OSP-1")

    def _transmission(self, t):
        net, r = self.net, rng_for(self.seed, "plant", t["ts_id"])
        lv = t["kv_secondary"]
        L = LV_DIGIT[lv]
        site = self._site(t["ts_id"], "transmission_substation", t["name"], t["code"], t["area"], 132, lv, t["lat"], t["lon"], t["commissioned"])
        lines = [x for x in net.tx_lines if x["to_id"] == t["ts_id"]]
        for k, line in enumerate(lines, 1):
            bay = self._bay(site, f"IN{k}", f"132 kV incomer {k}")
            self.add(equipment_id=f"{t['ts_id']}-IN{k}-QS", site_id=t["ts_id"], floc=bay, eq_class="ISOLATOR", bay=f"IN{k}",
                     description=f"132 kV line isolator, incomer {k} ({line['line_id']})", manufacturer="Hapam", model="Hapam SSB-II",
                     year=t["commissioned"], kv=132, rating=2000, rating_unit="A", designation=f"QS-10{k}", line_id=line["line_id"])
            self.add(equipment_id=f"{t['ts_id']}-IN{k}-CB", site_id=t["ts_id"], floc=bay, eq_class="CIRCUIT_BREAKER", bay=f"IN{k}",
                     description=f"132 kV incomer circuit breaker {k}", manufacturer="Siemens", model="Siemens 3AP1", interrupter="SF6",
                     year=r.randint(max(1985, t["commissioned"]), 2022), kv=132, rating=2000, rating_unit="A", designation=f"CB-10{k}")
        for tx in [x for x in net.ts_transformers if x["ts_id"] == t["ts_id"]]:
            n = tx["asset_id"][-1]
            bay = self._bay(site, f"TX{n}", f"transformer {n} bay")
            self.add(equipment_id=f"{tx['asset_id']}-HVCB", site_id=t["ts_id"], floc=bay, eq_class="CIRCUIT_BREAKER", bay=f"TX{n}",
                     description=f"132 kV transformer {n} circuit breaker", manufacturer="Siemens", model="Siemens 3AP1", interrupter="SF6",
                     year=r.randint(max(1985, t["commissioned"]), 2022), kv=132, rating=1250, rating_unit="A", designation=f"CB-11{n}")
            self.add(equipment_id=tx["asset_id"], site_id=t["ts_id"], floc=bay, eq_class="TRANSFORMER", bay=f"TX{n}", new=False, equnr=tx["equnr"],
                     description=tx["name"], manufacturer=tx["manufacturer"], model=f"{TX_MODELS[tx['manufacturer']]} {tx['rating_mva']} MVA",
                     year=tx["year"], kv=132, kv_lv=lv, rating=tx["rating_mva"], rating_unit="MVA", designation=f"T{n}", cooling=tx["cooling"],
                     tap_range=tx["tap_range"], legacy_tag=self._legacy(site, f"{t['code']}/T{n}", tx["year"], keep=1.0))
            self.add(equipment_id=f"{tx['asset_id']}-LVCB", site_id=t["ts_id"], floc=bay, eq_class="CIRCUIT_BREAKER", bay=f"TX{n}",
                     description=f"{lv} kV transformer {n} circuit breaker", manufacturer="ABB", model="ABB VD4", interrupter="Vacuum",
                     year=r.randint(max(1985, t["commissioned"]), 2022), kv=lv, rating=2500, rating_unit="A", designation=f"CB-{L}0{n}")
        for b in ("A", "B"):
            self.add(equipment_id=f"{t['ts_id']}-BUS{b}", site_id=t["ts_id"], floc=self._bay(site, f"BUS{b}", f"{lv} kV bus {b}"), eq_class="BUSBAR",
                     bay=f"BUS{b}", description=f"{lv} kV bus {b}", manufacturer="Site built", model="Tubular aluminium busbar",
                     year=t["commissioned"], kv=lv, rating=2500, rating_unit="A", designation=f"{lv} kV BUS {b}")
        self.add(equipment_id=f"{t['ts_id']}-BSCB", site_id=t["ts_id"], floc=self._bay(site, "BS", f"{lv} kV bus section"), eq_class="CIRCUIT_BREAKER",
                 bay="BS", description=f"{lv} kV bus section circuit breaker", manufacturer="ABB", model="ABB VD4", interrupter="Vacuum",
                 year=t["commissioned"], kv=lv, rating=2500, rating_unit="A", designation=f"CB-{L}00")
        outs = [s for s in net.subtx_lines if s["ts_id"] == t["ts_id"]]
        for k, s in enumerate(outs, 1):
            bay = self._bay(site, f"OUT{k}", f"{lv} kV circuit {k} to {s['to_id']}")
            self.add(equipment_id=f"{t['ts_id']}-OUT{k}-CB", site_id=t["ts_id"], floc=bay, eq_class="CIRCUIT_BREAKER", bay=f"OUT{k}",
                     description=f"{lv} kV feeder circuit breaker to {s['to_id']} ({s['line_id']})", manufacturer="ABB", model="ABB VD4",
                     interrupter="Vacuum", year=r.randint(max(1985, t["commissioned"]), 2022), kv=lv, rating=1250, rating_unit="A",
                     designation=f"CB-{L}3{k}", line_id=s["line_id"], to_site=s["to_id"])
        st = self._bay(site, "SVC", "station services")
        self.add(equipment_id=f"{t['ts_id']}-DC", site_id=t["ts_id"], floc=st, eq_class="DC_SYSTEM", bay="SVC", description="110 V DC battery and charger",
                 manufacturer="Alpha", model="Alpha 110 V 400 Ah", year=r.randint(2012, 2024), kv=0.11, rating=400, rating_unit="Ah", designation="DC-1")
        self.add(equipment_id=f"{t['ts_id']}-FIRE", site_id=t["ts_id"], floc=st, eq_class="FIRE_SYSTEM", bay="SVC",
                 description="Transformer deluge fire protection system", manufacturer="Wormald", model="Wormald deluge", year=r.randint(1995, 2020),
                 kv=0, rating=0, rating_unit="", designation="FPS-1")

    def _network_devices(self):
        """The feeder devices of the network model join the hierarchy: their site (the zone substation), designation and legacy tag."""
        zone_of = {f["feeder_id"]: f["zs_id"] for f in self.net.feeders}
        site_of = {s["site_id"]: s for s in self.sites}
        kv_of = {f["feeder_id"]: f["kv"] for f in self.net.feeders}
        counts = {}
        letter = {"RECLOSER": "RC", "GAS_SWITCH": "SW", "NOP": "NOT", "SWER_ISOLATOR": "IS", "FUSE": "FS"}
        for d in self.net.devices:
            zs = zone_of[d["feeder_id"]]
            site = site_of[zs]
            fno = int(d["feeder_id"][-2:])
            if d["type"] == "CB":
                L = LV_DIGIT[kv_of[d["feeder_id"]]]
                desig = f"CB-{L}{1 if fno <= 3 else 2}{fno}"
                bay = f"F{fno:02d}"
                floc = self._bay(site, bay, f"feeder {fno} bay")
                legacy = self._legacy(site, f"{site['code']} CB{fno}", d["year"])
            else:
                key = (zs, d["feeder_id"], d["type"])
                counts[key] = counts.get(key, 0) + 1
                n = counts[key]
                desig = f"{letter[d['type']]}-{fno}{n:03d}" if d["type"] == "FUSE" else f"{letter[d['type']]}-{fno}{n:02d}"
                bay, floc = None, d["feeder_id"]
                legacy = self._legacy(site, f"{site['code']}-{fno} {letter[d['type']][0]}{n}", d["year"], keep=0.7)
            eq_class = {"CB": "CIRCUIT_BREAKER"}.get(d["type"], d["type"])
            make = d["make"]
            self.add(equipment_id=d["device_id"], site_id=zs, floc=floc, eq_class=eq_class, bay=bay, new=False, equnr=d["equnr"],
                     description=f"{CLASS[eq_class][1]} {d['device_id']}", manufacturer=make.split(" ")[0], model=MODELS.get(make, (make, ""))[0],
                     interrupter=MODELS.get(make, ("", ""))[1], year=d["year"], kv=kv_of[d["feeder_id"]], rating=d["rating_amps"], rating_unit="A",
                     designation=desig, legacy_tag=legacy, normally_open=d["normally_open"], feeder_id=d["feeder_id"], make=make,
                     tie_to_feeder=d.get("tie_to_feeder"))
        # the feeder lines themselves are functional locations under their bay
        for f in self.net.feeders:
            self.flocs.append(dict(floc=f["feeder_id"], description=f"{f['name']} ({f['kv']} kV)", fltyp="F",
                                   parent=f"{f['zs_id']}-F{int(f['feeder_id'][-2:]):02d}", site_id=f["zs_id"], area=f["area"]))

    def _components(self):
        """Children of the main plant and the network devices."""
        for e in list(self.equipment):
            r = rng_for(self.seed, "components", e["equipment_id"])
            kids = []
            if e["eq_class"] == "TRANSFORMER":
                for suffix, cls, desc, model in TX_COMPONENTS:
                    if suffix.startswith("FAN") and "ONAF" not in (e.get("cooling") or ""):
                        continue
                    kids.append((suffix, cls, desc, model, e["year"] if cls not in ("PROTECTION_RELAY", "GAS_MONITOR") else r.randint(2008, 2024)))
                if e["rating"] >= 30 or e["equipment_id"] == "ZS-KNV-TX1":   # the larger units and the showcase transformer carry an online gas monitor
                    kids.append(("DGA", "GAS_MONITOR", "Online dissolved gas monitor", "Hitachi Energy CoreSense M10", r.randint(2016, 2024)))
            elif e["eq_class"] == "CIRCUIT_BREAKER":
                kids = [("MECH", "MECHANISM", "Spring operating mechanism", "Spring charged mechanism", e["year"]),
                        ("REL", "PROTECTION_RELAY", "Overcurrent and earth fault protection relay", r.choice(["SEL-751", "ABB REF615", "Schneider P14N"]),
                         r.randint(max(2005, e["year"]), 2024)),
                        ("CT", "CURRENT_TRANSFORMER", "Current transformers (three phase)", "Ring type CT 600/1", e["year"])]
            elif e["eq_class"] == "RECLOSER":
                make = e.get("make", "")
                kids = [("CTRL", "CONTROLLER", "Recloser controller", CONTROLLERS.get(make, "Recloser controller"), r.randint(max(2008, e["year"]), 2024)),
                        ("BATT", "BATTERY", "Controller battery", "12 V sealed lead acid 26 Ah", r.randint(2019, 2025)),
                        ("CT", "CURRENT_TRANSFORMER", "Integral current transformers", "Integral CT 2000/1", e["year"]),
                        ("SA", "SURGE_ARRESTER", "Surge arresters (both sides)", "Metal oxide arrester", e["year"])]
            elif e["eq_class"] == "GAS_SWITCH" and r.random() < 0.4:
                kids = [("ACT", "ACTUATOR", "Motor actuator for remote operation", "Motorised actuator 24 V DC", r.randint(max(2005, e["year"]), 2024))]
            elif e["eq_class"] == "CAPACITOR_BANK":
                kids = [("CANS", "CAPACITOR_UNITS", "Capacitor units (36)", "Propivar 139 kVAr units", e["year"]),
                        ("REL", "PROTECTION_RELAY", "Capacitor unbalance protection relay", "SEL-751", r.randint(max(2008, e["year"]), 2024))]
            for suffix, cls, desc, model, year in kids:
                self.add(equipment_id=f"{e['equipment_id']}-{suffix}", parent_id=e["equipment_id"], site_id=e["site_id"], floc=e["floc"],
                         eq_class=cls, bay=e.get("bay"), description=f"{desc}, {e['description']}"[:120], manufacturer=model.split(" ")[0],
                         model=model, year=year, kv=e.get("kv"), rating=None, rating_unit="", designation=None,
                         criticality=e["criticality"], feeder_id=e.get("feeder_id"))

    # ------------------------------------------------------------------------------------------ characteristics
    def characteristics(self, e):
        """The classification values SAP holds for the equipment (AUSP): serial number, model and the ratings that matter for its class."""
        r = rng_for(self.seed, "serial", e["equipment_id"])
        make = (e.get("manufacturer") or "XX")[:2].upper()
        out = [("SERIAL_NUMBER", f"{make}{e['year'] % 100:02d}-{r.randint(10000, 99999)}"), ("MODEL", e.get("model") or ""),
               ("CRITICALITY", e["criticality"])]
        if e.get("kv"):
            out.append(("RATED_VOLTAGE_KV", f"{e['kv']}"))
        cls = e["eq_class"]
        if cls == "TRANSFORMER":
            out += [("RATED_POWER_MVA", f"{e['rating']}"), ("VOLTAGE_RATIO", f"{e['kv']}/{e['kv_lv']} kV"), ("VECTOR_GROUP", "Dyn1" if e["kv"] < 132 else "YNd1"),
                    ("IMPEDANCE_PCT", f"{r.uniform(8.5, 12.5):.1f}"), ("COOLING", e.get("cooling") or ""), ("TAP_RANGE", e.get("tap_range") or ""),
                    ("OIL_VOLUME_L", f"{int(e['rating'] * r.uniform(520, 640))}"), ("MASS_T", f"{e['rating'] * r.uniform(1.4, 1.8):.0f}")]
        elif cls in ("CIRCUIT_BREAKER", "RECLOSER", "GAS_SWITCH", "ISOLATOR", "NOP"):
            out += [("RATED_CURRENT_A", f"{e.get('rating') or ''}"), ("INTERRUPTER", e.get("interrupter") or "")]
            if cls in ("CIRCUIT_BREAKER", "RECLOSER"):
                out.append(("BREAKING_CAPACITY_KA", "25" if (e.get("kv") or 0) <= 33 else "31.5"))
        elif cls == "CAPACITOR_BANK":
            out.append(("RATED_POWER_MVAR", f"{e['rating']}"))
        return out


# ---------------------------------------------------------------------------------------------- writers
def _write_csv(path, header, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def write_plant(plant, root, stamp):
    """SAP (EQUI change file 2, EQUZ, IFLOT, AUSP) and the ADMS switching designations."""
    h = ["ODQ_CHANGEMODE", "ODQ_ENTITYCNTR"]
    equi = [["C", 0, e["equnr"], "M", _cls(e)[0], e.get("manufacturer") or "", e["year"], f"{e['year']}0701", e["equipment_id"],
             (e.get("description") or "")[:40]] for e in plant.equipment if e["new"]]
    _write_csv(os.path.join(root, "sap", "EQUI", f"EQUI_{stamp}_000002.csv"),
               h + ["EQUNR", "EQTYP", "EQART", "HERST", "BAUJJ", "INBDT", "INVNR", "EQKTX"], equi)
    equnr_of = {e["equipment_id"]: e["equnr"] for e in plant.equipment}
    area_of = {s["site_id"]: s["area"] for s in plant.sites}
    name_of = {s["site_id"]: s["name"] for s in plant.sites}
    equz = [["C", 0, e["equnr"], equnr_of.get(e["parent_id"], "") if e["parent_id"] else "", e.get("legacy_tag") or "", e["floc"],
             area_of[e["site_id"]]] for e in plant.equipment]
    # the network's distribution substations and poles are installed on their feeder too
    for d in plant.net.dss:
        equz.append(["C", 0, d["equnr"], "", "", d["feeder_id"], d["feeder_id"].split("-")[0]])
    _write_csv(os.path.join(root, "sap", "EQUZ", f"EQUZ_{stamp}_000001.csv"), h + ["EQUNR", "HEQUI", "TIDNR", "TPLNR", "IWERK"], equz)
    iflot = [["C", 0, f["floc"], f["description"][:40], f["fltyp"], f["parent"] or "", f["area"]] for f in plant.flocs]
    _write_csv(os.path.join(root, "sap", "IFLOT", f"IFLOT_{stamp}_000001.csv"), h + ["TPLNR", "PLTXT", "FLTYP", "TPLMA", "IWERK"], iflot)
    ausp = [["C", 0, e["equnr"], name, value] for e in plant.equipment for name, value in plant.characteristics(e)]
    _write_csv(os.path.join(root, "sap", "AUSP", f"AUSP_{stamp}_000001.csv"), h + ["OBJEK", "ATNAM", "ATWRT"], ausp)
    # ADMS designations: most switching devices; about one in eight is missing (a gap the drawing fusion closes)
    rows = []
    for e in plant.equipment:
        if not e.get("designation") or e["eq_class"] not in ("CIRCUIT_BREAKER", "ISOLATOR", "RECLOSER", "GAS_SWITCH", "NOP", "SWER_ISOLATOR", "CAPACITOR_BANK"):
            continue
        if e["site_id"] != "ZS-KNV" and rng_for(plant.seed, "adms_desig", e["equipment_id"]).random() < 0.12:
            continue
        rows.append([e["equipment_id"], name_of[e["site_id"]], e["designation"],
                     e.get("kv") or "", "open" if e["normally_open"] else "closed"])
    _write_csv(os.path.join(root, "adms", "designations", f"designations_{stamp}.csv"),
               ["mrid", "substation", "operating_designation", "nominal_kv", "normal_state"], rows)
    # the property register (land and title): where each site is, by street address and title, keyed by its functional location
    prop = []
    for k, x in enumerate(plant.sites, 1):
        r = rng_for(plant.seed, "property", x["site_id"])
        prop.append([f"PR-{k:05d}", x["site_id"], x["name"], x["address"].split(",")[0], x["suburb"], "NSW", x["postcode"], x["lot"],
                     r.randint(2500, 9000) if x["kind"] == "zone_substation" else r.randint(12000, 30000),
                     r.choice(["SP2 Infrastructure", "RU1 Primary Production", "IN1 General Industrial", "R2 Low Density Residential"]),
                     "Freehold", f"{x['commissioned']}-07-01"])
    _write_csv(os.path.join(root, "property", f"site_register_{stamp}.csv"),
               ["property_id", "functional_location", "site_name", "street_address", "suburb", "state", "postcode", "lot_plan", "land_area_m2",
                "zoning", "tenure", "acquired_on"], prop)
    return dict(equipment=len(plant.equipment), new_equipment=len(equi), flocs=len(plant.flocs), characteristics=len(ausp), designations=len(rows))

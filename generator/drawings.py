"""Engineering documents as the document management system issues them (the landing volume's edms/ and substation_automation/).

- Single line diagrams (SLD): one per zone substation, transmission substation and feeder. The current revision comes as the issued
  PDF, a preview image (the rendition the document system shows) and the CAD attribute extract (every block on the drawing with its
  tag, symbol and position, as CAD data extraction writes it). Older revisions come as PDF only, as scanned history does, with the
  numbering used before the 2015 renumbering and without plant added since.
- P&IDs (piping and instrumentation diagrams) where a substation has fluid plant: each power transformer's cooling and oil system
  (asset level) and each zone substation's fire protection and oil containment (site level). Each comes as DEXPI XML (the open P&ID
  exchange format, with every item's tag, class, position and connections), the issued PDF and a preview.
- Substation configuration (IEC 61850 SCL, .scd): each zone substation's voltage levels, bays, conducting equipment and IEDs.
- Standards and procedures, equipment datasheets, safety lesson bulletins, thermal survey reports and power system study reports, as
  text PDFs.
- edms/register_<stamp>.csv: the document register (number, revision, title, type, status, functional location, files). The
  functional location is missing for some documents, which the fusion resolves from the title.
Drawings carry a few realistic gaps: an older revision's legacy tags, a device installed after the drawing date, one drawn but since
removed, and a drafting slip in a tag. Matplotlib renders the PDFs and previews; everything else is stdlib.
"""
import csv
import datetime as dt
import os
import textwrap
from xml.sax.saxutils import quoteattr

import matplotlib

matplotlib.use("Agg")
matplotlib.rcParams["pdf.fonttype"] = 42   # embedded TrueType, so the text layer reads back
matplotlib.rcParams["font.family"] = "DejaVu Sans"
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Circle, FancyBboxPatch, Polygon, Rectangle  # noqa: E402

from network import rng_for  # noqa: E402

W, H = 420.0, 297.0   # A3 landscape, millimetres
HV_C, BUS_C, LV_C, INK = "#1f5fbf", "#c8302a", "#1f8a4c", "#1b1b1b"
OWNER = "Distribution Network Engineering"


def _mk(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)


class Sheet:
    """One A3 drawing: matplotlib axes in millimetres, symbol helpers, and the CAD block list."""

    def __init__(self, title, docno, rev, date, subtitle=""):
        self.fig = plt.figure(figsize=(W / 25.4, H / 25.4))
        self.ax = self.fig.add_axes([0, 0, 1, 1])
        self.ax.set_xlim(0, W)
        self.ax.set_ylim(0, H)
        self.ax.axis("off")
        self.blocks = []
        self.docno, self.rev = docno, rev
        ax = self.ax
        ax.add_patch(Rectangle((6, 6), W - 12, H - 12, fill=False, lw=1.2, color=INK))
        ax.add_patch(Rectangle((8, 8), W - 16, H - 16, fill=False, lw=0.4, color=INK))
        for i in range(8):   # grid references along the border
            ax.text(8 + (W - 16) * (i + 0.5) / 8, H - 6.8, str(i + 1), fontsize=5, ha="center", color="#555")
        for j, ch in enumerate("ABCDEF"):
            ax.text(6.8, 8 + (H - 16) * (5 - j + 0.5) / 6, ch, fontsize=5, va="center", color="#555")
        ax.text(16, H - 20, title, fontsize=13, weight="bold", color=INK)
        if subtitle:
            ax.text(16, H - 27, subtitle, fontsize=8, color="#333")
        # title block
        x0, y0 = W - 132, 10
        ax.add_patch(Rectangle((x0, y0), 124, 40, fill=False, lw=0.8, color=INK))
        for y in (y0 + 10, y0 + 20, y0 + 30):
            ax.plot([x0, x0 + 124], [y, y], lw=0.4, color=INK)
        ax.text(x0 + 3, y0 + 33, OWNER, fontsize=7, weight="bold")
        ax.text(x0 + 3, y0 + 23, title[:62], fontsize=6)
        ax.text(x0 + 3, y0 + 13, f"Drawing No: {docno}", fontsize=6.5)
        ax.text(x0 + 70, y0 + 13, f"Revision: {rev}", fontsize=6.5)
        ax.text(x0 + 3, y0 + 3, f"Date: {date}", fontsize=6.5)
        ax.text(x0 + 70, y0 + 3, "Sheet 1 of 1", fontsize=6.5)
        # a simple owner mark
        for k, c in enumerate(("#1f8a4c", "#1f5fbf", "#c98a1e")):
            ax.add_patch(Circle((x0 - 10 - k * 4.5, y0 + 33), 2.2, color=c, lw=0))

    def block(self, kind, tag, x, y, w, h, equip="", attrs=""):
        self.blocks.append(dict(block=kind, tag=tag, x=round(x, 2), y=round(y, 2), w=round(w, 2), h=round(h, 2), equip=equip, attrs=attrs))

    def label(self, x, y, text, size=6, ha="left", color=INK, weight="normal"):
        self.ax.text(x, y, text, fontsize=size, ha=ha, va="center", color=color, weight=weight)

    def line(self, pts, color=INK, lw=1.0, ls="-"):
        xs, ys = zip(*pts)
        self.ax.plot(xs, ys, color=color, lw=lw, ls=ls, solid_capstyle="butt")

    def arrow(self, x, y, dx, color):
        self.ax.add_patch(Polygon([(x, y - 1.6), (x, y + 1.6), (x + dx, y)], closed=True, color=color, lw=0))

    # symbols, centred on (x, y), drawn on a horizontal run unless vertical=True
    def cb(self, x, y, tag, equip="", color=INK, vertical=False, open_=False):
        s = 3.2
        self.ax.add_patch(Rectangle((x - s, y - s), 2 * s, 2 * s, fill=open_, facecolor="white", lw=0.9, edgecolor=color))
        self.ax.plot([x - s, x + s], [y - s, y + s], lw=0.7, color=color)
        lx, ly = (x + 5, y) if vertical else (x, y + 6.2)
        self.label(lx, ly, tag, 5.6, ha="left" if vertical else "center")
        self.block("CB", tag, x - s, y - s, 2 * s, 2 * s, equip)

    def recloser(self, x, y, tag, equip="", color=INK):
        s = 3.2
        self.ax.add_patch(Rectangle((x - s, y - s), 2 * s, 2 * s, fill=True, facecolor="white", lw=0.9, edgecolor=color))
        self.ax.text(x, y, "R", fontsize=6, ha="center", va="center", weight="bold", color=color)
        self.label(x, y + 6.2, tag, 5.6, ha="center")
        self.block("RC", tag, x - s, y - s, 2 * s, 2 * s, equip)

    def isolator(self, x, y, tag, equip="", color=INK, vertical=False, open_=False, kind="QS"):
        if vertical:
            self.ax.plot([x, x], [y - 4, y - 1.5], color=color, lw=0.9)
            self.ax.plot([x, x + 2.8], [y - 1.5, y + 3.2], color=color, lw=0.9)
            self.ax.plot([x, x], [y + 2.5, y + 4], color=color, lw=0.9)
            self.label(x + 5, y, tag, 5.6)
        else:
            self.ax.plot([x - 4, x - 1.5], [y, y], color=color, lw=0.9)
            self.ax.plot([x - 1.5, x + 3.2], [y, y + (3.4 if open_ else 2.2)], color=color, lw=0.9)
            self.ax.plot([x + 2.5, x + 4], [y, y], color=color, lw=0.9)
            self.label(x, y + 6.2, tag, 5.6, ha="center")
        self.block(kind, tag, x - 4, y - 4, 8, 8, equip)

    def transformer(self, x, y, tag, sub, equip="", vertical=False):
        if vertical:
            self.ax.add_patch(Circle((x, y + 3.2), 4.6, fill=False, lw=1.0, color=INK))
            self.ax.add_patch(Circle((x, y - 3.2), 4.6, fill=False, lw=1.0, color=INK))
            self.label(x + 7, y + 2.5, tag, 6.4, weight="bold")
            self.label(x + 7, y - 2.5, sub, 5.2)
        else:
            self.ax.add_patch(Circle((x - 3.2, y), 4.6, fill=False, lw=1.0, color=INK))
            self.ax.add_patch(Circle((x + 3.2, y), 4.6, fill=False, lw=1.0, color=INK))
            self.label(x, y + 9, tag, 6.4, ha="center", weight="bold")
            self.label(x, y - 8.5, sub, 5.0, ha="center")
        self.block("TX", tag, x - 8, y - 8, 16, 16, equip)

    def fuse(self, x, y, tag, equip=""):
        self.ax.add_patch(Rectangle((x - 1.4, y - 3), 2.8, 6, fill=False, lw=0.8, color=INK))
        self.ax.plot([x, x], [y - 3, y + 3], lw=0.6, color=INK)
        self.label(x + 2.6, y, tag, 4.8)
        self.block("FS", tag, x - 1.4, y - 3, 2.8, 6, equip)

    def capacitor(self, x, y, tag, equip=""):
        self.ax.plot([x - 4, x + 4], [y + 1, y + 1], lw=1.2, color=INK)
        self.ax.plot([x - 4, x + 4], [y - 1, y - 1], lw=1.2, color=INK)
        self.label(x + 6, y, tag, 5.6)
        self.block("CAP", tag, x - 4, y - 3, 8, 6, equip)

    def ds(self, x, y, text):
        self.ax.add_patch(Circle((x, y + 1.3), 1.6, fill=False, lw=0.6, color=INK))
        self.ax.add_patch(Circle((x, y - 1.3), 1.6, fill=False, lw=0.6, color=INK))
        self.label(x + 2.8, y, text, 4.6)

    def legend(self, items):
        x, y = 12, 50
        self.ax.add_patch(Rectangle((x, 10), 150, 40, fill=False, lw=0.6, color=INK))
        self.label(x + 3, y - 4, "LEGEND", 6.2, weight="bold")
        for i, (kind, text) in enumerate(items):
            cx, cy = x + 8 + (i // 5) * 72, y - 12 - (i % 5) * 6.6
            if kind in ("hv", "bus", "lv"):
                self.ax.plot([cx - 5, cx + 5], [cy, cy], lw=1.6, color={"hv": HV_C, "bus": BUS_C, "lv": LV_C}[kind])
            elif kind == "nop":
                self.ax.plot([cx - 5, cx + 5], [cy, cy], lw=1.0, color=INK, ls="--")
            else:
                self.ax.text(cx, cy, {"cb": "[X]", "rc": "[R]", "qs": "/", "tx": "OO", "fs": "[ ]", "cap": "| |", "ds": "o"}[kind], fontsize=5.5,
                             ha="center", va="center")
            self.label(cx + 8, cy, text, 5.2)

    def notes(self, lines):
        lines = [t for t in lines if t]
        x, y = 168, 50
        self.ax.add_patch(Rectangle((x, 10), 112, 40, fill=False, lw=0.6, color=INK))
        self.label(x + 3, y - 4, "NOTES", 6.2, weight="bold")
        for i, t in enumerate(lines[:5]):
            self.label(x + 3, y - 11 - i * 6, f"{i + 1}. {t}", 5.0)

    def save(self, pdf_path, png_path=None):
        _mk(pdf_path)
        self.fig.savefig(pdf_path)
        if png_path:
            self.fig.savefig(png_path, dpi=120)
        plt.close(self.fig)


# ---------------------------------------------------------------------------------------------- single line diagrams
def _site_name(s):
    return s["name"].replace(" zone substation", "").replace(" transmission substation", "")


def zone_sld(plant, site, rev, date, legacy=False, show_cap=True, paths=None):
    """A zone substation: incomers, transformers, buses, bus section, feeder breakers, capacitor bank."""
    net = plant.net
    eq = {e["equipment_id"]: e for e in plant.equipment if e["site_id"] == site["site_id"]}
    tag = lambda e: ((e.get("legacy_tag") or e["designation"]) if legacy else e["designation"]) or ""
    equip = lambda e: "" if legacy else e["equipment_id"]
    title = f"{_site_name(site).upper()} ZONE SUBSTATION {site['kv_hv']}/{site['kv_lv']} kV"
    sh = Sheet(title, f"DN-SLD-{site['site_id']}", rev, date, f"Single line diagram. {site['address']}.")
    zid = site["site_id"]
    incomers = sorted([e for e in eq.values() if e["equipment_id"].endswith("-CB") and "-IN" in e["equipment_id"]], key=lambda e: e["equipment_id"])
    txs = sorted([e for e in eq.values() if e["eq_class"] == "TRANSFORMER"], key=lambda e: e["equipment_id"])
    ys = {1: 205, 2: 120}
    # HV side
    for k, cb in enumerate(incomers, 1):
        y = ys[k] if len(incomers) > 1 else 162
        line = next(s for s in net.subtx_lines if s["to_id"] == zid and s["circuit"] == k)
        ts = next(t for t in net.tss if t["ts_id"] == line["from_id"])
        sh.label(14, y + 12, f"From {_site_name(ts)} TS", 6.2, weight="bold")
        sh.label(14, y + 6, f"{line['line_id']} ({site['kv_hv']} kV)", 5.4)
        sh.line([(14, y), (60, y)], HV_C, 1.4)
        sh.arrow(56, y, 4, HV_C)
        sh.isolator(70, y, tag(eq[f"{zid}-IN{k}-QS"]), equip(eq[f"{zid}-IN{k}-QS"]), HV_C)
        sh.cb(88, y, tag(cb), equip(cb), HV_C)
        sh.line([(60, y), (66, y)], HV_C, 1.4)
        sh.line([(74, y), (84.8, y)], HV_C, 1.4)
        sh.line([(91.2, y), (110, y)], HV_C, 1.4)
    if len(incomers) > 1:
        sh.line([(110, ys[1]), (110, ys[2])], HV_C, 1.4, "--")
        bt = eq.get(f"{zid}-HVBT-QS")
        if bt:
            sh.isolator(110, (ys[1] + ys[2]) / 2, tag(bt), equip(bt), HV_C, vertical=True, open_=True)
    else:
        bus = eq.get(f"{zid}-HVBUS")
        sh.line([(110, ys[1] + 6), (110, ys[2] - 6)], HV_C, 2.2)
        sh.label(104, ys[1] + 12, f"{site['kv_hv']} kV BUS", 5.6)
        if bus:
            sh.block("BUS", bus["designation"], 108, ys[2] - 6, 4, ys[1] - ys[2] + 12, equip(bus))
    for t in txs:
        n = int(t["designation"][-1])
        y = ys.get(n, 162)
        hv = eq[f"{t['equipment_id']}-HVCB"]
        lv = eq[f"{t['equipment_id']}-LVCB"]
        sh.line([(110, y), (124.8, y)], HV_C, 1.4)
        sh.cb(128, y, tag(hv), equip(hv), HV_C)
        sh.line([(131.2, y), (146, y)], HV_C, 1.4)
        sh.transformer(154, y, tag(t), f"{t['kv']}/{t['kv_lv']} kV {t['rating']} MVA {t.get('cooling') or ''}", equip(t))
        sh.line([(162, y), (176.8, y)], LV_C, 1.4)
        sh.cb(180, y, tag(lv), equip(lv), LV_C)
        sh.line([(183.2, y), (200, y)], LV_C, 1.4)
    # LV buses
    buses = {"A": (180, 250), "B": (72, 160)}
    for b, (y0, y1) in buses.items():
        bus = eq[f"{zid}-BUS{b}"]
        sh.line([(200, y0), (200, y1)], BUS_C, 3.0)
        sh.label(195, y1 + 5, f"{site['kv_lv']} kV BUS {b}", 6.2, weight="bold")
        sh.block("BUS", bus["designation"], 198.5, y0, 3, y1 - y0, equip(bus))
    bs = eq[f"{zid}-BSCB"]
    sh.line([(200, 160), (200, 167)], BUS_C, 1.2)
    sh.cb(200, 170.5, tag(bs), equip(bs), BUS_C, vertical=True)
    sh.line([(200, 174), (200, 180)], BUS_C, 1.2)
    # feeders
    feeders = sorted([e for e in eq.values() if e["eq_class"] == "CIRCUIT_BREAKER" and e.get("feeder_id")], key=lambda e: e["feeder_id"])
    for i, f in enumerate(feeders):
        fno = int(f["feeder_id"][-2:])
        bus = "A" if fno <= 3 else "B"
        y0, y1 = buses[bus]
        y = y1 - 14 - ((fno - 1) % 3) * 24
        sh.line([(200, y), (236.8, y)], LV_C, 1.2)
        sh.cb(240, y, tag(f), equip(f), LV_C)
        sh.line([(243.2, y), (300, y)], LV_C, 1.2)
        sh.arrow(300, y, 4, LV_C)
        fd = next(x for x in net.feeders if x["feeder_id"] == f["feeder_id"])
        sh.label(308, y + 3, f"Feeder {fno}: {fd['name']}", 6.0, weight="bold")
        sh.label(308, y - 3, f"To {f['feeder_id']} ({site['kv_lv']} kV)", 5.2)
    cap = eq.get(f"{zid}-CAP1")
    if cap and show_cap:
        cb = eq[f"{zid}-CAP1-CB"]
        y = 80
        sh.line([(200, y), (216.8, y)], LV_C, 1.2)
        sh.cb(220, y, tag(cb), equip(cb), LV_C)
        sh.line([(223.2, y), (232, y)], LV_C, 1.2)
        sh.capacitor(236, y, f"{tag(cap)} ({cap['rating']} MVAr)", equip(cap))
    st = eq.get(f"{zid}-STX")
    if st:   # off bus A, to the left, clear of the transformer LV connection
        sh.line([(186, 242), (200, 242)], LV_C, 0.8)
        sh.transformer(178, 242, tag(st) or "STX-1", f"{site['kv_lv']} kV/415 V", equip(st))
    sh.legend([("hv", f"{site['kv_hv']} kV subtransmission"), ("bus", f"{site['kv_lv']} kV busbar"), ("lv", f"{site['kv_lv']} kV feeder"),
               ("cb", "Circuit breaker"), ("qs", "Isolator"), ("tx", "Power transformer"), ("cap", "Capacitor bank"), ("nop", "Normally open")])
    sh.notes([f"Operating designations as per the switching register at revision {rev}.", "Equipment numbers are those of the asset register.",
              "Feeder details on the feeder single line diagrams.", "Not to scale.",
              "Legacy numbering (pre-2015)." if legacy else "Supersedes the pre-2015 drawing."])
    if paths:
        sh.save(*paths)
    return sh


def ts_sld(plant, site, rev, date, paths):
    net = plant.net
    eq = {e["equipment_id"]: e for e in plant.equipment if e["site_id"] == site["site_id"]}
    sid = site["site_id"]
    sh = Sheet(f"{_site_name(site).upper()} TRANSMISSION SUBSTATION 132/{site['kv_lv']} kV", f"DN-SLD-{sid}", rev, date,
               f"Single line diagram. {site['address']}.")
    lines = sorted([e for e in eq.values() if "-IN" in e["equipment_id"] and e["equipment_id"].endswith("-CB")], key=lambda e: e["equipment_id"])
    txs = sorted([e for e in eq.values() if e["eq_class"] == "TRANSFORMER"], key=lambda e: e["equipment_id"])
    for k, cb in enumerate(lines, 1):
        y = 230 - (k - 1) * 70
        qs = eq[f"{sid}-IN{k}-QS"]
        sh.label(14, y + 10, f"From bulk supply ({qs['line_id']})", 6.0, weight="bold")
        sh.line([(14, y), (62, y)], HV_C, 1.4)
        sh.isolator(70, y, qs["designation"], qs["equipment_id"], HV_C)
        sh.cb(88, y, cb["designation"], cb["equipment_id"], HV_C)
        sh.line([(74, y), (84.8, y)], HV_C, 1.4)
        sh.line([(91.2, y), (110, y)], HV_C, 1.4)
    sh.line([(110, 240), (110, 80)], HV_C, 2.4)
    sh.label(104, 246, "132 kV BUS", 5.8)
    for i, t in enumerate(txs):
        y = 220 - i * (130 / max(1, len(txs) - 1)) if len(txs) > 1 else 160
        hv, lv = eq[f"{t['equipment_id']}-HVCB"], eq[f"{t['equipment_id']}-LVCB"]
        sh.line([(110, y), (124.8, y)], HV_C, 1.2)
        sh.cb(128, y, hv["designation"], hv["equipment_id"], HV_C)
        sh.line([(131.2, y), (146, y)], HV_C, 1.2)
        sh.transformer(154, y, t["designation"], f"132/{site['kv_lv']} kV {t['rating']} MVA", t["equipment_id"])
        sh.line([(162, y), (176.8, y)], LV_C, 1.2)
        sh.cb(180, y, lv["designation"], lv["equipment_id"], LV_C)
        sh.line([(183.2, y), (200, y)], LV_C, 1.2)
    for b, (y0, y1) in {"A": (165, 245), "B": (70, 150)}.items():
        bus = eq[f"{sid}-BUS{b}"]
        sh.line([(200, y0), (200, y1)], BUS_C, 3.0)
        sh.label(195, y1 + 5, f"{site['kv_lv']} kV BUS {b}", 6.0, weight="bold")
        sh.block("BUS", bus["designation"], 198.5, y0, 3, y1 - y0, bus["equipment_id"])
    bs = eq[f"{sid}-BSCB"]
    sh.cb(200, 157.5, bs["designation"], bs["equipment_id"], BUS_C, vertical=True)
    outs = sorted([e for e in eq.values() if "-OUT" in e["equipment_id"] and e["eq_class"] == "CIRCUIT_BREAKER" and not e.get("parent_id")],
                  key=lambda e: e["equipment_id"])
    for i, o in enumerate(outs):
        y = 238 - i * (165 / max(1, len(outs) - 1)) if len(outs) > 1 else 200
        sh.line([(200, y), (236.8, y)], LV_C, 1.2)
        sh.cb(240, y, o["designation"], o["equipment_id"], LV_C)
        sh.line([(243.2, y), (296, y)], LV_C, 1.2)
        sh.arrow(296, y, 4, LV_C)
        zs = next(z for z in net.zones if z["zs_id"] == o["to_site"])
        sh.label(304, y + 3, f"To {zs['name'].replace(' zone substation', '')} ZS", 6.0, weight="bold")
        sh.label(304, y - 3, f"{o['line_id']} ({site['kv_lv']} kV)", 5.2)
    sh.legend([("hv", "132 kV"), ("bus", f"{site['kv_lv']} kV busbar"), ("lv", f"{site['kv_lv']} kV circuit"), ("cb", "Circuit breaker"), ("qs", "Isolator"),
               ("tx", "Power transformer")])
    sh.notes(["Operating designations as per the switching register.", "Not to scale."])
    sh.save(*paths)
    return sh


def feeder_trace(net):
    """Per feeder: the trunk nodes in order, the devices on each node, the spurs tapped from each trunk node."""
    spans_by_from = {}
    for s in net.spans:
        if s["role"] != "tie":
            spans_by_from.setdefault(s["from_node"], []).append(s)
    dev_at = {}
    for d in net.devices:
        dev_at.setdefault(d["node_id"], []).append(d)
    ds_at = {d["node_id"]: d for d in net.dss}
    out = {}
    for f in net.feeders:
        fid = f["feeder_id"]
        head = next(n for n in net.nodes if n["feeder_id"] == fid and n["kind"] == "zs_bus")
        trunk, cur = [], head["node_id"]
        while True:
            nxt = [s for s in spans_by_from.get(cur, []) if s["role"] == "trunk" and s["feeder_id"] == fid]
            if not nxt:
                break
            cur = nxt[0]["to_node"]
            trunk.append(cur)
        tset = set(trunk)
        spurs = []
        for i, node in enumerate(trunk):
            for s in spans_by_from.get(node, []):
                if s["role"] in ("spur", "swer") and s["feeder_id"] == fid:
                    stack, nodes = [s["to_node"]], []
                    while stack:   # every node of the spur and its sub-spurs
                        x = stack.pop()
                        nodes.append(x)
                        stack += [t["to_node"] for t in spans_by_from.get(x, []) if t["feeder_id"] == fid and t["to_node"] not in tset]
                    head_dev = [d for d in dev_at.get(s["to_node"], []) if d["type"] in ("FUSE", "SWER_ISOLATOR")]
                    spurs.append(dict(at=i, role=s["role"], spans=len(nodes), ds=[ds_at[x]["ds_id"] for x in nodes if x in ds_at],
                                      device=head_dev[0] if head_dev else None))
        out[fid] = dict(trunk=trunk, devices=[(i, d) for i, n in enumerate(trunk) for d in dev_at.get(n, [])],
                        trunk_ds=[(i, ds_at[n]["ds_id"]) for i, n in enumerate(trunk) if n in ds_at], spurs=spurs)
    return out


def feeder_sld(plant, feeder, trace, rev, date, paths=None, legacy=False, slips=None):
    """A feeder: the breaker, the trunk with its reclosers and switches in order, each fused spur with its size, the distribution
    substations per section, and the normally open point to the neighbouring feeder."""
    net = plant.net
    slips = slips or {}
    eq = {e["equipment_id"]: e for e in plant.equipment if e.get("feeder_id") == feeder["feeder_id"] and not e.get("parent_id")}
    zone = next(z for z in net.zones if z["zs_id"] == feeder["zs_id"])
    tag = lambda e: slips.get(e["equipment_id"]) or (((e.get("legacy_tag") or e["designation"]) if legacy else e["designation"]) or "")
    equip = lambda e: "" if legacy or e["equipment_id"] in slips else e["equipment_id"]
    sh = Sheet(f"FEEDER {feeder['feeder_id']} {feeder['name'].upper()} ({feeder['kv']} kV)", f"DN-SLD-{feeder['feeder_id']}", rev, date,
               f"HV feeder single line diagram from {zone['name']}.")
    n = max(1, len(trace["trunk"]))
    # schematic spacing: each trunk node takes a little room, each device or spur tap on it much more, so nothing collides
    per_node = {}
    for i, d in trace["devices"]:
        per_node[i] = per_node.get(i, 0) + 1
    has_tap = {sp["at"] for sp in trace["spurs"]}
    weights = [1 + 7 * per_node.get(i, 0) + 4 * (i in has_tap) for i in range(n)]
    cum, acc = [], 0
    for w_ in weights:
        acc += w_
        cum.append(acc)
    X = lambda i: 46 + 330 * cum[min(max(i, 0), n - 1)] / acc
    Y = 168
    sh.line([(26, 150), (26, 186)], BUS_C, 3.0)
    sh.label(14, 192, f"{zone['name'].replace(' zone substation', '')} ZS {feeder['kv']} kV bus", 5.8, weight="bold")
    sh.line([(26, Y), (X(n - 1), Y)], LV_C, 1.5)
    devs = sorted(trace["devices"], key=lambda t: t[0])
    drawn, seen = set(), {}
    for i, d in devs:
        e = eq.get(d["device_id"])
        if not e:
            continue
        k = seen.get(i, 0)   # a second device on the same pole is drawn beside the first
        seen[i] = k + 1
        x = 36 if d["type"] == "CB" else X(i) - 4.5 * (per_node.get(i, 1) - 1) + 9 * k
        if d["type"] == "CB":
            sh.cb(x, Y, tag(e), equip(e), LV_C)
        elif d["type"] == "RECLOSER":
            sh.recloser(x, Y, tag(e), equip(e), LV_C)
        elif d["type"] == "GAS_SWITCH":
            sh.isolator(x, Y, tag(e), equip(e), LV_C, kind="SW")
        elif d["type"] == "NOP":
            sh.isolator(x + 6, Y, tag(e), equip(e), LV_C, open_=True, kind="NOP")
            other = e.get("tie_to_feeder")
            sh.line([(x + 10, Y), (x + 30, Y)], INK, 0.9, "--")
            sh.arrow(x + 30, Y, 3.4, INK)
            if other:
                sh.label(x + 6, Y + 11, f"Normally open, to {other}", 5.0, ha="center")
        drawn.add(d["device_id"])
    for extra in slips.get("_phantom") or ():   # drawn but since removed
        i = int(n * extra["at"])
        sh.isolator(X(i), Y, extra["tag"], "", LV_C, kind="SW")
    # distribution substations along the trunk, counted per section between trunk devices
    marks = [0] + [i for i, d in devs if d["type"] in ("RECLOSER", "GAS_SWITCH")] + [n]
    for a, b in zip(marks, marks[1:]):
        k = [ds for i, ds in trace["trunk_ds"] if a <= i < b]
        if k:
            x = (X(a) + X(b)) / 2
            sh.ds(x, Y - 12, f"{len(k)} DS")
            sh.line([(x, Y), (x, Y - 9.5)], LV_C, 0.5)
            sh.block("DS", f"{len(k)} DS", x - 2, Y - 15, 18, 6, "", attrs=";".join(k))
    # spurs, alternating above and below the trunk
    for j, sp in enumerate(trace["spurs"]):
        x = X(sp["at"]) + (j % 3) * 1.2
        up = j % 2 == 0
        y1 = Y + (24 + (j % 4) * 9) * (1 if up else -1)
        sh.line([(x, Y), (x, y1)], LV_C, 0.8)
        d = sp["device"]
        if d and d["device_id"] in eq:
            e = eq[d["device_id"]]
            fy = Y + (9 if up else -9)
            if d["type"] == "FUSE":
                sh.fuse(x, fy, tag(e), equip(e))
            else:
                sh.isolator(x, fy, tag(e), equip(e), LV_C, vertical=True, kind="IS")
        sh.label(x + 1.5, y1 + (3 if up else -3), f"{'SWER ' if sp['role'] == 'swer' else ''}{sp['spans']} spans, {len(sp['ds'])} DS", 4.4)
    sh.legend([("lv", f"{feeder['kv']} kV feeder"), ("bus", f"{feeder['kv']} kV busbar"), ("cb", "Circuit breaker"), ("rc", "Recloser"),
               ("qs", "Gas switch (sectionaliser)"), ("fs", "Fuse"), ("ds", "Distribution substations"), ("nop", "Normally open tie")])
    sh.notes(["Spurs shown with their size; distribution substations counted per trunk section.",
              "Operating designations per the switching register.", "Not to scale.", "Legacy numbering (pre-2015)." if legacy else ""])
    if paths:
        sh.save(*paths)
    return sh


# ---------------------------------------------------------------------------------------------- P&IDs
def _dexpi(docno, rev, title, items, conns):
    """A DEXPI 1.3 style Proteus document: every item with its tag, class, label position (mm) and the connections between them."""
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<PlantModel xmlns="http://www.dexpi.org/2014/Proteus" SchemaVersion="4.1.1">',
           f'  <PlantInformation Application="Smart P&amp;ID export" ApplicationVersion="10.0" Date="{dt.date.today().isoformat()}" '
           f'Discipline="PID" Is3D="no" OriginatingSystem="Smart P&amp;ID" SchemaVersion="4.1.1" Units="mm">',
           '    <UnitsOfMeasure Distance="Millimetre"/>',
           '  </PlantInformation>',
           f'  <Drawing Name={quoteattr(docno)} Title={quoteattr(title)} Revision={quoteattr(rev)} Type="PID">',
           '    <Extent><Min X="0" Y="0"/><Max X="420" Y="297"/></Extent>',
           '  </Drawing>']
    for it in items:
        cls = it["cls"]
        tag_el = "ProcessInstrumentationFunction" if cls == "Instrument" else ("PipingComponent" if cls == "Valve" else "Equipment")
        out.append(f'  <{tag_el} ID={quoteattr(it["id"])} ComponentClass={quoteattr(it["dexpi"])} TagName={quoteattr(it["tag"])}>')
        out.append(f'    <Position><Location X="{it["x"]:.1f}" Y="{it["y"]:.1f}" Z="0"/></Position>')
        out.append('    <GenericAttributes Set="DexpiAttributes">')
        out.append(f'      <GenericAttribute Name="TagNameAssignmentClass" Value={quoteattr(it["tag"])} Format="string"/>')
        out.append(f'      <GenericAttribute Name="Description" Value={quoteattr(it["desc"])} Format="string"/>')
        if it.get("fn"):
            out.append(f'      <GenericAttribute Name="ProcessInstrumentationFunctionCategory" Value={quoteattr(it["fn"])} Format="string"/>')
        if it.get("signal"):
            out.append(f'      <GenericAttribute Name="SignalDestination" Value={quoteattr(it["signal"])} Format="string"/>')
        out.append('    </GenericAttributes>')
        out.append(f'  </{tag_el}>')
    out.append('  <PipingNetworkSystem ID="PNS-1">')
    for k, (a, b, kind) in enumerate(conns, 1):
        out.append(f'    <PipingNetworkSegment ID="SEG-{k}" ComponentClass={quoteattr(kind)}>')
        out.append(f'      <Connection FromID={quoteattr(a)} ToID={quoteattr(b)}/>')
        out.append('    </PipingNetworkSegment>')
    out.append('  </PipingNetworkSystem>')
    out.append('</PlantModel>')
    return "\n".join(out)


def _pid_sheet(docno, rev, date, title, subtitle, items, conns):
    sh = Sheet(title, docno, rev, date, subtitle)
    pos = {it["id"]: it for it in items}
    for a, b, kind in conns:
        p, q = pos[a], pos[b]
        sh.line([(p["x"], p["y"]), (q["x"], p["y"]), (q["x"], q["y"])], "#555" if kind != "Signal" else "#888", 0.9 if kind != "Signal" else 0.6,
                "-" if kind != "Signal" else ":")
    for it in items:
        x, y = it["x"], it["y"]
        if it["cls"] == "Instrument":
            sh.ax.add_patch(Circle((x, y), 5.2, facecolor="white", edgecolor=INK, lw=0.8))
            a, b = it["tag"].split("-")[0], it["tag"].split("-")[-1]
            sh.ax.text(x, y + 1.6, a, fontsize=5.0, ha="center", va="center")
            sh.ax.text(x, y - 1.8, b, fontsize=5.0, ha="center", va="center")
        elif it["cls"] == "Valve":
            sh.ax.add_patch(Polygon([(x - 3, y + 2), (x - 3, y - 2), (x + 3, y + 2), (x + 3, y - 2)], closed=True, fill=False, lw=0.8, color=INK))
            sh.label(x, y + 5, it["tag"], 4.6, ha="center")
        else:
            w, h = it.get("w", 30), it.get("h", 18)
            sh.ax.add_patch(FancyBboxPatch((x - w / 2, y - h / 2), w, h, boxstyle="round,pad=0.4,rounding_size=2.5", facecolor="white",
                                           edgecolor=INK, lw=1.0))
            sh.label(x, y + 2.5, it["tag"], 5.6, ha="center", weight="bold")
            for k, ln in enumerate(textwrap.wrap(it["desc"], 22)[:2]):
                sh.label(x, y - 2.5 - k * 3.4, ln, 4.4, ha="center")
        sh.block(it["cls"], it["tag"], x - 6, y - 6, 12, 12, "")
    return sh


def transformer_pid(plant, tx, date):
    """The cooling and oil system of one power transformer (asset-level P&ID). The design shows three fan groups; units with fans
    carry two, so the third is a drawing item with no equipment behind it."""
    site = next(s for s in plant.sites if s["site_id"] == tx["site_id"])
    n = tx["designation"][-1]
    p = f"{site['code']}-T{n}"
    onaf = "ONAF" in (tx.get("cooling") or "")
    has_dga = plant.get(f"{tx['equipment_id']}-DGA") is not None
    items = [dict(id="MT", tag=f"{p}-MT", cls="Equipment", dexpi="Transformer", desc="Main tank, core and windings", x=150, y=150, w=56, h=46),
             dict(id="CONS", tag=f"{p}-CONS", cls="Equipment", dexpi="Tank", desc="Conservator with air cell", x=150, y=238, w=60, h=16),
             dict(id="OLTC", tag=f"{p}-OLTC", cls="Equipment", dexpi="CustomEquipment", desc="On-load tap changer compartment", x=78, y=150, w=34, h=30),
             dict(id="RAD", tag=f"{p}-RAD", cls="Equipment", dexpi="HeatExchanger", desc="Radiator bank (8 radiators)", x=262, y=150, w=40, h=60),
             dict(id="BRTH", tag=f"{p}-BRTH", cls="Equipment", dexpi="Filter", desc="Silica gel breather", x=230, y=262, w=28, h=12),
             dict(id="BR", tag="BR-101", cls="Instrument", dexpi="ProcessInstrumentationFunction", fn="Gas and surge relay (Buchholz)",
                  desc="Buchholz relay", x=150, y=205, signal="Trip and alarm to protection"),
             dict(id="PRD", tag="PRD-101", cls="Valve", dexpi="SafetyValveOrFitting", desc="Pressure relief device", x=124, y=182),
             dict(id="LI", tag="LI-101", cls="Instrument", dexpi="ProcessInstrumentationFunction", fn="Level indication", desc="Conservator oil level", x=196, y=238),
             dict(id="TI1", tag="TI-101", cls="Instrument", dexpi="ProcessInstrumentationFunction", fn="Temperature indication",
                  desc="Top oil temperature", x=196, y=132, signal="SCADA top oil temperature"),
             dict(id="TI2", tag="TI-102", cls="Instrument", dexpi="ProcessInstrumentationFunction", fn="Temperature indication",
                  desc="Winding temperature (thermal image)", x=196, y=112, signal="SCADA winding temperature"),
             dict(id="PR", tag="PR-101", cls="Instrument", dexpi="ProcessInstrumentationFunction", fn="Oil surge relay", desc="Tap changer oil surge relay",
                  x=78, y=190),
             dict(id="V1", tag="V-101", cls="Valve", dexpi="ButterflyValve", desc="Radiator top isolating valve", x=226, y=170),
             dict(id="V2", tag="V-102", cls="Valve", dexpi="ButterflyValve", desc="Radiator bottom isolating valve", x=226, y=130),
             dict(id="V20", tag="V-120", cls="Valve", dexpi="GateValve", desc="Drain valve", x=150, y=112),
             dict(id="V21", tag="V-121", cls="Valve", dexpi="GlobeValve", desc="Oil sampling valve", x=118, y=112)]
    conns = [("MT", "BR", "Pipe"), ("BR", "CONS", "Pipe"), ("CONS", "BRTH", "Pipe"), ("MT", "V1", "Pipe"), ("V1", "RAD", "Pipe"), ("RAD", "V2", "Pipe"),
             ("V2", "MT", "Pipe"), ("MT", "PRD", "Pipe"), ("MT", "V20", "Pipe"), ("MT", "V21", "Pipe"), ("OLTC", "PR", "Pipe"), ("PR", "CONS", "Pipe"),
             ("CONS", "LI", "Signal"), ("MT", "TI1", "Signal"), ("MT", "TI2", "Signal")]
    if onaf:
        for k in (1, 2, 3):
            items.append(dict(id=f"FAN{k}", tag=f"FAN-10{k}", cls="Equipment", dexpi="Fan", desc=f"Cooling fan group {k}", x=320, y=100 + k * 30, w=26, h=14))
            conns.append(("RAD", f"FAN{k}", "Signal"))
    if has_dga:
        items += [dict(id="AT", tag="AT-101", cls="Instrument", dexpi="ProcessInstrumentationFunction", fn="Analysis (dissolved gas)",
                       desc="Online dissolved gas monitor", x=92, y=92, signal="SCADA hydrogen ppm"),
                  dict(id="V22", tag="V-122", cls="Valve", dexpi="BallValve", desc="Gas monitor supply valve", x=118, y=92)]
        conns += [("V21", "V22", "Pipe"), ("V22", "AT", "Pipe")]
    title = f"{_site_name(site).upper()} {tx['designation']} COOLING AND OIL SYSTEM"
    docno = f"DN-PID-{tx['equipment_id']}"
    return docno, title, items, conns


def site_pid(plant, site, date):
    """The zone substation's fire protection (deluge per transformer) and oil containment (site-level P&ID)."""
    txs = sorted([e for e in plant.equipment if e["site_id"] == site["site_id"] and e["eq_class"] == "TRANSFORMER"], key=lambda e: e["equipment_id"])
    c = site["code"]
    items = [dict(id="TK", tag=f"{c}-FW-TK01", cls="Equipment", dexpi="Tank", desc="Fire water tank 90 kL", x=60, y=210, w=40, h=30),
             dict(id="LT", tag="LT-001", cls="Instrument", dexpi="ProcessInstrumentationFunction", fn="Level transmitter", desc="Fire water tank level",
                  x=60, y=245, signal="SCADA tank level"),
             dict(id="P1", tag=f"{c}-FW-P01", cls="Equipment", dexpi="CentrifugalPump", desc="Fire pump, duty (electric)", x=118, y=226, w=28, h=14),
             dict(id="P2", tag=f"{c}-FW-P02", cls="Equipment", dexpi="CentrifugalPump", desc="Fire pump, standby (diesel)", x=118, y=196, w=28, h=14),
             dict(id="PS", tag="PS-001", cls="Instrument", dexpi="ProcessInstrumentationFunction", fn="Pressure switch", desc="Ring main pressure", x=160, y=244),
             dict(id="OS", tag=f"{c}-OS-01", cls="Equipment", dexpi="Separator", desc="Oil separator 30 kL", x=330, y=96, w=40, h=24),
             dict(id="LA", tag="LA-301", cls="Instrument", dexpi="ProcessInstrumentationFunction", fn="Level alarm", desc="Separator oil level alarm", x=330, y=128,
                  signal="SCADA separator alarm"),
             dict(id="V301", tag="V-301", cls="Valve", dexpi="GateValve", desc="Separator outlet valve (normally closed)", x=378, y=96)]
    conns = [("TK", "P1", "Pipe"), ("TK", "P2", "Pipe"), ("TK", "LT", "Signal"), ("P1", "PS", "Pipe"), ("P2", "PS", "Pipe"), ("OS", "V301", "Pipe"),
             ("OS", "LA", "Signal")]
    for k, t in enumerate(txs):
        n = t["designation"][-1]
        x = 210 + k * 80
        items += [dict(id=f"DV{n}", tag=f"DV-{n}01", cls="Valve", dexpi="DelugeValve", desc=f"Deluge valve, {t['designation']}", x=x, y=226),
                  dict(id=f"FS{n}", tag=f"FS-{n}01", cls="Instrument", dexpi="ProcessInstrumentationFunction", fn="Flow switch",
                       desc=f"Deluge flow, {t['designation']}", x=x + 18, y=244, signal="SCADA deluge operated"),
                  dict(id=f"BND{n}", tag=f"{c}-BUND-{t['designation']}", cls="Equipment", dexpi="Vessel", desc=f"Transformer bund, {t['designation']}",
                       x=x, y=170, w=44, h=26),
                  dict(id=f"OD{n}", tag=f"OD-{n}01", cls="Valve", dexpi="GateValve", desc=f"Bund drain valve, {t['designation']}", x=x, y=128)]
        conns += [("PS", f"DV{n}", "Pipe"), (f"DV{n}", f"FS{n}", "Signal"), (f"DV{n}", f"BND{n}", "Pipe"), (f"BND{n}", f"OD{n}", "Pipe"), (f"OD{n}", "OS", "Pipe")]
    title = f"{_site_name(site).upper()} ZONE SUBSTATION FIRE PROTECTION AND OIL CONTAINMENT"
    return f"DN-PID-{site['site_id']}-FIRE", title, items, conns


# ---------------------------------------------------------------------------------------------- IEC 61850 substation configuration
def scd(plant, site):
    eq = [e for e in plant.equipment if e["site_id"] == site["site_id"] and not e.get("parent_id") and e.get("bay") is not None]
    rel = {e["parent_id"]: e for e in plant.equipment if e["site_id"] == site["site_id"] and e["eq_class"] == "PROTECTION_RELAY"}
    typ = {"CIRCUIT_BREAKER": "CBR", "ISOLATOR": "DIS", "CAPACITOR_BANK": "CAP", "BUSBAR": "BBS", "STATION_TRANSFORMER": "AUX"}
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<SCL xmlns="http://www.iec.ch/61850/2003/SCL" version="2007" revision="B" release="4">',
           f'  <Header id={quoteattr(site["site_id"])} version="3" revision="C" toolID="Substation configuration tool" nameStructure="IEDName"/>',
           f'  <Substation name={quoteattr(site["code"])} desc={quoteattr(site["name"])}>']
    for kv in sorted({e.get("kv") for e in eq if e.get("kv") and e["kv"] >= 11}, reverse=True):
        out.append(f'    <VoltageLevel name="{kv}kV"><Voltage unit="V" multiplier="k">{kv}</Voltage>')
        bays = {}
        for e in eq:
            if e.get("kv") == kv:
                bays.setdefault(e["bay"], []).append(e)
        for bay, items in sorted(bays.items()):
            out.append(f'      <Bay name={quoteattr(bay)}>')
            for e in items:
                if e["eq_class"] == "TRANSFORMER":
                    out.append(f'        <PowerTransformer name={quoteattr(e["designation"])} type="PTR" desc={quoteattr(e["description"])}/>')
                    continue
                out.append(f'        <ConductingEquipment name={quoteattr(e["designation"] or e["equipment_id"])} type={quoteattr(typ.get(e["eq_class"], "GEN"))} '
                           f'desc={quoteattr(e["description"])}>')
                r = rel.get(e["equipment_id"])
                if r:
                    ied = f"{site['code']}{bay}{'REL'}"
                    out.append(f'          <LNode iedName={quoteattr(ied)} ldInst="PROT" lnClass="PTOC" lnInst="1"/>')
                    out.append(f'          <LNode iedName={quoteattr(ied)} ldInst="CTRL" lnClass="XCBR" lnInst="1"/>')
                out.append('        </ConductingEquipment>')
            out.append('      </Bay>')
        out.append('    </VoltageLevel>')
    out.append('  </Substation>')
    out.append('  <Communication><SubNetwork name="StationBus" type="8-MMS">')
    for parent_id, r in sorted(rel.items()):
        p = plant.get(parent_id)
        if p and p.get("bay") is not None:
            out.append(f'    <ConnectedAP iedName={quoteattr(site["code"] + p["bay"] + "REL")} apName="S1"><Address><P type="IP">10.{sum(map(ord, site["code"])) % 200}.1.{len(out) % 250}</P></Address></ConnectedAP>')
    out.append('  </SubNetwork></Communication>')
    for parent_id, r in sorted(rel.items()):
        p = plant.get(parent_id)
        if p and p.get("bay") is not None:
            out.append(f'  <IED name={quoteattr(site["code"] + p["bay"] + "REL")} manufacturer={quoteattr(r["manufacturer"])} type={quoteattr(r["model"])} '
                       f'desc={quoteattr("Protection relay, " + (p["designation"] or p["equipment_id"]))}/>')
    out.append('</SCL>')
    return "\n".join(out)


# ---------------------------------------------------------------------------------------------- text documents
def text_pdf(path, docno, rev, date, title, sections):
    """An A4 text document: title block, then each section's heading and paragraphs, over as many pages as it needs."""
    from matplotlib.backends.backend_pdf import PdfPages
    _mk(path)
    lines = []
    for head, paras in sections:
        lines.append(("h", head))
        for p in paras:
            if isinstance(p, (list, tuple)):
                lines.append(("t", p))
            else:
                for w in textwrap.wrap(p, 98):
                    lines.append(("p", w))
                lines.append(("gap", ""))
    with PdfPages(path) as pdf:
        page, i = 0, 0
        while i < len(lines) or page == 0:
            page += 1
            fig = plt.figure(figsize=(8.27, 11.69))
            ax = fig.add_axes([0, 0, 1, 1])
            ax.set_xlim(0, 210)
            ax.set_ylim(0, 297)
            ax.axis("off")
            ax.text(16, 282, OWNER, fontsize=8, weight="bold", color="#333")
            ax.text(194, 282, f"{docno}  Rev {rev}", fontsize=7, ha="right", color="#333")
            ax.plot([16, 194], [278, 278], lw=0.6, color="#333")
            y = 268
            if page == 1:
                ax.text(16, y, title, fontsize=14, weight="bold")
                ax.text(16, y - 8, f"Document number {docno}, revision {rev}, issued {date}.", fontsize=7.5, color="#333")
                y -= 20
            while i < len(lines) and y > 24:
                kind, txt = lines[i]
                if kind == "h":
                    y -= 3
                    ax.text(16, y, txt, fontsize=10, weight="bold")
                    y -= 7
                elif kind == "p":
                    ax.text(16, y, txt, fontsize=8)
                    y -= 4.6
                elif kind == "t":
                    ax.text(20, y, "   ".join(str(c) for c in txt), fontsize=7.4, family="DejaVu Sans Mono")
                    y -= 4.4
                else:
                    y -= 2.4
                i += 1
            ax.text(105, 12, f"Page {page}", fontsize=7, ha="center", color="#555")
            pdf.savefig(fig)
            plt.close(fig)
            if page > 8:
                break


STANDARDS = [
    ("DN-STD-0301", "Switching on 33 kV, 22 kV and 11 kV networks", "Operations", [
        ("Purpose", ["Sets the rules for planning and carrying out switching on the subtransmission and distribution network, so every switching "
                     "operation is planned, checked and recorded, and plant is made safe before work."]),
        ("Rules", ["All 33 kV switching is directed by the control room. Switching sheets are prepared from the current single line diagram and the "
                   "network model, and checked by a second authorised person.",
                   "Before work, the plant is isolated at every source, proved de-energised at the point of work, and earthed per DN-ENG-0022.",
                   "Where the drawing and the field disagree, work stops until the record is confirmed."]),
        ("Records", ["Each switching sheet records the operating designations used, the times, and the switching operator. Changes to the network "
                     "are reported so the drawing and the model are updated."])]),
    ("DN-HSE-0011", "Minimum approach distances to live parts", "Safety", [
        ("Purpose", ["Defines the minimum distances people, plant and tools keep from exposed live parts."]),
        ("Distances", [("Voltage", "Authorised person", "Instructed person"), ("11 kV and 22 kV", "0.7 m", "1.0 m"), ("33 kV", "0.8 m", "1.2 m"),
                       ("66 kV", "1.0 m", "1.5 m"), ("132 kV", "1.2 m", "3.0 m"),
                       "Vegetation work near live conductors follows the clearance zone of DN-ENV-0033; a minimum of 3.0 m applies to unauthorised persons."])]),
    ("DN-ENG-0022", "Earthing of isolated plant for work", "Engineering", [
        ("Purpose", ["Sets the approved earthing methods so isolated plant cannot be re-energised or carry induced voltage while it is worked on."]),
        ("Requirements", ["Use the approved portable earthing kit rated for the fault level at the point of work (see the power system study).",
                          "Apply earths on all sides of the work, as close to the work as practicable. Induced voltage from parallel circuits is a known "
                          "hazard on long rural feeders: earth at both ends of the work area."])]),
    ("DN-ENV-0033", "Environmental checks before site and vegetation work", "Environment", [
        ("Purpose", ["Makes sure heritage items, threatened species, watercourses and neighbours are protected during site works and vegetation clearing."]),
        ("Checks", ["Check the site's environmental constraints (heritage, biodiversity, watercourse buffers of 100 m) before mobilising.",
                    "In bush fire prone land, confirm the fire danger rating and any total fire ban before hot works.",
                    "Notify residential neighbours within 100 m before night works."])]),
    ("DN-OPS-5678", "Recloser replacement procedure", "Operations", [
        ("Purpose", ["The steps to replace a pole-mounted recloser safely and return the feeder to service."]),
        ("Procedure", ["1. Plan the outage window and customer notices four business days ahead.",
                       "2. Prepare the switching sheet from the current feeder single line diagram; confirm the designation in the field matches the drawing.",
                       "3. Isolate both sides, prove de-energised, earth per DN-ENG-0022, and verify isolation with a second authorised person.",
                       "4. Replace the recloser and controller; torque connections to the manufacturer's values and check with a thermal camera after load is restored.",
                       "5. Load and test the protection settings from the settings database; record the new serial numbers in the asset register."]),
        ("Background", ["Revised after incident SR-2022-0134 (arc flash during a recloser replacement): the switching sequence is now verified by a "
                        "second person before any contact with the plant."])]),
    ("DN-ENG-0610", "Capacitor bank switching", "Engineering", [
        ("Purpose", ["Limits the voltage transients caused when a zone substation capacitor bank is switched."]),
        ("Rules", ["Check bus voltage before switching; energise in stages where the study shows a rise above 3 percent.",
                   "Do not switch the capacitor bank within 5 minutes of a transformer tap change."]),
        ("Background", ["Three voltage transient events on a 22 kV feeder (2019, 2021, 2024) were traced to the closing sequence; staged energisation "
                        "was introduced with the 2024 control upgrade."])]),
    ("DN-STD-0410", "Power transformer condition assessment", "Engineering", [
        ("Purpose", ["Sets how transformer condition is assessed from oil analysis, online monitoring and inspection."]),
        ("Dissolved gas limits", [("Gas", "Normal (ppm)", "Caution (ppm)", "Action"), ("Hydrogen", "< 100", "100 to 700", "Resample in 3 months"),
                                  ("Methane", "< 120", "120 to 400", "Investigate"), ("Acetylene", "< 1", "1 to 9", "Investigate urgently"),
                                  "A hydrogen rise of more than 30 ppm in 90 days triggers a resample and a partial discharge investigation."])]),
    ("DN-STD-0520", "Thermography severity criteria", "Engineering", [
        ("Purpose", ["Sets how thermal survey findings are ranked and acted on."]),
        ("Priorities", [("Rise above reference", "Priority", "Action"), ("Over 40 deg C", "1", "Repair immediately"), ("20 to 40 deg C", "2", "Repair at the next opportunity"),
                        ("10 to 20 deg C", "3", "Monitor, repair when convenient"), ("Under 10 deg C", "4", "Monitor at the next survey")])]),
]


def _datasheets(plant):
    models = {}
    for e in plant.equipment:
        if not e.get("parent_id") and e["eq_class"] in ("TRANSFORMER", "CIRCUIT_BREAKER", "RECLOSER", "GAS_SWITCH", "CAPACITOR_BANK") and e.get("model"):
            key = e["model"].split(" ")[0] + " " + e["model"].split(" ")[1] if e["eq_class"] != "TRANSFORMER" else e["model"].rsplit(" ", 2)[0]
            models.setdefault(key, e)
    return models


# ---------------------------------------------------------------------------------------------- write everything
def write_all(plant, root, stamp, end, extras, truth):
    """Every document; returns counts and the register rows."""
    reg = []
    net = plant.net
    edms = os.path.join(root, "edms")

    def add(docno, rev, title, dtype, discipline, status, issued, floc, file, fmt, preview="", cad="", links=None):
        reg.append([docno, rev, title, dtype, discipline, status, issued, floc or "", file, fmt, "ProjectWise", preview, cad])
        for eid in links or ():
            truth.append(dict(source="document", record=f"{docno}/{rev}", equipment_id=eid))

    def cad_csv(path, sh, docno, rev):
        _mk(path)
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["document", "revision", "sheet", "block", "tag", "equipment_number", "x_mm", "y_mm", "width_mm", "height_mm", "attributes"])
            for b in sh.blocks:
                w.writerow([docno, rev, 1, b["block"], b["tag"], b["equip"], b["x"], b["y"], b["w"], b["h"], b["attrs"]])

    counts = dict(sld=0, sld_superseded=0, pid=0, scd=0, text=0)
    # zone substation SLDs: current revision C, and for some sites the superseded pre-2015 revision B
    for s in plant.sites:
        r = rng_for(plant.seed, "sld", s["site_id"])
        date = (end - dt.timedelta(days=r.randint(60, 900))).isoformat()
        docno = f"DN-SLD-{s['site_id']}"
        base = os.path.join(edms, "sld", f"{docno}_rev_C")
        if s["kind"] == "zone_substation":
            sh = zone_sld(plant, s, "C", date, paths=(base + ".pdf", base + ".png"))
        else:
            sh = ts_sld(plant, s, "C", date, (base + ".pdf", base + ".png"))
        cad_csv(base + "_cad.csv", sh, docno, "C")
        floc = s["site_id"] if r.random() > 0.08 else ""
        add(docno, "C", f"{s['name']} single line diagram", "SLD", "Electrical", "Current", date, floc, f"edms/sld/{docno}_rev_C.pdf", "PDF",
            f"edms/sld/{docno}_rev_C.png", f"edms/sld/{docno}_rev_C_cad.csv", [s["site_id"]])
        counts["sld"] += 1
        if s["kind"] == "zone_substation" and (r.random() < 0.55 or s["site_id"] == "ZS-KNV"):
            old = os.path.join(edms, "sld", f"{docno}_rev_B.pdf")
            cap = plant.get(f"{s['site_id']}-CAP1")
            zone_sld(plant, s, "B", f"{2013 + r.randint(0, 1)}-0{r.randint(1, 9)}-1{r.randint(0, 9)}", legacy=True,
                     show_cap=bool(cap and cap["year"] < 2014), paths=(old, None))
            add(docno, "B", f"{s['name']} single line diagram", "SLD", "Electrical", "Superseded", f"{2013 + r.randint(0, 1)}-06-30", floc,
                f"edms/sld/{docno}_rev_B.pdf", "PDF", links=[s["site_id"]])
            counts["sld_superseded"] += 1
    # feeder SLDs, with a few realistic gaps on some current drawings
    trace = feeder_trace(net)
    for f in net.feeders:
        r = rng_for(plant.seed, "sld_feeder", f["feeder_id"])
        rev = r.choice(["B", "C", "C", "D"])
        date = (end - dt.timedelta(days=r.randint(90, 1500))).isoformat()
        docno = f"DN-SLD-{f['feeder_id']}"
        base = os.path.join(edms, "sld", f"{docno}_rev_{rev}")
        slips = {}
        devs = [d for _, d in trace[f["feeder_id"]]["devices"] if d["type"] == "GAS_SWITCH"]
        if devs and r.random() < 0.15 and f["zs_id"] != "ZS-KNV":
            d = r.choice(devs)
            e = plant.get(d["device_id"])
            slips[d["device_id"]] = e["designation"][:-2] + str(r.randint(10, 19))   # a drafting slip in the tag
        if r.random() < 0.10 and f["zs_id"] != "ZS-KNV":
            slips["_phantom"] = [dict(tag=f"SW-{int(f['feeder_id'][-2:])}{r.randint(20, 29)}", at=r.uniform(0.3, 0.8))]   # drawn but since removed
        sh = feeder_sld(plant, f, trace[f["feeder_id"]], rev, date, paths=(base + ".pdf", base + ".png"), slips=slips)
        cad_csv(base + "_cad.csv", sh, docno, rev)
        floc = f["feeder_id"] if r.random() > 0.08 else ""
        add(docno, rev, f"Feeder {f['feeder_id']} {f['name']} single line diagram", "SLD", "Electrical", "Current", date, floc,
            f"edms/sld/{docno}_rev_{rev}.pdf", "PDF", f"edms/sld/{docno}_rev_{rev}.png", f"edms/sld/{docno}_rev_{rev}_cad.csv", [f["feeder_id"]])
        counts["sld"] += 1
        if rev in ("C", "D") and r.random() < 0.3:
            prev = chr(ord(rev) - 1)
            old = os.path.join(edms, "sld", f"{docno}_rev_{prev}.pdf")
            feeder_sld(plant, f, trace[f["feeder_id"]], prev, f"{2012 + r.randint(0, 2)}-0{r.randint(1, 9)}-2{r.randint(0, 8)}", paths=(old, None), legacy=True)
            add(docno, prev, f"Feeder {f['feeder_id']} {f['name']} single line diagram", "SLD", "Electrical", "Superseded", f"{2012 + r.randint(0, 2)}-09-30",
                floc, f"edms/sld/{docno}_rev_{prev}.pdf", "PDF", links=[f["feeder_id"]])
            counts["sld_superseded"] += 1
    # P&IDs: every power transformer's cooling and oil system, and every zone substation's fire protection and oil containment
    for e in [x for x in plant.equipment if x["eq_class"] == "TRANSFORMER"]:
        date = (end - dt.timedelta(days=rng_for(plant.seed, "pid", e["equipment_id"]).randint(120, 2500))).isoformat()
        docno, title, items, conns = transformer_pid(plant, e, date)
        base = os.path.join(edms, "pid", f"{docno}_rev_B")
        _mk(base + ".xml")
        with open(base + ".xml", "w") as fh:
            fh.write(_dexpi(docno, "B", title, items, conns))
        _pid_sheet(docno, "B", date, title, f"Asset-level P&ID. {e['description']}.", items, conns).save(base + ".pdf", base + ".png")
        add(docno, "B", title.title(), "PID", "Mechanical", "Current", date, e["floc"], f"edms/pid/{docno}_rev_B.xml", "DEXPI XML",
            f"edms/pid/{docno}_rev_B.png", "", [e["equipment_id"]])
        add(docno, "B", title.title(), "PID", "Mechanical", "Current", date, e["floc"], f"edms/pid/{docno}_rev_B.pdf", "PDF", f"edms/pid/{docno}_rev_B.png")
        counts["pid"] += 1
    for s in [x for x in plant.sites if x["kind"] == "zone_substation"]:
        date = (end - dt.timedelta(days=rng_for(plant.seed, "pid_site", s["site_id"]).randint(200, 3000))).isoformat()
        docno, title, items, conns = site_pid(plant, s, date)
        base = os.path.join(edms, "pid", f"{docno}_rev_A")
        with open(base + ".xml", "w") as fh:
            fh.write(_dexpi(docno, "A", title, items, conns))
        _pid_sheet(docno, "A", date, title, f"Site-level P&ID. {s['address']}.", items, conns).save(base + ".pdf", base + ".png")
        add(docno, "A", title.title(), "PID", "Mechanical", "Current", date, s["site_id"], f"edms/pid/{docno}_rev_A.xml", "DEXPI XML",
            f"edms/pid/{docno}_rev_A.png", "", [s["site_id"]])
        add(docno, "A", title.title(), "PID", "Mechanical", "Current", date, s["site_id"], f"edms/pid/{docno}_rev_A.pdf", "PDF", f"edms/pid/{docno}_rev_A.png")
        counts["pid"] += 1
        # IEC 61850 substation configuration, exported by the substation automation tool
        p = os.path.join(root, "substation_automation", f"{s['site_id']}.scd")
        _mk(p)
        with open(p, "w") as fh:
            fh.write(scd(plant, s))
        counts["scd"] += 1
    # standards and procedures
    for docno, title, disc, sections in STANDARDS:
        text_pdf(os.path.join(edms, "standards", f"{docno}.pdf"), docno, "3", "2025-02-14", title, sections)
        add(docno, "3", title, "STANDARD", disc, "Current", "2025-02-14", "", f"edms/standards/{docno}.pdf", "PDF")
        counts["text"] += 1
    # equipment datasheets, one per model family
    for key, e in _datasheets(plant).items():
        docno = "DN-DS-" + "".join(ch for ch in key.upper() if ch.isalnum())[:18]
        rows = [(n.replace("_", " ").title(), v) for n, v in plant.characteristics(e) if n not in ("SERIAL_NUMBER", "CRITICALITY")]
        text_pdf(os.path.join(edms, "datasheets", f"{docno}.pdf"), docno, "1", "2024-08-01", f"Equipment datasheet: {key}",
                 [("Description", [f"{key}: {e['description'].split(',')[0]}. Manufacturer {e['manufacturer']}."]),
                  ("Ratings", [("Characteristic", "Value")] + rows),
                  ("Maintenance", ["Maintain per the maintenance plan for its class. Use the manufacturer's torque values for connections and check "
                                   "connections with a thermal camera after load is restored."])])
        add(docno, "1", f"Equipment datasheet: {key}", "DATASHEET", "Electrical", "Current", "2024-08-01", "", f"edms/datasheets/{docno}.pdf", "PDF")
        counts["text"] += 1
    # safety lesson bulletins
    for row in extras["lessons"]:
        no, title, summary, cls, job, controls, std, issued = row
        text_pdf(os.path.join(edms, "lessons", f"{no}.pdf"), no, "1", issued, f"Safety lesson {no}: {title}",
                 [("What happened", [summary]), ("Controls", [controls]), ("Applies to", [f"{job}; equipment class {cls.replace('_', ' ').lower()}; see {std}."])])
        add(no, "1", f"Safety lesson: {title}", "LESSON", "Safety", "Current", issued, "", f"edms/lessons/{no}.pdf", "PDF")
        counts["text"] += 1
    # thermal survey reports, one per survey
    by_survey = {}
    for fnd in extras["findings"]:
        by_survey.setdefault(fnd["survey_id"], []).append(fnd)
    for sid, fs in by_survey.items():
        s = fs[0]["site"]
        when = fs[0]["when"].isoformat()
        docno = f"DN-THM-{sid}"
        text_pdf(os.path.join(edms, "surveys", f"{docno}.pdf"), docno, "1", when, f"Thermal survey report: {s['name']} ({when[:4]})",
                 [("Scope", [f"Infrared survey of the {s['name']} yard and the reclosers on its feeders, under load, per DN-STD-0520."]),
                  ("Findings", [("Image", "Component", "Max", "Rise", "Priority")] +
                   [(fnd["ir_file"].split("/")[-1], fnd["text"][:34], f"{fnd['max_c']} C", f"{fnd['delta_c']} C", fnd["severity"][-1]) for fnd in fs]),
                  ("Recommendations", [f"{fnd['text']}: {fnd['action'].lower()}." for fnd in fs if fnd["severity"] in ("Priority 1", "Priority 2")]
                   or ["No finding needs repair before the next survey."])])
        add(docno, "1", f"Thermal survey report {s['name']} {when[:4]}", "SURVEY_REPORT", "Engineering", "Current", when, s["site_id"] if rng_for(plant.seed, "thmfloc", sid).random() > 0.15 else "",
            f"edms/surveys/{docno}.pdf", "PDF", links=[fnd["equipment"]["equipment_id"] for fnd in fs])
        counts["text"] += 1
    # power system study reports, one per zone substation
    by_study = {}
    for x in extras["studies"]:
        by_study.setdefault(x["study_id"], []).append(x)
    for sid, xs in by_study.items():
        s = xs[0]["site"]
        docno = f"DN-PSS-{sid}"
        text_pdf(os.path.join(edms, "studies", f"{docno}.pdf"), docno, "1", f"{xs[0]['year']}-05-30", f"Fault level and voltage study: {s['name']}",
                 [("Scope", [f"Fault levels, voltage and transformer loading at {s['name']}, studied in DIgSILENT PowerFactory for system normal, "
                             "one transformer out, and capacitor bank switching."]),
                  ("Results", [("Bus", "Scenario", "3ph kA", "Rating", "Rise %", "Load %")] +
                   [(x["bus_text"], x["scenario"][:24], x["f3"], x["rating"], x["rise"], x["loading"]) for x in xs]),
                  ("Conclusions", sorted({x["finding"] for x in xs}))])
        add(docno, "1", f"Fault level and voltage study {s['name']}", "STUDY_REPORT", "Planning", "Current", f"{xs[0]['year']}-05-30", s["site_id"],
            f"edms/studies/{docno}.pdf", "PDF", links=[s["site_id"]])
        counts["text"] += 1
    path = os.path.join(edms, f"register_{stamp}.csv")
    _mk(path)
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["document_number", "revision", "title", "document_type", "discipline", "status", "issued_on", "functional_location", "file",
                    "format", "source_system", "rendition", "cad_extract"])
        w.writerows(reg)
    counts["register_rows"] = len(reg)
    return counts

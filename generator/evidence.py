"""Field evidence: the pictures a distributor holds of its sites and plant, in the shape of the systems they come from.

- inspection/thermography/<survey>/IR_nnnn.jpg and DC_nnnn.jpg  the thermal camera's infrared image and the visible photo taken with it,
  one pair per finding of the survey register (surveys_<stamp>.csv): the infrared picture in the camera's iron palette, with its
  temperature scale, the spot measurement on the hot component, emissivity and the time it was taken (a thermal camera export)
- inspection/site_photos/<site>/<yyyymmdd>_<nn>.jpg              site inspection photos from the field inspection app: the yard from
  the street, a wide shot inside it, and the main plant close up
- drone/<site>/<survey>/oblique_0001.jpg, ortho_0001.jpg        the drone survey of each site: an oblique view and a top-down mosaic
- inspection/media_register_<stamp>.csv                         the register of every picture: what it shows, where and when, which
  system it came from, and the site and asset as the person or system that took it wrote them (free text, which the fusion links)

The pictures start from the image library in generator/media (rendered from the 3D site view in photo mode by
tools/render_evidence.mjs; manifest.json says where each piece of plant sits in each picture). Indoor switchgear has no 3D model,
so its pictures are drawn here. The infrared images are made from the visible picture: its brightness gives the scene's own small
temperature differences (sky cold, sunlit metal warm), and the finding's hot spot is placed on the component at the finding's
measured temperature. Every draw is seeded by the record, so a rebuild is identical. Needs Pillow, NumPy and Matplotlib (the
serverless environment has them).
"""
import csv
import datetime as dt
import json
import os
import re
import zlib

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from network import rng_for

IR_SIZE = (640, 480)      # a 640 x 480 thermal camera
VIS_SIZE = (1024, 768)    # the visible camera beside it
INDOOR = ("LVCB", "BSCB", "CAP1-CB")   # equipment id endings of breakers in the switchroom (feeder breakers: -CB01)


def _font(size, bold=False):
    for p in (["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/Library/Fonts/Arial Bold.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"]
              if bold else ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/Library/Fonts/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf"]):
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    try:
        import matplotlib
        return ImageFont.truetype(os.path.join(matplotlib.get_data_path(), "fonts", "ttf", "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"), size)
    except Exception:
        return ImageFont.load_default()


def _iron():
    """The thermal camera's iron palette (256 colours), from Matplotlib's inferno."""
    from matplotlib import colormaps
    return (np.array([colormaps["inferno"](i / 255.0)[:3] for i in range(256)]) * 255).astype(np.uint8)


# ---------------------------------------------------------------------------------------------- the image library
class Library:
    def __init__(self, media_dir):
        self.dir = media_dir
        m = os.path.join(media_dir or "", "manifest.json")
        self.shots = json.load(open(m))["shots"] if media_dir and os.path.exists(m) else []

    def find(self, **want):
        return [s for s in self.shots if all(s.get(k) == v for k, v in want.items()) and os.path.exists(os.path.join(self.dir, s["file"]))]

    def image(self, shot):
        return Image.open(os.path.join(self.dir, shot["file"])).convert("RGB")


def _switchboard(designations, target, seed):
    """Indoor metal-clad switchgear: a row of panels, each with its designation plate. Returns the picture and the target panel's
    cable compartment (where a hot cable termination shows), in picture coordinates."""
    r = rng_for(seed, "switchboard", target)
    w, hgt = 1280, 800
    im = Image.new("RGB", (w, hgt), (206, 204, 198))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 600, w, hgt], fill=(150, 148, 142))   # floor
    for x in range(0, w, 80):
        d.line([(x, 600), (x - 120, hgt)], fill=(138, 136, 130), width=2)
    n = max(5, min(9, len(designations)))
    pw, x0, top = 132, (w - 132 * n) // 2, 120
    box = None
    for i in range(n):
        x = x0 + i * pw
        g = 120 + r.randint(-6, 6)
        d.rectangle([x, top, x + pw - 4, 600], fill=(g, g + 6, g + 4), outline=(60, 62, 60), width=2)
        d.rectangle([x + 14, top + 20, x + pw - 18, top + 150], fill=(g - 18, g - 12, g - 14), outline=(50, 52, 50))   # relay door
        for k in range(3):
            d.ellipse([x + 24 + k * 26, top + 168, x + 38 + k * 26, top + 182], fill=[(200, 40, 30), (40, 160, 70), (230, 180, 40)][k])
        d.rectangle([x + 30, top + 200, x + pw - 34, top + 236], fill=(232, 232, 226), outline=(40, 40, 40))   # designation plate
        label = designations[i] if i < len(designations) else ""
        d.text((x + 36, top + 208), label, fill=(20, 20, 20), font=_font(18, True))
        d.rectangle([x + 40, top + 262, x + pw - 44, top + 330], fill=(70, 74, 72), outline=(30, 30, 30))   # breaker truck window
        d.rectangle([x + 16, top + 360, x + pw - 20, 590], fill=(g - 8, g - 2, g - 4), outline=(50, 52, 50))   # cable compartment
        d.rectangle([x + pw - 34, top + 420, x + pw - 26, top + 470], fill=(40, 40, 40))   # handle
        if label == target:
            box = [x + 16, top + 360, x + pw - 20, 590]
    return im, box


# ---------------------------------------------------------------------------------------------- the infrared image
def _thermal(base, spot, f, seed, iron):
    """The infrared picture of a finding: base is the visible picture (cropped to 4:3), spot is (x, y, radius) of the hot component on
    it. Returns the camera's image with its scale, spot and header."""
    r = rng_for(seed, "ir", f["survey_id"], f["n"])
    small = base.resize(IR_SIZE)
    lum = np.asarray(small.convert("L").filter(ImageFilter.GaussianBlur(2.2)), dtype=np.float32) / 255.0
    rgb = np.asarray(small, dtype=np.float32) / 255.0
    sat = rgb.max(axis=2) - rgb.min(axis=2)
    h, w = lum.shape
    ys = np.arange(h)[:, None] / h
    sky = ((lum > 0.72) & (sat < 0.09) & (ys < 0.62)).astype(np.float32)
    sky = np.asarray(Image.fromarray((sky * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(4)), dtype=np.float32) / 255.0
    amb = f["ambient_c"]
    temp = amb + (lum - 0.45) * 7.0 + (1 - sky) * 2.0 - sky * 11.0          # the scene: sunlit metal a few degrees warm, the sky cold
    sx, sy, sr = spot[0] * IR_SIZE[0], spot[1] * IR_SIZE[1], max(6.0, spot[2] * IR_SIZE[0])
    yy, xx = np.mgrid[0:h, 0:w]
    d2 = (xx - sx) ** 2 + (yy - sy) ** 2
    here = float(temp[int(min(h - 1, max(0, sy))), int(min(w - 1, max(0, sx)))])
    rise = f["max_c"] - here
    temp += rise * np.exp(-d2 / (2 * (sr * 0.55) ** 2)) + rise * 0.18 * np.exp(-d2 / (2 * (sr * 2.4) ** 2))   # the joint and the heat it spreads
    temp += np.asarray(Image.fromarray(np.uint8(np.clip(np.random.default_rng(zlib.crc32(f"{f['survey_id']}{f['n']}".encode())).normal(128, 10, (h, w)), 0, 255)))
                       .filter(ImageFilter.GaussianBlur(1)), dtype=np.float32) / 255.0 * 0.6 - 0.3   # sensor noise
    lo, hi = float(np.percentile(temp, 1)), float(temp.max())
    lo = min(lo, amb - 4)
    idx = np.clip((temp - lo) / max(1e-3, hi - lo) * 255, 0, 255).astype(np.uint8)
    im = Image.fromarray(iron[idx])
    d = ImageDraw.Draw(im)
    # the scale bar down the right, with its top and bottom temperatures
    bar = np.linspace(255, 0, 300).astype(np.uint8)[:, None].repeat(14, axis=1)
    im.paste(Image.fromarray(iron[bar]), (w - 34, 90))
    fs = _font(15, True)
    d.text((w - 70, 66), f"{hi:.1f}", fill=(255, 255, 255), font=fs, stroke_width=2, stroke_fill=(0, 0, 0))
    d.text((w - 70, 394), f"{lo:.1f}", fill=(255, 255, 255), font=fs, stroke_width=2, stroke_fill=(0, 0, 0))
    d.text((w - 46, 412), "°C", fill=(255, 255, 255), font=_font(13), stroke_width=2, stroke_fill=(0, 0, 0))
    # the spot measurement on the hot component, and a reference spot on a like component
    # the reference spot on a like component (another phase), far enough from the hot one to read, on the side with room
    side = -1 if sx > w * 0.6 else 1 if sx < w * 0.4 else r.choice([-1, 1])
    ref = (sx + side * max(80.0, sr * 5), sy + r.uniform(-12, 12))
    for (px, py, lab, val) in [(sx, sy, "Sp1", f["max_c"]), (*ref, "Sp2", f["ref_c"])]:
        px, py = min(w - 60, max(20, px)), min(h - 30, max(40, py))
        d.line([(px - 11, py), (px - 4, py)], fill=(255, 255, 255), width=2); d.line([(px + 4, py), (px + 11, py)], fill=(255, 255, 255), width=2)
        d.line([(px, py - 11), (px, py - 4)], fill=(255, 255, 255), width=2); d.line([(px, py + 4), (px, py + 11)], fill=(255, 255, 255), width=2)
        d.text((px + 13, py - 18), lab, fill=(255, 255, 255), font=_font(13, True), stroke_width=2, stroke_fill=(0, 0, 0))
    d.rectangle([0, 0, w, 52], fill=(0, 0, 0))
    d.text((10, 6), f"Sp1 {f['max_c']:.1f} °C    Sp2 {f['ref_c']:.1f} °C    Δ {f['delta_c']:.1f} °C", fill=(255, 255, 255), font=_font(17, True))
    d.text((10, 30), f"ε 0.95   Refl. {f['ambient_c']:.0f} °C   Dist. 6 m   Load {f['load_pct']}%", fill=(205, 205, 205), font=_font(13))
    d.rectangle([0, h - 28, w, h], fill=(0, 0, 0))
    d.text((10, h - 23), f"{f['when'].isoformat()} {f['time']}    IR_{f['n']:04d}.jpg    T865", fill=(220, 220, 220), font=_font(13))
    return im


def _crop43(im, seed, key, zoom=(1.0, 1.08)):
    """A 4:3 frame from a 16:10 picture, a little zoomed and shifted (each photo is framed by hand). Returns the crop and its box
    as fractions, so a point on the picture can be carried onto the crop."""
    r = rng_for(seed, "frame", key)
    W, H = im.size
    z = r.uniform(*zoom)
    ch = H / z
    cw = ch * 4 / 3
    x0 = (W - cw) / 2 + r.uniform(-0.04, 0.04) * W
    y0 = (H - ch) / 2 + r.uniform(-0.02, 0.02) * H
    x0, y0 = min(max(0, x0), W - cw), min(max(0, y0), H - ch)
    return im.crop((int(x0), int(y0), int(x0 + cw), int(y0 + ch))), (x0 / W, y0 / H, cw / W, ch / H)


def _carry(pt, box):
    """A point (fractions of the whole picture) onto a crop of it (fractions of the crop)."""
    return ((pt[0] - box[0]) / box[2], (pt[1] - box[1]) / box[3])


def _stamp(im, text):
    d = ImageDraw.Draw(im)
    fs = _font(max(14, im.size[0] // 60), True)
    w = d.textlength(text, font=fs)
    d.text((im.size[0] - w - 16, im.size[1] - 34), text, fill=(255, 176, 60), font=fs, stroke_width=1, stroke_fill=(60, 30, 0))
    return im


def _exposure(im, seed, key):
    r = rng_for(seed, "exposure", key)
    a = np.asarray(im, dtype=np.float32) * r.uniform(0.92, 1.08) + r.uniform(-6, 6)
    warm = np.array([r.uniform(0.98, 1.04), 1.0, r.uniform(0.95, 1.0)], dtype=np.float32)
    return Image.fromarray(np.clip(a * warm, 0, 255).astype(np.uint8))


# ---------------------------------------------------------------------------------------------- where on the picture
def _spot_for(plant, lib, f):
    """The picture of a finding's component and the hot spot on it: (picture, (x, y, radius) as fractions of the picture)."""
    e = f["equipment"]
    site = e["site_id"]
    W, H = 1280.0, 800.0
    if e["eq_class"] == "BUSHING":
        tx = plant.get(e["parent_id"])
        n = tx["equipment_id"][-1]
        shots = lib.find(site=site, file=f"{site}/tx{n}_front.jpg") or lib.find(plant="transformer")
        if shots:
            s = shots[0]
            o = next((o for o in s["objects"] if o.get("id") == tx["equipment_id"] and o.get("bushings")), None) or \
                next((o for o in s["objects"] if o.get("bushings")), None)
            r = rng_for(plant.seed, "spot", f["survey_id"], f["n"])
            if o and "HV" in e["equipment_id"]:
                bx, by = o["bushings"][r.randrange(len(o["bushings"]))]
                return lib.image(s), (bx / W, (by + 6) / H, 0.012)
            if o:   # the LV bushings sit lower on the tank, towards the front
                x0, y0, x1, y1 = o["box"]
                return lib.image(s), ((x0 + (x1 - x0) * r.uniform(0.3, 0.7)) / W, (y0 + (y1 - y0) * 0.36) / H, 0.012)
    if e["eq_class"] == "CAPACITOR_BANK":
        shots = lib.find(site=site, plant="capacitor_bank") or lib.find(plant="capacitor_bank")
        if shots:
            r = rng_for(plant.seed, "spot", f["survey_id"], f["n"])
            return lib.image(shots[0]), (r.uniform(0.42, 0.58), r.uniform(0.47, 0.56), 0.014)
    if e["eq_class"] == "RECLOSER":
        shots = lib.find(equipment_id=e["equipment_id"]) or lib.find(plant="recloser")
        if shots:
            s = shots[zlib.crc32(e["equipment_id"].encode()) % len(shots)] if not lib.find(equipment_id=e["equipment_id"]) else shots[0]
            return lib.image(s), (0.53, 0.47, 0.011)   # the recloser body is where the camera looked; its load side bushing a little right
    eid = e["equipment_id"]
    outdoor = e["eq_class"] == "ISOLATOR" or (e["eq_class"] == "CIRCUIT_BREAKER" and (eid.endswith("-HVCB") or re.search(r"-IN\d-", eid)))
    if outdoor:
        n = eid.split("-TX")[1][0] if "-TX" in eid else "1"
        shots = lib.find(site=site, file=f"{site}/tx{n}_hvbay.jpg") or lib.find(plant="hv_bay")
        if shots:
            r = rng_for(plant.seed, "spot", f["survey_id"], f["n"])
            return lib.image(shots[0]), (r.uniform(0.40, 0.60), r.uniform(0.22, 0.34) if e["eq_class"] == "ISOLATOR" else r.uniform(0.36, 0.48), 0.012)
    # indoor switchgear (and anything the library has no picture of): the switchboard, drawn here
    desigs = sorted({x["designation"] for x in plant.equipment if x["site_id"] == site and x["eq_class"] == "CIRCUIT_BREAKER" and x.get("designation")
                     and (x["equipment_id"].endswith(INDOOR) or x["equipment_id"].endswith("-CB01"))})
    target = e.get("designation") or ""
    if target not in desigs:
        desigs = [target] + desigs
    k = desigs.index(target)
    # the target panel near the middle of the row: spare panels fill in where the board has fewer to its left
    window = ["SPARE"] * max(0, 3 - k) + desigs[max(0, k - 3): k + 5]
    im, box = _switchboard(window, target, plant.seed)
    if box:
        r = rng_for(plant.seed, "spot", f["survey_id"], f["n"])
        return im, ((box[0] + (box[2] - box[0]) * r.uniform(0.3, 0.7)) / W, (box[1] + (box[3] - box[1]) * 0.72) / H, 0.013)
    return im, (0.5, 0.6, 0.015)


# ---------------------------------------------------------------------------------------------- the register writers
def _write_csv(path, header, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def _save(im, root, rel, quality=84):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    im.save(p, "JPEG", quality=quality, optimize=True)


def write_all(plant, root, stamp, end, extras, media_dir, truth):
    lib = Library(media_dir)
    iron = _iron()
    media = []   # media_id, file, media_type, site, asset_reference, captured_at, captured_by, source_system, caption, lat, lon
    site_of = {s["site_id"]: s for s in plant.sites}
    # ---- thermography: one infrared image and one visible photo per finding
    for f in extras["findings"]:
        r = rng_for(plant.seed, "ir_time", f["survey_id"], f["n"])
        f["time"] = f"{r.randint(9, 15):02d}:{r.randint(0, 59):02d}"
        pic, spot = _spot_for(plant, lib, f)
        key = f"{f['survey_id']}/{f['n']}"
        frame, box = _crop43(pic, plant.seed, key)
        sx, sy = _carry(spot[:2], box)
        if not (0.05 < sx < 0.95 and 0.08 < sy < 0.92):   # the hand framing lost the component: frame it straight
            frame, box = _crop43(pic, plant.seed, key, zoom=(1.0, 1.0))
            sx, sy = _carry(spot[:2], box)
        vis = _stamp(_exposure(frame.resize(VIS_SIZE), plant.seed, key), f"{f['when'].isoformat()} {f['time']}")
        _save(vis, root, f["vis_file"])
        _save(_thermal(frame, (sx, sy, spot[2] / box[2]), f, plant.seed, iron), root, f["ir_file"], quality=90)
        s = site_of[f["equipment"]["site_id"]]
        for kind, file in (("thermal_ir", f["ir_file"]), ("thermal_visible", f["vis_file"])):
            media.append([f"MED-{zlib.crc32(file.encode()):08X}", file, kind, f["site_text"], f["text"], f"{f['when'].isoformat()}T{f['time']}:00",
                          "Thermography contractor", "FLIR Thermal Studio export", f"{f['text']}: {f['max_c']} °C, Δ {f['delta_c']} °C ({f['severity']})",
                          s["lat"], s["lon"]])
            truth.append(dict(source="media", record=file, equipment_id=f["equipment"]["equipment_id"]))
    # ---- site inspection photos and the drone survey of every site
    for s in plant.sites:
        r = rng_for(plant.seed, "site_photos", s["site_id"])
        shots = [x for x in lib.find(site=s["site_id"])]
        visit = end - dt.timedelta(days=r.randint(20, 300))
        n = 0
        for x in [y for y in shots if y["kind"] in ("site", "closeup")]:
            n += 1
            rel = f"inspection/site_photos/{s['site_id']}/{visit:%Y%m%d}_{n:02d}.jpg"
            frame, _ = _crop43(lib.image(x), plant.seed, rel, zoom=(1.0, 1.04))
            _save(_stamp(_exposure(frame.resize(VIS_SIZE), plant.seed, rel), f"{visit.isoformat()} {r.randint(8, 15):02d}:{r.randint(0, 59):02d}"), root, rel)
            eq = x.get("equipment_id")
            if x.get("plant") == "capacitor_bank":   # only where the site has one
                eq = f"{s['site_id']}-CAP1"
                if not plant.get(eq):
                    n -= 1
                    continue
            what = {"street": "Site from the street", "yard": "Yard, looking towards the switchroom"}.get(os.path.basename(x["file"])[:-4])
            if not what:
                e = plant.get(eq) if eq else None
                what = f"{e['designation'] or e['description']} {'HV bay' if x.get('plant') == 'hv_bay' else 'close up'}" if e else "Plant close up"
            media.append([f"MED-{zlib.crc32(rel.encode()):08X}", rel, "site_photo" if x["kind"] == "site" else "asset_photo", s["name"],
                          what, f"{visit.isoformat()}T10:00:00", "Substation inspector", "Field inspection app", what, s["lat"], s["lon"]])
            truth.append(dict(source="media", record=rel, equipment_id=eq or s["site_id"]))
        flown = end - dt.timedelta(days=r.randint(30, 400))
        for x in [y for y in shots if y["kind"] == "drone"]:
            name = "oblique_0001.jpg" if "oblique" in x["file"] else "ortho_0001.jpg"
            rel = f"drone/{s['site_id']}/DRN-{s['code']}-{flown:%Y%m}/{name}"
            im = lib.image(x).resize((1280, 800))
            _save(im, root, rel)
            media.append([f"MED-{zlib.crc32(rel.encode()):08X}", rel, "drone_oblique" if "oblique" in name else "drone_orthomosaic", s["name"], "",
                          f"{flown.isoformat()}T11:30:00", "Drone pilot (CASA ReOC)", "DJI Terra (drone survey export)",
                          f"Drone survey {flown:%B %Y}: {'oblique view' if 'oblique' in name else 'top-down mosaic'}", s["lat"], s["lon"]])
            truth.append(dict(source="media", record=rel, equipment_id=s["site_id"]))
    # the reclosers and gas switches photographed on their poles (the library's close-ups), as asset photos
    for x in lib.find(kind="closeup"):
        if x.get("plant") not in ("recloser", "gas_switch"):
            continue
        e = plant.get(x["equipment_id"])
        if not e:
            continue
        s = site_of[e["site_id"]]
        r = rng_for(plant.seed, "pole_photo", e["equipment_id"])
        when = end - dt.timedelta(days=r.randint(15, 500))
        rel = f"inspection/site_photos/{e['feeder_id']}/{when:%Y%m%d}_{e['designation']}.jpg"
        frame, _ = _crop43(lib.image(x), plant.seed, rel, zoom=(1.0, 1.04))
        _save(_stamp(_exposure(frame.resize(VIS_SIZE), plant.seed, rel), f"{when.isoformat()} {r.randint(8, 15):02d}:{r.randint(0, 59):02d}"), root, rel)
        media.append([f"MED-{zlib.crc32(rel.encode()):08X}", rel, "asset_photo", s["name"], f"{e['designation']} ({e['feeder_id']})",
                      f"{when.isoformat()}T10:00:00", "Line inspector", "Field inspection app", f"{e['designation']} on its pole", s["lat"], s["lon"]])
        truth.append(dict(source="media", record=rel, equipment_id=e["equipment_id"]))
    _write_csv(os.path.join(root, "inspection", f"media_register_{stamp}.csv"),
               ["media_id", "file", "media_type", "site", "asset_reference", "captured_at", "captured_by", "source_system", "caption", "gps_lat", "gps_lon"],
               media)
    return dict(images=len(media), library=len(lib.shots))

// Renders the image library the deploy's evidence generator works from (generator/evidence.py): pictures of every site and of its
// main plant, taken in the 3D site view's photo mode (natural colour, no ink, tags or lineworker). For each zone and transmission
// substation: a photo from the street, a wide shot in the yard, a drone oblique and a top-down drone view, and a close-up of each
// transformer, high voltage bay and capacitor bank; for a few feeders, close-ups of the reclosers and gas switches on their poles.
// manifest.json records, per picture, where each piece of plant sits in it (its box on the picture, and its bushing tips where the
// model has them), which the evidence generator uses to place a thermal hot spot on the right component.
//
// The pictures are committed (generator/media); run this again only when the 3D models or the site layouts change:
//   npm i playwright                        (the driver only: it drives the Chrome installed on this machine; PLAYWRIGHT_DIR=<folder holding
//                                           its node_modules> when it is installed elsewhere)
//   node tools/render_evidence.mjs --app https://<app url> --profile <databricks cli profile> [--out generator/media] [--only ZS-KNV]
// It signs in with the CLI profile's OAuth token, sent as a bearer header, and serves the local scene3d.js in place of the deployed one.
import { createRequire } from "module";
import { execFileSync } from "child_process";
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";

const require = createRequire(process.env.PLAYWRIGHT_DIR ? path.join(process.env.PLAYWRIGHT_DIR, "x.js") : import.meta.url);
const { chromium } = require("playwright");
const HERE = path.dirname(fileURLToPath(import.meta.url)), ROOT = path.resolve(HERE, "..");
const arg = (k, d) => { const i = process.argv.indexOf(`--${k}`); return i > 0 ? process.argv[i + 1] : d; };
const APP = arg("app").replace(/\/$/, ""), PROFILE = arg("profile"), OUT = path.resolve(arg("out", path.join(ROOT, "generator", "media")));
const ONLY = arg("only"), W = 1280, H = 800;
const FEEDERS_ARG = arg("feeders");   // default: KNV-F01 (the showcase recloser) and the first two feeders of three other zones

const token = JSON.parse(execFileSync("databricks", ["auth", "token", "-p", PROFILE], { encoding: "utf8" })).access_token;
const browser = await chromium.launch({ channel: "chrome", headless: true, args: ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist"] });
const ctx = await browser.newContext({ viewport: { width: W + 300, height: H + 200 }, deviceScaleFactor: 1, extraHTTPHeaders: { Authorization: `Bearer ${token}` } });
const page = await ctx.newPage();
page.on("pageerror", (e) => console.error("page error:", e.message));
// the local photo-mode renderer, in place of whatever is deployed
await page.route("**/static/scene3d.js*", (r) => r.fulfill({ path: path.join(ROOT, "app", "static", "scene3d.js"), contentType: "application/javascript" }));

const CSS = `.s3-side,.s3-hud,.s3-tag,.s3-bubble,.s3-loading,#toasts,.toast{display:none!important}
  .s3-stage{position:fixed!important;left:0!important;top:0!important;width:${W}px!important;height:${H}px!important;z-index:99999!important;border-radius:0!important;border:0!important}`;
const frames = () => page.evaluate(() => new Promise((r) => { let n = 0; const f = () => (++n > 6 ? r() : requestAnimationFrame(f)); requestAnimationFrame(f); }));

async function open(kind, id) {
  await page.goto("about:blank");   // a fresh page per scene: a hash change alone would keep the last scene's state
  await page.goto(`${APP}/?photo=1#/scene/${kind}/${id}`, { waitUntil: "domcontentloaded" });
  try {
    await page.waitForFunction(() => window.__s3?.S && !document.querySelector(".s3-loading"), null, { timeout: 120000 });
  } catch (e) {
    console.error(`skipped ${kind} ${id}: the scene did not finish loading (${e.message.split("\n")[0]})`);
    return false;
  }
  await page.addStyleTag({ content: CSS });
  await page.waitForTimeout(1500);   // textures decode
  await page.evaluate(() => { const c = window.__s3.controls; c.minPolarAngle = 0; c.maxPolarAngle = Math.PI; c.minDistance = 0.5; c.maxDistance = 5000; c.enableDamping = false; });
  await frames();
  return true;
}

// the camera at eye, looking at target; returns where each piece of plant sits in the picture. clear: hide whatever stands within that many
// metres of the camera (a parked truck or a street tree in front of a pole), except the subject; the next placement shows it again.
async function place(eye, target, fov = 40, clear = 0, subject = null) {
  return page.evaluate(({ eye, target, fov, W, H, clear, subject }) => {
    const R = window.__s3, T = R.THREE, c = R.camera;
    for (const o of R.hidden || []) o.visible = true;
    R.hidden = [];
    if (clear) {
      const at = new T.Vector3(...eye), keep = subject && R.S.picks.find((q) => q.userData.item?.asset_id === subject)?.userData.root;
      for (const o of R.world.children) {
        if (o === keep || o.isLine2 || o.geometry?.type === "PlaneGeometry" || !o.visible) continue;
        const b = new T.Box3().setFromObject(o);
        if (!isFinite(b.min.x) || b.getSize(new T.Vector3()).length() > 400) continue;   // the ground and the long strips stay
        if (b.distanceToPoint(at) < clear) { o.visible = false; R.hidden.push(o); }
      }
    }
    c.fov = fov; c.updateProjectionMatrix();
    R.controls.target.set(...target); c.position.set(...eye); c.lookAt(R.controls.target); R.controls.update();
    c.updateMatrixWorld(true);
    const px = (v) => { const p = v.clone().project(c); return [Math.round((p.x * 0.5 + 0.5) * W), Math.round((-p.y * 0.5 + 0.5) * H), p.z]; };
    const out = [];
    for (const k of R.S.picks) {
      const it = k.userData.item || {}, root = k.userData.root || k;
      const b = new T.Box3().setFromObject(root);
      if (!isFinite(b.min.x)) continue;
      const pts = [];
      for (const x of [b.min.x, b.max.x]) for (const y of [b.min.y, b.max.y]) for (const z of [b.min.z, b.max.z]) pts.push(px(new T.Vector3(x, y, z)));
      if (pts.some((p) => p[2] > 1)) continue;   // behind the camera
      const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
      const box = [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
      if (box[2] < 0 || box[0] > W || box[3] < 0 || box[1] > H) continue;   // out of the picture
      const o = { id: it.open || it.asset_id || null, label: it.label || null, box };
      const bus = root.userData.info?.bushings;
      if (bus?.length) o.bushings = bus.map((p) => px(root.localToWorld(p.clone())).slice(0, 2));
      out.push(o);
    }
    return out;
  }, { eye, target, fov, W, H, clear, subject });
}

const manifest = { width: W, height: H, rendered: new Date().toISOString().slice(0, 10), shots: [] };
const mf = path.join(OUT, "manifest.json");
const POLES_ONLY = process.argv.includes("--poles-only");   // only the pole close-ups again (the sites' pictures are kept)
if ((ONLY || POLES_ONLY) && fs.existsSync(mf)) {
  const old = JSON.parse(fs.readFileSync(mf, "utf8"));
  manifest.shots = old.shots.filter((s) => POLES_ONLY ? !["recloser", "gas_switch"].includes(s.plant) : !ONLY.split(",").includes(s.site));
}

async function shot(site, kind, name, eye, target, fov, extra = {}) {
  const objects = await place(eye, target, fov, extra.clear || 0, extra.subject || null);
  delete extra.clear; delete extra.subject;
  await frames();
  const file = `${site}/${name}.jpg`;
  fs.mkdirSync(path.join(OUT, site), { recursive: true });
  await page.locator(".s3-stage canvas").screenshot({ path: path.join(OUT, file), type: "jpeg", quality: 80 });
  manifest.shots.push({ file, site, kind, ...extra, objects });
  fs.writeFileSync(mf, JSON.stringify(manifest, null, 1));   // as it goes, so a failed run keeps what it rendered
  console.log(file, objects.length, "objects");
}

const sites = await (await ctx.request.get(`${APP}/api/scene-sites`)).json();
const list = [];
for (const s of sites) list.push(s.kind === "transmission" ? ["transmission", s.ts_id] : ["zone", s.zs_id]);
for (const [kind, id] of POLES_ONLY ? [] : list) {
  if (ONLY && !ONLY.split(",").includes(id)) continue;
  if (!(await open(kind, id))) continue;
  const big = kind === "transmission";
  // the site from the street, through the fence; a wide shot inside the yard; a drone oblique; a top-down drone view
  await shot(id, "site", "street", big ? [10, 2.2, 78] : [6, 2.2, 44], big ? [10, 6, -20] : [0, 4, -8], big ? 55 : 50);
  await shot(id, "site", "yard", big ? [-50, 2.0, 30] : [-30, 1.9, 22], big ? [20, 6, -30] : [2, 3.5, -10], 55);
  await shot(id, "drone", "drone_oblique", big ? [120, 95, 140] : [62, 58, 82], big ? [10, 0, -20] : [0, 0, -4], 50);
  await shot(id, "drone", "drone_top", big ? [10, 260, -19] : [0, 150, -2], big ? [10, 0, -20] : [0, 0, -3], 45);
  // close-ups of the transformers (from the front, a little to the side) and the bays behind them
  const where = await page.evaluate(() => window.__s3.S.picks.map((k) => { const b = new window.__s3.THREE.Box3().setFromObject(k.userData.root || k);
    return { id: k.userData.item?.open || k.userData.item?.asset_id, c: b.getCenter(new window.__s3.THREE.Vector3()).toArray(), s: b.getSize(new window.__s3.THREE.Vector3()).toArray() }; }));
  const txs = where.filter((w) => /-TX\d$/.test(w.id || "")).sort((a, b) => a.c[0] - b.c[0]);
  for (const [i, o] of txs.entries()) {
    const [cx, cy, cz] = o.c, r = Math.max(...o.s);
    await shot(id, "closeup", `${o.id.split("-").pop().toLowerCase()}_front`, [cx + r * 0.55, 1.8, cz + r * 1.35], [cx, cy * 0.9, cz], 45, { equipment_id: o.id, plant: "transformer" });
    // from the open side only: firewalls stand between neighbouring transformers
    const side = i === 0 ? -1 : i === txs.length - 1 ? 1 : 0;
    if (side) await shot(id, "closeup", `${o.id.split("-").pop().toLowerCase()}_side`, [cx + side * r * 1.4, 2.0, cz + r * 0.5], [cx, cy * 0.9, cz], 45, { equipment_id: o.id, plant: "transformer" });
    if (!big) await shot(id, "closeup", `${o.id.split("-").pop().toLowerCase()}_hvbay`, [cx + 6, 2.0, cz - 16 + 13], [cx, 4.5, cz - 16], 50, { equipment_id: `${o.id}-HVCB`, plant: "hv_bay" });
  }
  const cap = await page.evaluate(() => window.__s3.S.d.capacitor);   // false where the register has no capacitor bank
  if (!big && cap !== false) await shot(id, "closeup", "capacitor_bank", [16, 2.0, 25], [24, 2.6, 14], 45, { plant: "capacitor_bank", equipment_id: cap?.asset_id });
}
// reclosers and gas switches on their poles, from the ground: feeders are opened in turn until enough of each have been found
const zones = sites.filter((s) => s.kind !== "transmission");
const order = FEEDERS_ARG ? FEEDERS_ARG.split(",") : [...new Set(["KNV-F01", ...zones.flatMap((z) => z.feeders.map((f) => f.feeder_id))])];
const want = { recloser: 4, gas_switch: 3 }, got = { recloser: 0, gas_switch: 0 };
for (const f of order) {
  if (ONLY && !ONLY.split(",").includes(f)) continue;
  if (got.recloser >= want.recloser && got.gas_switch >= want.gas_switch) break;
  if (!(await open("feeder", f))) continue;
  // where each such pole was placed: the box of its pick (the layout is the renderer's, not the payload's)
  const poles = await page.evaluate(() => {
    const R = window.__s3, T = R.THREE, out = [];
    for (const p of R.S.d.poles || []) {
      const dev = (p.devices || []).find((d) => ["recloser", "gas_switch"].includes(d.kind));
      const k = dev && R.S.picks.find((q) => [p.asset_id, dev.asset_id].includes(q.userData.item?.asset_id));   // the pole, or the device on it
      if (!k) continue;
      const b = new T.Box3().setFromObject(k.userData.root || k);
      out.push({ x: (b.min.x + b.max.x) / 2, z: (b.min.z + b.max.z) / 2, y0: b.min.y, y1: b.max.y, dev });
    }
    return out;
  });
  for (const p of poles) {
    const kind = p.dev.kind;
    if (got[kind] >= want[kind]) continue;
    got[kind]++;
    const hgt = p.y1 - p.y0;
    await shot(f, "closeup", `${p.dev.asset_id.toLowerCase()}_pole`, [p.x + hgt * 0.55, p.y0 + 1.7, p.z + hgt * 0.8], [p.x, p.y0 + hgt * 0.66, p.z], 44,
      { equipment_id: p.dev.asset_id, plant: kind, clear: hgt * 0.95, subject: p.dev.asset_id });
  }
}
fs.writeFileSync(mf, JSON.stringify(manifest, null, 1));
console.log("pictures:", manifest.shots.length, "->", OUT);
await browser.close();

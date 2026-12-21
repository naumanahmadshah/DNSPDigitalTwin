// Haze for the hand-over between the 3D views and the zoom out map. The 3D views already fade into their own haze beyond the site;
// zooming out, that haze closes in until the view is all haze, and the map comes out of the same haze (and the other way coming down).
// This is the map side of it: a layer of that haze over a view, its cover p from 0 (clear) to 1 (all haze), set or animated. The layer
// is even all over (a thinner middle would open a hole the view shows through while it thickens or thins), and it is the haze's colour
// as the 3D views put it on the screen, so the two meet without a seam.
export const HAZE = "#c2bfba";   // the 3D views' sky and fog (#b7b3ab) as it reaches the screen, after their tone mapping (measured)
const live = new Set();
const smooth = (k) => k * k * (3 - 2 * k);

export function fog(host, { fixed = false, z = 10, colour = HAZE } = {}) {
  const el = document.createElement("div");
  el.className = `fog-layer${fixed ? " fixed" : ""}`;
  el.style.zIndex = String(z);
  el.style.background = colour;
  const place = () => {
    if (!fixed) return;
    const b = host.getBoundingClientRect();
    Object.assign(el.style, { left: `${b.left}px`, top: `${b.top}px`, width: `${b.width}px`, height: `${b.height}px` });
  };
  place();
  (fixed ? document.body : host).append(el);
  live.add(el);
  let p = 0, anim = 0;
  const render = () => {
    el.style.opacity = p.toFixed(3);
    el.style.visibility = p <= 0.002 ? "hidden" : "visible";
    el.dataset.p = p.toFixed(3);
    // while haze covers a view it is the wait: the app's loading veil stays out of the way
    document.body.classList.toggle("fog-on", [...live].some((x) => x.isConnected && +x.dataset.p > 0.3));
  };
  const ctl = {
    el,
    get p() { return p; },
    set(v) { cancelAnimationFrame(anim); p = Math.max(0, Math.min(1, v)); render(); return ctl; },
    to(v, ms = 700) {
      cancelAnimationFrame(anim);
      const from = p, t0 = performance.now();
      return new Promise((ok) => {
        const step = () => {
          const k = Math.min(1, (performance.now() - t0) / Math.max(1, ms));
          p = from + (v - from) * smooth(k); render();
          if (k < 1) anim = requestAnimationFrame(step); else ok(ctl);
        };
        step();
      });
    },
    colour(c) { el.style.background = c; return ctl; },
    // a quiet line in the haze while a view opens under it (it fades in after a moment, so a quick hand-over never shows it)
    note(text) {
      if (!text) { el.querySelector(".fog-note")?.remove(); return ctl; }   // (no text: the note goes)
      let n = el.querySelector(".fog-note");
      if (!n) { n = document.createElement("div"); n.className = "fog-note"; n.setAttribute("role", "status"); el.append(n); }
      const t = document.createElement("span"), dots = document.createElement("i");
      t.textContent = text; dots.className = "fog-dots";
      n.replaceChildren(t, dots);
      return ctl;
    },
    remove() { cancelAnimationFrame(anim); el.remove(); live.delete(el); document.body.classList.toggle("fog-on", [...live].some((x) => x.isConnected && +x.dataset.p > 0.3)); },
  };
  render();
  return ctl;
}

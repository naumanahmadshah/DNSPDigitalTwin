// Asset Summary: the button beside Asset 360 in every asset's drawer. A Foundation Model reads everything the twin holds on the asset
// (the drawer's records, and the fused engineering records where the register holds it) and writes a summary that takes seconds to read:
// two sentences, at most three key points and one next step. The kept summary opens at once while the asset's records are unchanged; when
// they change, a new one is written (current flows along a line while it is).
import { post, h, modal } from "./ui.js";

const D = (s) => (s ? new Date(s).toLocaleDateString("en-AU", { day: "numeric", month: "short", year: "numeric" }) : "");
// while it writes: current flowing along a line from the source to the transformer
const FLOW = `<svg viewBox="0 0 340 70" aria-hidden="true"><line class="sm-wire" x1="34" y1="35" x2="290" y2="35"/><line class="sm-current" x1="34" y1="35" x2="290" y2="35"/>
  <circle class="sm-src" cx="24" cy="35" r="10"/><path class="sm-src-wave" d="M17 35 q3.5 -6 7 0 t7 0"/><circle class="sm-tx" cx="298" cy="35" r="11"/><circle class="sm-tx" cx="312" cy="35" r="11"/></svg>`;
const fill = (el, ...kids) => el.replaceChildren(...kids.flat().filter((k) => k !== null && k !== undefined && k !== false));

export function openSummary(id, name) {
  const body = h("div", { class: "sm-body" });
  const bg = modal(h("div", { class: "sm-head" }, h("div", {}, h("span", { class: "a3-kind" }, "Asset Summary"), h("h2", {}, name || id)),
    h("button", { class: "a3-x", type: "button", title: "Close", onclick: () => bg.remove() }, "×")), body);
  bg.querySelector(".modal").classList.add("sm-modal");
  const run = async (refresh) => {
    fill(body, h("div", { class: "sm-flow", role: "img", "aria-label": "Writing the summary", html: FLOW }));
    let s;
    try { s = await post(`/api/asset/${encodeURIComponent(id)}/summary`, { refresh }); } catch (e) {
      fill(body, h("p", { class: "a3-empty" }, e.status === 404 ? "No register holds this asset, so there is nothing to summarise." : `The summary could not be written: ${e.message}`),
        h("button", { class: "btn small", type: "button", onclick: () => run(true) }, "Try again"));
      return;
    }
    fill(body,
      h("p", { class: "sm-sum" }, s.summary),
      (s.points || []).length ? h("ul", { class: "sm-points" }, s.points.map((p) => h("li", {}, p.text))) : null,
      s.next_step ? h("p", { class: "sm-next" }, h("b", {}, "Next step: "), s.next_step.text) : null,
      h("p", { class: "a3-small sm-foot" }, `Written by the AI${s.made_at ? ` · ${D(s.made_at)}` : ""}`));
  };
  run(false);
  return bg;
}

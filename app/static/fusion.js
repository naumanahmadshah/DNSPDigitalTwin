// Data fusion (Asset management, #/assets/fusion): how every engineering record was linked to the equipment it is about. The batch fusion
// (the fusion job, after each rebuild) links by key first, then by rule, then hands what is left to its two Foundation Model agents (the
// drawing agent and the records agent); what they are not sure of waits here. A reviewer accepts, relinks or rejects each case, or asks the
// agent to look again now (on-demand fusion). Decisions are kept in Lakebase and win over the batch run.
import { api, h, n0, pct, loading } from "./ui.js";
import { caseCard } from "./asset360.js";
import { open360 } from "./screens.js";

const fill = (el, ...kids) => el.replaceChildren(...kids.flat().filter((k) => k !== null && k !== undefined && k !== false));
const SEG = [["key", "by_key", "#2e9c6a", "Key"], ["rule", "by_rule", "#2f7dc4", "Rule"], ["agent", "by_agent", "#6a5cf0", "Agent"], ["review", "for_review", "#c98a1e", "For review"], ["none", "unmatched", "#d2462f", "Not linked"]];

export async function fusionTab(body) {
  let sum, chk, queue;
  try { [sum, chk, queue] = await Promise.all([api("/api/fusion/summary"), api("/api/fusion/drawing-checks"), api("/api/fusion/cases?state=open")]); } catch (e) {
    fill(body, h("p", { class: "muted" }, e.status === 409 ? e.message : `The fusion summary could not be loaded: ${e.message}`)); return;
  }
  const rows = sum.sources || [], run = rows[0];
  const tot = rows.reduce((a, r) => { SEG.forEach(([, k]) => { a[k] = (a[k] || 0) + (r[k] || 0); }); a.checked = (a.checked || 0) + (r.checked || 0); a.correct = (a.correct || 0) + (r.correct || 0); return a; }, {});
  const bar = (r) => { const n = SEG.reduce((a, [, k]) => a + (r[k] || 0), 0) || 1; return h("div", { class: "fz-bar", title: SEG.map(([, k, , l]) => `${l} ${n0(r[k])}`).join(", ") }, SEG.map(([c, k]) => h("i", { class: c, style: `width:${(100 * (r[k] || 0)) / n}%` }))); };
  const filt = h("select", {}, h("option", { value: "" }, "Every source"), rows.map((r) => h("option", { value: r.source }, r.source_label)));
  const state = h("select", {}, h("option", { value: "open" }, "Open cases"), h("option", { value: "decided" }, "Decided"), h("option", { value: "all" }, "All"));
  const list = h("div");
  const load = async () => {
    fill(list, h("p", { class: "muted small" }, "Loading the cases."));
    const c = await api(`/api/fusion/cases?state=${state.value}${filt.value ? `&source=${filt.value}` : ""}`);
    fill(list, c.cases.length ? h("div", {}, ...c.cases.map((x) => caseCard(x, load))) : h("p", { class: "muted" }, "No cases in this view."));
  };
  filt.onchange = load; state.onchange = load;
  const ck = chk.checks || [], byType = (t) => ck.filter((c) => c.check_type === t);
  fill(body, 
    h("p", { class: "q" }, "Every record from every engineering source system, linked to the equipment it is about. Keys first (an id both systems hold), then rules (a pattern in the text: a site and an operating designation, a relay or bus name), then two agents on Foundation Model APIs: the drawing agent (drawings against the register) and the records agent (free text, mistyped serials, records without a key). Confident agent links are made; the rest wait here for a person."),
    h("div", { class: "glance" }, ...[["Records linked", n0(tot.by_key + tot.by_rule + tot.by_agent)], ["By key", n0(tot.by_key)], ["By rule", n0(tot.by_rule)], ["By the agents", n0(tot.by_agent)],
      ["In the review queue", n0(queue.cases.length)], ["Confirmed against the ground truth", tot.checked ? pct((100 * tot.correct) / tot.checked) : "-"]].map(([k, v]) => h("div", { class: "tile" }, h("div", { class: "v num" }, v), h("div", { class: "k" }, k)))),
    h("div", { class: "card" }, h("h3", {}, "The batch fusion, per source system"),
      h("div", { class: "fz-legend" }, SEG.map(([, , c, l]) => h("span", { style: `--c:${c}` }, l))),
      h("table", { class: "t fz-sum" }, h("thead", {}, h("tr", {}, ["Source system", "Records", "Linked by key, rule and agent", "Key", "Rule", "Agent", "Review", "Not linked", "Agent calls", "Ground truth"].map((t, i) => h("th", { class: i && i !== 2 ? "r" : "" }, t)))),
        h("tbody", {}, rows.map((r) => h("tr", {}, h("td", {}, r.source_label), h("td", { class: "r num" }, n0(r.records)), h("td", {}, bar(r)),
          ...["by_key", "by_rule", "by_agent", "for_review", "unmatched", "agent_calls"].map((k) => h("td", { class: "r num" }, n0(r[k]))),
          h("td", { class: "r num" }, r.checked ? `${pct((100 * r.correct) / r.checked)} of ${n0(r.checked)}` : "-"))))),
      run ? h("p", { class: "muted small" }, `Batch run ${run.run_id}, ${new Date(run.finished_at).toLocaleString("en-AU")}. The ground truth is the generator's record of every true link (a demo can be checked; production cannot). On demand: ask the agent again on any case below, or from an asset's Sources panel.`) : null),
    ck.length ? h("div", { class: "card" }, h("h3", {}, "Drawings against the register (the drawing agent)"),
      h("p", { class: "muted small" }, `${byType("designation_differs").length} tags on drawings differ from the register (drafting slips), ${byType("not_in_register").length} devices are drawn but no longer in the field. Each is marked on its drawing (Asset 360, Source drawing, Compare with the register).`),
      h("table", { class: "t" }, h("thead", {}, h("tr", {}, ["Drawing", "On the drawing", "Finding", "Register", "Detail"].map((t) => h("th", {}, t)))),
        h("tbody", {}, ck.map((c) => h("tr", { class: c.equipment_id || c.feeder_id ? "click" : "", onclick: () => open360(c.equipment_id || `${c.feeder_id}-CB01`, "drawing") },
          h("td", {}, `${c.document_number} rev ${c.revision}`), h("td", {}, c.tag), h("td", {}, c.check_label), h("td", {}, c.equipment_id || "None"), h("td", {}, c.detail)))))) : null,
    h("div", { class: "card" }, h("h3", {}, "Review queue"), h("div", { class: "fz-filters" }, filt, state), list));
  load();
}

// Review app: reads /api/state from `cspek serve` and posts decisions back.
// All text is set with textContent, never innerHTML, so ticket and model text can't inject markup.
"use strict";

const state = { data: null, prompt: "", show: "pending", readOnly: !!window.CSPEK_STATE };

function el(tag, attrs, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

const COUNT_METRICS = new Set(["guardrail_violations", "cases"]);

function fmt(v, metric) {
  if (typeof v !== "number") return String(v);
  if (metric && COUNT_METRICS.has(metric)) return String(v);
  return metric || !Number.isInteger(v) ? v.toFixed(2) : String(v);
}

function chipClass(status) {
  const s = status.toLowerCase();
  if (s.startsWith("pass")) return "chip pass";
  if (s.startsWith("blocked") || s.startsWith("fail")) return "chip blocked";
  return "chip pending";
}

function notice(text, isError) {
  const box = document.getElementById("notice");
  box.replaceChildren(text ? el("p", { class: isError ? "notice error" : "notice" }, text) : "");
}

async function fetchWithRetry(path, opts, tries) {
  // Reads are retried on network errors (some local proxies reset connections);
  // writes are sent once so a decision can never be recorded twice.
  for (let i = 1; ; i++) {
    try {
      return await fetch(path, opts);
    } catch (err) {
      if (i >= tries) throw err;
      await new Promise((r) => setTimeout(r, 150 * i));
    }
  }
}

async function api(path, body) {
  const opts = body
    ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
    : {};
  const res = await fetchWithRetry(path, opts, body ? 1 : 4);
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

function drawGate() {
  const d = state.data;
  document.getElementById("run-meta").textContent =
    `Run ${d.run_id} · backend ${d.backend} · ${d.ticket_count} synthetic tickets · decision log ` +
    (d.log_ok ? "verified" : "FAILED verification");
  const tiles = d.prompts.map((p) => {
    const g = d.gate[p.key];
    const r = g.review;
    const main = p.headline;
    const rows = p.thresholds.map((t) =>
      el("tr", {},
        el("td", {}, t.metric),
        el("td", {}, t.value === null ? "n/a" : fmt(t.value, t.metric)),
        el("td", {}, `${t.kind === "min" ? "≥" : "≤"} ${t.threshold}`),
        el("td", { class: t.ok ? "ok" : "no" }, t.ok ? "met" : "missed")));
    const canSign = !state.readOnly && p.automated_pass && !r.signed_off && r.pending.length === 0 && r.flagged.length === 0;
    return el("li", { class: "frame tile" },
      el("div", { class: "tile-head" },
        el("h3", {}, el("code", {}, p.key)),
        el("span", { class: chipClass(g.status) }, g.status)),
      el("p", { class: "metric" }, main.value === null ? "–" : fmt(main.value, main.metric)),
      el("p", { class: "label" }, `${main.metric.replaceAll("_", " ")} · owner: ${p.owner_role}`),
      el("table", {},
        el("thead", {}, el("tr", {}, el("th", {}, "Metric"), el("th", {}, "Value"),
          el("th", {}, "Threshold"), el("th", {}, "Status"))),
        el("tbody", {}, rows)),
      el("p", { class: "meta" },
        `Reviewed ${r.decided}/${r.queued}` + (r.flagged.length ? ` · ${r.flagged.length} flagged` : "") +
        ` · signed off: ${r.signed_off ? "yes" : "no"}`),
      g.reasons.length ? el("ul", { class: "meta" }, g.reasons.map((x) => el("li", {}, x))) : null,
      canSign ? el("div", { class: "actions no-print" },
        el("button", { class: "btn primary", type: "button", onclick: () => signoff(p.key) },
          "Sign off release")) : null,
      el("p", { class: "changelog" }, p.changelog));
  });
  document.getElementById("gate-tiles").replaceChildren(...tiles);
}

function drawFilters() {
  const select = document.getElementById("filter-prompt");
  const keys = [...new Set(state.data.queue.map((q) => q.prompt))];
  if (!state.prompt) {
    const pending = state.data.queue.find((q) => !q.decision && state.data.gate[q.prompt].status !== "BLOCKED");
    state.prompt = pending ? pending.prompt : keys[0] || "";
  }
  select.replaceChildren(...keys.map((k) => {
    const n = state.data.queue.filter((q) => q.prompt === k && !q.decision).length;
    return el("option", { value: k, selected: k === state.prompt }, `${k} (${n} pending)`);
  }));
}

function caseCard(q) {
  const c = q.detail;
  const form = el("form", { class: "decision-form no-print", onsubmit: (e) => e.preventDefault() });
  const reason = el("textarea", { name: "reason", required: true, "aria-label": `Reason for ${q.case_id}`,
    placeholder: "Why? (required, goes into the decision log)" });
  const correction = el("textarea", { name: "correction", "aria-label": `Correction for ${q.case_id}`,
    placeholder: "Correction (required for override): the label or text it should be" });
  const send = (decision) => decide(q.case_id, decision, reason.value, correction.value);
  form.append(reason, correction, el("div", { class: "actions" },
    el("button", { class: "btn primary", type: "button", onclick: () => send("approve") }, "Approve"),
    el("button", { class: "btn", type: "button", onclick: () => send("override") }, "Override"),
    el("button", { class: "btn", type: "button", onclick: () => send("flag") }, "Flag")));
  const hits = c.guardrail_hits.length
    ? c.guardrail_hits.map((h) => el("p", { class: "hits" }, el("strong", {}, h.rule), `: “${h.evidence}”`))
    : [el("p", {}, "None")];
  return el("li", { class: "frame" },
    el("div", { class: "case-head" },
      el("code", {}, q.case_id),
      el("span", {}, el("span", { class: "chip" }, q.reason.replace("_", " ")), " ",
        q.decision ? el("span", { class: q.decision.decision === "flag" ? "chip blocked" : "chip pass" },
          q.decision.decision) : el("span", { class: "chip pending" }, "pending"))),
    el("div", { class: "case-grid" },
      el("div", {},
        el("h4", {}, "Ticket"),
        el("p", { class: "meta" }, [c.account, c.plan_tier && `${c.plan_tier} plan`,
          c.created_at && `opened ${c.created_at.slice(0, 16).replace("T", " ")} UTC`]
          .filter(Boolean).join(" · ")),
        el("p", {}, el("strong", {}, c.subject)),
        el("p", {}, c.body),
        el("p", { class: "meta" }, `Expected: ${c.labels.category} · ${c.labels.urgency} urgency · churn ${c.labels.churn_risk}`),
        el("p", { class: "meta" }, `Key facts: ${c.expected_facts.join(", ")}`)),
      el("div", {},
        el("h4", {}, "Model output"),
        el("pre", { class: "output" }, c.output),
        el("h4", {}, "Failed checks"),
        el("p", {}, c.failed_checks.length ? c.failed_checks.join(", ") : "None"),
        el("h4", {}, "Guardrail hits"),
        hits)),
    q.decision
      ? el("p", { class: "meta" }, `${q.decision.decision} by ${q.decision.reviewer_role}: ${q.decision.reason}` +
          (q.decision.correction ? ` · correction: ${q.decision.correction}` : ""))
      : null,
    state.data.gate[q.prompt].status === "BLOCKED" && !q.decision
      ? el("p", { class: "meta" }, "This version is blocked by its automated thresholds; reviewing it is optional.")
      : null,
    state.readOnly ? null : form);
}

function drawCases() {
  const list = state.data.queue.filter((q) => q.prompt === state.prompt).filter((q) =>
    state.show === "all" ? true : state.show === "pending" ? !q.decision : !!q.decision);
  const target = document.getElementById("cases");
  target.replaceChildren(...(list.length ? list.map(caseCard) : [el("li", { class: "empty" }, "Nothing here.")]));
}

function draw() {
  drawGate();
  drawFilters();
  drawCases();
}

function role() {
  const v = document.getElementById("role").value.trim();
  localStorage.setItem("cspek-role", v);
  return v;
}

async function decide(caseId, decision, reason, correction) {
  try {
    state.data = await api("/api/decision", { case_id: caseId, decision, reason, correction, role: role() });
    notice(`Recorded ${decision} on ${caseId}.`);
    draw();
  } catch (err) {
    notice(err.message, true);
  }
}

async function signoff(prompt) {
  const reason = window.prompt(`Sign off ${prompt} for release. Reason:`);
  if (reason === null) return;
  try {
    state.data = await api("/api/signoff", { prompt, reason, role: role() });
    notice(`Signed off ${prompt}.`);
    draw();
  } catch (err) {
    notice(err.message, true);
  }
}

document.getElementById("filter-prompt").addEventListener("change", (e) => { state.prompt = e.target.value; drawCases(); });
document.getElementById("filter-state").addEventListener("change", (e) => { state.show = e.target.value; drawCases(); });
document.getElementById("role").value = localStorage.getItem("cspek-role") || "";
document.getElementById("theme-toggle").addEventListener("click", () => {
  const root = document.documentElement;
  const dark = root.dataset.theme ? root.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  root.dataset.theme = dark ? "light" : "dark";
  localStorage.setItem("cspek-theme", root.dataset.theme);
});

if (state.readOnly) {
  state.data = window.CSPEK_STATE;
  draw();
  // A static, read-only demo (e.g. GitHub Pages): say so up front, before anything else.
  document.querySelector("main").prepend(el("p", { class: "notice demo-banner", role: "note" },
    el("strong", {}, "Demo on synthetic data, read-only."),
    " Every ticket and account is fictional. Decisions are recorded with ",
    el("code", {}, "cspek serve"), " on a local copy. More from the author at ",
    el("a", { href: "https://marlonliemann.com" }, "https://marlonliemann.com"), "."));
  document.querySelector(".toolbar label:last-child").hidden = true;
} else {
  api("/api/state").then((d) => { state.data = d; draw(); }).catch((err) => notice(err.message, true));
}

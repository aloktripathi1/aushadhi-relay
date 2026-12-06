// Aushadhi Relay console: no framework, no build step. Every string from the server is
// inserted as a text node, never parsed as markup, so record text cannot inject HTML.
const $ = (s) => document.querySelector(s);
const state = {
  token: sessionStorage.getItem("token"), user: null, lang: localStorage.getItem("lang") || "en",
  tab: "inbox", caseId: null, facilities: {}, medicines: {}, timer: null,
};

function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v == null) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "hidden" || k === "disabled" || k === "selected" || k === "required") el[k] = !!v;
    else el.setAttribute(k, v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  return el;
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    method: opts.method || "GET",
    headers: { "Content-Type": "application/json", ...(state.token ? { Authorization: "Bearer " + state.token } : {}) },
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && state.token) { signOut(); throw new Error("Session ended. Please sign in again."); }
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail || data));
  return data;
}

const human = (s) => String(s || "").replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase())
  .replace(/\bChc\b/g, "CHC").replace(/\bPhc\b/g, "PHC").replace(/\bIncharge\b/g, "in-charge");
const fname = (id) => (state.facilities[id] ? state.facilities[id].name : id);
const mname = (id) => (state.medicines[id] ? state.medicines[id].name : id);
const when = (iso) => String(iso).replace("T", " ").slice(0, 16) + " UTC";
const chip = (text, cls = "") => h("span", { class: "chip " + cls }, human(text));
const err = (e) => h("div", { class: "error", role: "alert" }, e.message || String(e));

// ---------------------------------------------------------------- shell
function renderWho() {
  const w = $("#who");
  w.replaceChildren();
  const lang = h("div", { class: "lang", role: "group", "aria-label": "Language" },
    ...[["en", "EN"], ["hi", "हिं"]].map(([code, label]) =>
      h("button", { "aria-pressed": String(state.lang === code), onclick: () => { state.lang = code; localStorage.setItem("lang", code); render(); } }, label)));
  w.append(h("div", { class: "row" }, lang,
    state.user ? [h("span", { class: "small" }, state.user.name), h("button", { class: "btn", onclick: signOut }, "Sign out")] : null));
}

function signOut() {
  sessionStorage.removeItem("token"); state.token = null; state.user = null; state.caseId = null; state.tab = "inbox";
  clearInterval(state.timer); render();
}

async function renderTabs(counts = {}) {
  const nav = $("#tabs");
  nav.hidden = !state.user;
  nav.replaceChildren();
  if (!state.user) return;
  const tabs = [["inbox", "Inbox"], ["cases", "All cases"], ["chat", "Field Chat"], ["report", "Report a shortage"]];
  for (const [id, label] of tabs) {
    nav.append(h("button", { role: "tab", "aria-selected": String(state.tab === id && !state.caseId),
      onclick: () => { state.tab = id; state.caseId = null; render(); } }, label,
      counts[id] ? h("span", { class: "count" }, counts[id]) : null));
  }
}

async function render() {
  clearInterval(state.timer);
  renderWho();
  const app = $("#app");
  try {
    if (!state.token) { await renderLogin(app); return; }
    if (!state.user) state.user = await api("/auth/me");
    if (!Object.keys(state.facilities).length) {
      for (const f of await api("/facilities")) state.facilities[f.id] = f;
      for (const m of await api("/medicines")) state.medicines[m.id] = m;
    }
    renderWho();
    const [inbox, chat] = await Promise.all([api("/inbox"), api("/chat")]);
    await renderTabs({ inbox: inbox.length || 0, chat: chat.filter((m) => m.status === "open").length || 0 });
    if (state.caseId) await renderCase(app, state.caseId);
    else if (state.tab === "inbox") renderCaseList(app, "Inbox: waiting for you", inbox, "Nothing needs your action right now.");
    else if (state.tab === "cases") renderCaseList(app, "All cases", await api("/cases"), "No cases yet. Report a shortage to start one.");
    else if (state.tab === "chat") renderChat(app, chat);
    else renderReport(app);
    state.timer = setInterval(() => { if (!document.hidden && !document.activeElement?.matches("input, textarea, select")) render(); }, 20000);
  } catch (e) { app.replaceChildren(err(e)); }
}

// ---------------------------------------------------------------- sign in
async function renderLogin(app) {
  const personas = await api("/auth/personas").catch(() => null);
  app.replaceChildren(h("div", { class: "card", style: "max-width:520px;margin:24px auto" },
    h("h1", {}, "Sign in"),
    h("p", { class: "muted" }, "Pick a demo role. All people and data here are invented."),
    personas ? personas.map((p) => h("button", { class: "btn persona", onclick: () => signIn(p.id) },
      h("strong", {}, p.name), h("div", { class: "small muted" }, human(p.role) + (p.facility_id ? " · " + p.facility_id : " · district")))) : passwordForm()));
}
function passwordForm() {
  const id = h("input", { placeholder: "user id", required: true }), pw = h("input", { type: "password", placeholder: "password" });
  return h("form", { onsubmit: (e) => { e.preventDefault(); signIn(id.value, pw.value); } }, id, " ", pw, " ", h("button", { class: "btn primary" }, "Sign in"));
}
async function signIn(userId, password) {
  try {
    const r = await api("/auth/login", { method: "POST", body: { user_id: userId, password } });
    state.token = r.token; sessionStorage.setItem("token", r.token); state.user = r.user; state.tab = "inbox"; state.caseId = null; render();
  } catch (e) { $("#app").prepend(err(e)); }
}

// ---------------------------------------------------------------- case list
function caseRow(v) {
  const c = v.case;
  return h("div", { class: "card case-item", tabindex: "0", role: "button",
    onclick: () => { state.caseId = c.case_id; render(); },
    onkeydown: (e) => { if (e.key === "Enter") { state.caseId = c.case_id; render(); } } },
    h("div", { class: "row spread" },
      h("strong", {}, mname(c.medicine_id) + " at " + fname(c.recipient_id)),
      h("div", { class: "row" }, c.urgency ? chip(c.urgency, c.urgency) : null, chip(c.state, "state-" + c.state))),
    h("div", { class: "small muted" }, `Need ${c.need_qty} units · opened ${when(c.opened_at)}` +
      (v.my_actions.length ? " · you can: " + v.my_actions.map(human).join(", ") : "")));
}
function renderCaseList(app, title, items, empty) {
  app.replaceChildren(h("h1", {}, title), ...(items.length ? items.map(caseRow) : [h("p", { class: "muted" }, empty)]));
}

// ---------------------------------------------------------------- case detail
const NEEDS_REASON = new Set(["reject", "modify", "request_info", "facility_refutes", "source_stock_invalid", "transit_failed", "authorise_closure"]);
const BTN = { approve: "primary", confirm_dispatch: "primary", facility_confirms: "primary", confirm_receipt: "primary", mark_in_transit: "primary",
  reject: "danger", facility_refutes: "danger", authorise_closure: "danger" };

async function renderCase(app, id) {
  const v = await api("/cases/" + id);
  const c = v.case;
  const wrap = h("div", {});
  wrap.append(h("button", { class: "btn", onclick: () => { state.caseId = null; render(); } }, "← Back"));
  wrap.append(h("div", { class: "card", style: "margin-top:10px" },
    h("div", { class: "row spread" }, h("h1", { style: "margin:0" }, mname(c.medicine_id) + " at " + fname(c.recipient_id)),
      h("div", { class: "row" }, c.urgency ? chip(c.urgency + " urgency", c.urgency) : null, chip(c.state, "state-" + c.state))),
    h("p", { class: "muted" }, `Case ${c.case_id} · needs ${c.need_qty} units · opened ${when(c.opened_at)}`),
    c.required_approver ? h("p", { class: "small" }, `Approver: ${human(c.required_approver)} (rule ${c.approver_rule_id})` + (c.approved_by ? ` · approved by ${c.approved_by}` : "")) : null));
  if (v.plan) wrap.append(planCard(v.plan));
  const ai = assistantCard(v.insights || {});
  if (ai) wrap.append(ai);
  if (v.my_actions.length) wrap.append(actionsCard(c, v));
  wrap.append(h("div", { class: "card" }, h("h2", {}, "What happened (audit trail)"), timeline(v.events)));
  app.replaceChildren(wrap);
}

function planCard(p) {
  const rows = p.lines.map((l) => h("tr", {}, h("td", {}, fname(l.source_id)), h("td", { class: "mono" }, l.batch_no), h("td", {}, String(l.quantity)), h("td", {}, l.expiry)));
  return h("div", { class: "card" },
    h("div", { class: "row spread" }, h("h2", {}, `Proposed plan: ${p.total_qty} of ${p.need_qty} units (${human(p.kind)})`),
      p.verifier_violations.length === 0 ? h("span", { class: "ok" }, "✓ independent check passed") : h("span", { class: "bad" }, "✗ failed check")),
    h("table", {}, h("thead", {}, h("tr", {}, ["From", "Batch", "Units", "Expiry"].map((t) => h("th", {}, t)))), h("tbody", {}, rows)),
    p.requires_verification.length ? h("div", { class: "notice" }, "Verify stock physically first at: " + p.requires_verification.map(fname).join(", ")) : null,
    h("h3", {}, "Trade-offs"), h("ul", {}, p.tradeoffs.map((t) => h("li", { class: "small" }, t))),
    h("p", { class: "small muted" }, `Approver rule ${p.approver_rule_id}: ${p.approver_rule}`));
}

// What the AI agents said. Always labelled, always secondary to the verified plan above:
// agents explain and choose among verified options; they never approve or change quantities.
function assistantCard(ins) {
  const parts = [];
  const b = ins.briefing;
  if (b) {
    const hi = state.lang === "hi";
    parts.push(h("div", {}, h("strong", {}, hi ? b.headline_hi : b.headline_en), h("p", { class: "small" }, hi ? b.body_hi : b.body_en),
      h("span", { class: "muted small" }, b.source === "agent" ? "Drafted by AI; check against the plan above." : "Standard summary (AI unavailable).")));
  }
  const inv = ins.investigation;
  if (inv) parts.push(h("div", {}, h("h3", {}, "Why it happened (AI analysis)"),
    h("p", { class: "small" }, `${human(inv.root_cause)} · confidence ${Math.round(inv.confidence * 100)}%. ${inv.summary}`),
    (inv.evidence || []).map((e) => h("div", { class: "small muted" }, `• ${e.claim} `, h("span", { class: "mono" }, e.ref)))));
  const pc = ins.plan_choice;
  if (pc) parts.push(h("div", {}, h("h3", {}, "Why this option (AI planner)"),
    h("p", { class: "small" }, pc.rationale + (pc.chosen_rank > 1 ? ` (rules' default was ${pc.rules_first_choice})` : "")),
    (pc.concerns || []).map((t) => h("div", { class: "small" }, "⚠ " + t)),
    (pc.evidence || []).map((e) => h("div", { class: "small muted" }, `• ${e.claim} `, h("span", { class: "mono" }, e.ref)))));
  if (ins.agent_fallback) parts.push(h("div", { class: "notice small" }, `AI step skipped (${ins.agent_fallback.agent}); the deterministic rules were used.`));
  if (!parts.length) return null;
  return h("div", { class: "card ai" }, h("div", { class: "row spread" }, h("h2", {}, "Assistant notes"), h("span", { class: "badge" }, "AI · advisory only")), parts);
}

function actionsCard(c, v) {
  const reason = h("textarea", { placeholder: "Reason (required for reject, modify, more information, refute, close)", "aria-label": "Reason" });
  const msg = h("div", {});
  const post = async (action, payload = {}) => {
    msg.replaceChildren();
    try {
      await api(`/cases/${c.case_id}/actions`, { method: "POST", body: { action, reason: reason.value, payload } });
      render();
    } catch (e) { msg.replaceChildren(err(e)); }
  };
  const receipt = v.my_actions.includes("confirm_receipt") ? receiptForm(v.plan, post) : null;
  const buttons = v.my_actions.filter((a) => a !== "confirm_receipt").map((a) =>
    h("button", { class: "btn " + (BTN[a] || ""), onclick: () => post(a) }, human(a)));
  return h("div", { class: "card" }, h("h2", {}, "Your decision"),
    buttons.some((_, i) => NEEDS_REASON.has(v.my_actions.filter((a) => a !== "confirm_receipt")[i])) ? reason : null,
    h("div", { class: "row", style: "margin-top:8px" }, buttons), receipt, msg);
}

function receiptForm(plan, post) {
  const lines = plan ? plan.lines : [{ batch_no: "", quantity: 0 }];
  const inputs = lines.map((l) => ({ batch: h("input", { value: l.batch_no, "aria-label": "Batch" }), qty: h("input", { type: "number", min: "0", value: l.quantity, "aria-label": "Quantity received" }) }));
  return h("div", { style: "margin-top:12px" }, h("h3", {}, "Confirm what actually arrived"),
    inputs.map((i) => h("div", { class: "row" }, i.batch, i.qty)),
    h("button", { class: "btn primary", style: "margin-top:8px", onclick: () => post("confirm_receipt", { lines: inputs.map((i) => ({ batch_no: i.batch.value, quantity: parseInt(i.qty.value || "0", 10) })) }) }, "Confirm receipt"));
}

function describe(e) {
  const p = e.payload || {}, bits = [];
  if (e.action === "open") bits.push(p.calc);
  if (e.action === "record_findings") {
    bits.push("Likely cause: " + human(p.root_cause));
    for (const f of p.findings || []) for (const ev of f.evidence) bits.push("• " + ev);
  }
  if (e.action === "sources_found") for (const s of p.sources || []) bits.push(`${fname(s.facility_id)}: ${human(s.eligibility)}, ${s.transferable_qty} transferable. ${s.calc}`);
  if (e.action === "submit_plan") bits.push(`Option ${p.option_id}: ${p.total_qty} units from ${(p.source_ids || []).map(fname).join(", ")}. Approver: ${human(p.required_approver)} (${p.approver_rule_id}). Independent check: ${p.verifier_violations.length ? "FAILED" : "passed"}.`);
  if (e.action === "annotate") {
    if (p.kind === "investigation") bits.push(`AI analysis: ${human(p.root_cause)} (${Math.round(p.confidence * 100)}%). ${p.summary}`);
    else if (p.kind === "plan_choice") bits.push(`AI planner chose ${p.option_id}: ${p.rationale}`);
    else if (p.kind === "briefing") bits.push(p.headline_en);
    else if (p.kind === "agent_fallback") bits.push(`${p.agent} unavailable: ${p.reason}`);
  }
  if (e.action === "confirm_receipt") bits.push(`Received ${p.received_qty} units.`);
  return bits.filter(Boolean);
}
function timeline(events) {
  return h("ul", { class: "timeline" }, events.map((e) => h("li", { class: e.actor.kind },
    h("div", {}, h("strong", {}, human(e.action)), " ", h("span", { class: "muted small" }, `→ ${human(e.to_state)} · ${when(e.at)} · ${e.actor.kind === "human" ? e.actor.id + (e.actor.role ? " (" + human(e.actor.role) + ")" : "") : e.actor.kind}`)),
    e.reason ? h("div", { class: "small" }, "“" + e.reason + "”") : null,
    describe(e).length ? h("div", { class: "evidence small" }, describe(e).map((t) => h("div", {}, t))) : null,
    e.evidence_refs.length ? h("div", { class: "mono muted" }, e.evidence_refs.join("  ")) : null,
    h("div", { class: "mono muted" }, `#${e.seq} · ${e.rule_version}`))));
}

// ---------------------------------------------------------------- Field Chat
function renderChat(app, messages) {
  const L = state.lang;
  const body = h("div", { class: "phone-body", id: "chat-body" });
  if (!messages.length) body.append(h("div", { class: "bubble" }, L === "hi" ? "अभी कोई संदेश नहीं है।" : "No messages yet."));
  for (const m of messages) {
    const stale = m.status === "superseded";
    body.append(h("div", { class: "bubble" + (stale ? " stale" : "") }, L === "hi" ? m.text_hi : m.text_en,
      h("div", { class: "meta" }, `${when(m.created_at)}${stale ? (L === "hi" ? " · अब लागू नहीं" : " · no longer applies") : ""}`),
      m.status === "open" ? quickReplies(m) : null));
    if (m.status === "answered") {
      const c = m.choices.find((x) => x.id === m.answer_choice);
      body.append(h("div", { class: "bubble me" }, (c ? (L === "hi" ? c.label_hi : c.label_en) : m.answer_choice) + (m.answer_quantity != null ? ` (${m.answer_quantity})` : ""),
        h("div", { class: "meta" }, when(m.answered_at))));
    }
  }
  app.replaceChildren(h("div", { class: "phone" },
    h("div", { class: "phone-head" }, h("strong", {}, "Field Chat"), h("span", { class: "small" }, state.user.name.split(",")[0])), body),
    h("p", { class: "small muted", style: "text-align:center" }, "A simulated WhatsApp-style channel. Replies are the same decisions as the console buttons, recorded under your name."));
  body.scrollTop = body.scrollHeight;
}
function quickReplies(m) {
  const L = state.lang, box = h("div", { class: "quick" }), note = h("div", {});
  const send = async (choice, quantity) => {
    try { await api(`/chat/${m.id}/reply`, { method: "POST", body: { choice, quantity } }); render(); }
    catch (e) { note.replaceChildren(err(e)); }
  };
  for (const c of m.choices) {
    if (c.needs_quantity) {
      const n = h("input", { type: "number", min: "0", placeholder: L === "hi" ? "संख्या" : "number", style: "width:90px", "aria-label": "Units received" });
      box.append(h("span", { class: "row" }, n, h("button", { onclick: () => send(c.id, parseInt(n.value || "0", 10)) }, L === "hi" ? c.label_hi : c.label_en)));
    } else box.append(h("button", { onclick: () => send(c.id) }, L === "hi" ? c.label_hi : c.label_en));
  }
  return h("div", {}, box, note);
}

// ---------------------------------------------------------------- report a shortage
function renderReport(app) {
  const fac = Object.values(state.facilities).filter((f) => f.type === "phc" || state.user.role === "district_officer");
  const own = state.user.facility_id;
  const f = h("select", { "aria-label": "Facility" }, fac.filter((x) => state.user.role === "district_officer" || x.id === own).map((x) => h("option", { value: x.id }, x.name)));
  const m = h("select", { "aria-label": "Medicine" }, Object.values(state.medicines).map((x) => h("option", { value: x.id }, `${x.name} ${x.strength}`)));
  const out = h("div", {});
  app.replaceChildren(h("div", { class: "card", style: "max-width:560px" }, h("h1", {}, "Report a shortage"),
    h("p", { class: "muted" }, "The system checks the stock records and usage first. If there is no real shortage it says so and opens nothing."),
    h("label", {}, "Facility"), f, h("label", {}, "Medicine"), m,
    h("div", { style: "margin-top:12px" }, h("button", { class: "btn primary", onclick: async () => {
      try {
        const r = await api("/cases/detect", { method: "POST", body: { recipient_id: f.value, medicine_id: m.value } });
        if (!r.case || !r.case.case_id) out.replaceChildren(h("div", { class: "notice" }, r.message || "No shortage on the current evidence."));
        else { state.caseId = r.case.case_id; render(); }
      } catch (e) { out.replaceChildren(err(e)); }
    } }, "Check and open case")), out));
}

render();

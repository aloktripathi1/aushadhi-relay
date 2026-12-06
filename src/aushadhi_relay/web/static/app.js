// Aushadhi Relay console: no framework, no build step. Every string from the server is
// inserted as a text node, never parsed as markup, so record text cannot inject HTML.
const $ = (s) => document.querySelector(s);
const state = {
  token: sessionStorage.getItem("token"), user: null, lang: localStorage.getItem("lang") || "en",
  tab: "inbox", caseId: null, facilities: {}, medicines: {}, timer: null, health: null,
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
  for (const kid of kids.flat(Infinity)) if (kid != null && kid !== false) el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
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
const ago = (iso) => {
  const ms = Date.now() - Date.parse(iso);
  if (!Number.isFinite(ms) || ms < 0 || ms > 3 * 365 * 864e5) return when(iso); // synthetic clock may differ
  const m = Math.round(ms / 6e4);
  return m < 60 ? m + " min ago" : m < 1440 ? Math.round(m / 60) + " h ago" : Math.round(m / 1440) + " d ago";
};
const chip = (text, cls = "") => h("span", { class: "chip " + cls }, human(text));
const err = (e) => h("div", { class: "error", role: "alert" }, e.message || String(e));
const usd = (n) => "$" + (n < 0.01 ? n.toFixed(4) : n.toFixed(3));
const pct = (x) => Math.round(x * 100) + "%";

function toast(text) {
  const t = h("div", { class: "toast" }, text);
  $("#toasts").append(t);
  setTimeout(() => t.remove(), 4000);
}
const skeleton = (n = 3) => h("div", { "aria-busy": "true" }, Array.from({ length: n }, () => h("div", { class: "skeleton" })));

// ---------------------------------------------------------------- shell
function renderWho() {
  const w = $("#who");
  w.replaceChildren();
  const lang = h("div", { class: "lang", role: "group", "aria-label": "Language" },
    ...[["en", "EN"], ["hi", "हिं"]].map(([code, label]) =>
      h("button", { "aria-pressed": String(state.lang === code), onclick: () => { state.lang = code; localStorage.setItem("lang", code); render(); } }, label)));
  w.append(lang, ...(state.user ? [h("span", { class: "small" }, state.user.name), h("button", { class: "btn ghost", onclick: signOut }, "Sign out")] : []));
}

function renderCrumb(parts) {
  $("#crumb").replaceChildren(...parts.flatMap((p, i) => [...(i ? [h("span", { class: "muted" }, "/")] : []), typeof p === "string" ? h("span", {}, p) : p]));
}

function renderAgentStatus() {
  const a = state.health && state.health.agents;
  const box = $("#agentstatus");
  box.replaceChildren();
  if (!a) return;
  box.append(
    h("div", { class: "row" }, h("span", { class: "badge " + (a.enabled ? "ai" : "") }, a.enabled ? "AI agents on" : "AI agents off"),
      a.enabled ? h("span", { class: "tiny" }, a.mode) : null),
    h("div", { class: "tiny", style: "margin-top:6px" }, a.enabled
      ? "Agents explain and choose among verified options. They cannot approve."
      : "Running on deterministic rules alone."),
    a.models && a.models.length ? h("div", { class: "tiny mono", style: "margin-top:4px" }, a.models[0]) : null);
}

function signOut() {
  sessionStorage.removeItem("token"); state.token = null; state.user = null; state.caseId = null; state.tab = "inbox";
  clearInterval(state.timer); render();
}

function go(tab, caseId = null) { state.tab = tab; state.caseId = caseId; render(); }

function renderTabs(counts = {}) {
  const nav = $("#tabs");
  nav.hidden = !state.user;
  nav.replaceChildren();
  if (!state.user) return;
  const tabs = [["overview", "Overview"], ["inbox", "Inbox"], ["cases", "All cases"], ["chat", "Field Chat"], ["report", "Report a shortage"]];
  for (const [id, label] of tabs) {
    nav.append(h("button", { "aria-current": state.tab === id ? "page" : null, onclick: () => go(id) }, label,
      counts[id] ? h("span", { class: "count" }, counts[id]) : null));
  }
}

async function render() {
  clearInterval(state.timer);
  renderWho();
  const app = $("#app");
  try {
    if (!state.health) state.health = await api("/health").catch(() => null);
    renderAgentStatus();
    if (!state.token) { renderCrumb(["Sign in"]); await renderLogin(app); return; }
    if (!state.user) state.user = await api("/auth/me");
    if (!Object.keys(state.facilities).length) {
      for (const f of await api("/facilities")) state.facilities[f.id] = f;
      for (const m of await api("/medicines")) state.medicines[m.id] = m;
    }
    renderWho();
    const [inbox, chat] = await Promise.all([api("/inbox"), api("/chat")]);
    renderTabs({ inbox: inbox.length || 0, chat: chat.filter((m) => m.status === "open").length || 0 });
    if (state.caseId) await renderCase(app, state.caseId);
    else if (state.tab === "overview") await renderOverview(app, inbox);
    else if (state.tab === "inbox") { renderCrumb(["Inbox"]); renderCaseList(app, "Waiting for you", inbox, "Nothing needs your action right now.", true); }
    else if (state.tab === "cases") { renderCrumb(["All cases"]); renderCaseList(app, "All cases", await api("/cases"), "No cases yet. Report a shortage to start one."); }
    else if (state.tab === "chat") { renderCrumb(["Field Chat"]); renderChat(app, chat); }
    else { renderCrumb(["Report a shortage"]); renderReport(app); }
    state.timer = setInterval(() => { if (!document.hidden && !document.activeElement?.matches("input, textarea, select")) render(); }, 20000);
  } catch (e) { app.replaceChildren(err(e)); }
}

// ---------------------------------------------------------------- sign in
async function renderLogin(app) {
  const personas = await api("/auth/personas").catch(() => null);
  const a = state.health && state.health.agents;
  app.replaceChildren(h("div", { class: "hero" },
    h("h1", {}, "Medicine shortages, caught early and fixed by people."),
    h("p", { class: "lede" }, "Aushadhi Relay watches stock in a district's public health facilities, works out why a shortage is happening, and proposes a transfer plan. An officer with the right authority approves every transfer."),
    h("div", { class: "steps3" },
      h("div", { class: "step3 a" }, h("div", { class: "n" }, "1"), h("strong", {}, "AI proposes"), h("p", { class: "small muted" }, "Agents investigate the cause, read field notes and pick the best option from the verified list.")),
      h("div", { class: "step3 b" }, h("div", { class: "n" }, "2"), h("strong", {}, "Code verifies"), h("p", { class: "small muted" }, "Quantities, expiry, eligibility and approver rules are computed by deterministic code and re-checked independently.")),
      h("div", { class: "step3 c" }, h("div", { class: "n" }, "3"), h("strong", {}, "A human approves"), h("p", { class: "small muted" }, "Nothing moves until a named person with authority approves. Agents cannot approve, dispatch or close."))),
    h("div", { class: "card" },
      h("div", { class: "card-head" }, h("h2", {}, personas ? "Choose a demo role" : "Sign in"),
        a ? h("span", { class: "badge " + (a.enabled ? "ai" : "") }, a.enabled ? "AI agents on · " + a.mode : "AI agents off") : null),
      h("p", { class: "small muted" }, "All people, facilities and stock here are invented."),
      personas
        ? h("div", { class: "personas" }, personas.map((p) => h("button", { class: "persona", onclick: () => signIn(p.id) },
          h("strong", {}, p.name), h("div", { class: "small muted" }, human(p.role) + (p.facility_id ? " · " + fname(p.facility_id) : " · district")))))
        : passwordForm())));
}
function passwordForm() {
  const id = h("input", { placeholder: "user id", required: true, "aria-label": "User id" }), pw = h("input", { type: "password", placeholder: "password", "aria-label": "Password" });
  return h("form", { class: "row", onsubmit: (e) => { e.preventDefault(); signIn(id.value, pw.value); } }, id, pw, h("button", { class: "btn primary" }, "Sign in"));
}
async function signIn(userId, password) {
  try {
    const r = await api("/auth/login", { method: "POST", body: { user_id: userId, password } });
    state.token = r.token; sessionStorage.setItem("token", r.token); state.user = r.user; state.tab = "inbox"; state.caseId = null; render();
  } catch (e) { $("#app").prepend(err(e)); }
}

// ---------------------------------------------------------------- overview
async function renderOverview(app, inbox) {
  renderCrumb(["Overview"]);
  app.replaceChildren(skeleton(4));
  const s = await api("/stats");
  const kpi = (v, l, cls = "") => h("div", { class: "card kpi" }, h("div", { class: "v " + cls }, String(v)), h("div", { class: "l" }, l));
  const maxU = Math.max(1, ...Object.values(s.live_by_urgency));
  const bars = ["critical", "high", "medium", "low"].map((u) => h("div", { class: "bar" }, h("span", {}, human(u)),
    h("div", { class: "track" }, h("div", { class: "fill " + u, style: `width:${((s.live_by_urgency[u] || 0) / maxU) * 100}%` })), h("span", { class: "num" }, String(s.live_by_urgency[u] || 0))));
  const agents = state.health && state.health.agents;
  app.replaceChildren(
    h("h1", {}, "District overview"),
    h("p", { class: "muted" }, "What needs a person, and what the AI has been doing."),
    h("div", { class: "grid kpis" },
      kpi(inbox.length, "waiting for you", inbox.length ? "bad" : "ok"), kpi(s.live, "live cases"), kpi(s.cases, "cases in total"),
      kpi(s.ai.calls, "AI calls" + (s.ai.replayed ? ` (${s.ai.replayed} replayed)` : "")), kpi(usd(s.ai.cost_usd), "AI spend, synthetic demo")),
    h("div", { class: "layout", style: "margin-top:16px" },
      h("div", {}, h("div", { class: "card" }, h("div", { class: "card-head" }, h("h2", {}, "Live cases by urgency")), h("div", { class: "bars" }, bars)),
        h("div", { class: "card" }, h("div", { class: "card-head" }, h("h2", {}, "Cases by stage")),
          Object.keys(s.by_state).length ? h("div", { class: "row" }, Object.entries(s.by_state).map(([k, v]) => h("span", { class: "chip state-" + k }, `${human(k)} · ${v}`))) : h("p", { class: "muted small" }, "No cases yet."))),
      h("div", {}, h("div", { class: "card ai" }, h("div", { class: "card-head" }, h("h2", {}, "AI agents"), h("span", { class: "badge ai" }, agents && agents.enabled ? "on" : "off")),
        h("p", { class: "small" }, "Three agents work inside a bounded loop: an investigator reads the records and field notes, a planner chooses among options the rules already verified, and a communicator drafts a bilingual briefing."),
        h("div", { class: "safety" }, safetyChecks())))));
}

function safetyChecks() {
  return [["Agents cannot approve, dispatch or close a case.", true], ["Quantities and eligibility come from code, never the AI.", true],
    ["Every AI claim must cite a record it actually read.", true], ["If an agent fails, the rules take over and it is logged.", true]]
    .map(([t]) => h("div", { class: "check yes" }, h("span", { class: "g" }, "✓"), h("span", {}, t)));
}

// ---------------------------------------------------------------- case list
const age = (c) => ago(c.opened_at);
function caseRow(v, waiting) {
  const c = v.case;
  return h("button", { class: "case-item " + (c.urgency || ""), onclick: () => go(state.tab, c.case_id) },
    h("div", { class: "row spread" },
      h("strong", {}, mname(c.medicine_id) + " at " + fname(c.recipient_id)),
      h("div", { class: "row" }, c.urgency ? chip(c.urgency, c.urgency) : null, chip(c.state, "state-" + c.state))),
    h("div", { class: "small muted", style: "margin-top:4px" }, `Needs ${c.need_qty} units · opened ${age(c)}`),
    v.my_actions.length ? h("div", { class: "small", style: "margin-top:6px" }, h("span", { class: "badge human" }, waiting ? "waiting on you" : "you can act"), " ", v.my_actions.map(human).join(", ")) : null);
}
function renderCaseList(app, title, items, empty, waiting = false) {
  app.replaceChildren(h("h1", {}, title), h("p", { class: "muted" }, items.length ? `${items.length} case${items.length === 1 ? "" : "s"}` : ""),
    ...(items.length ? items.map((v) => caseRow(v, waiting))
      : [h("div", { class: "card empty" }, h("div", { class: "big" }, "✓"), h("p", {}, empty))]));
}

// ---------------------------------------------------------------- case detail
const NEEDS_REASON = new Set(["reject", "modify", "request_info", "facility_refutes", "source_stock_invalid", "transit_failed", "authorise_closure"]);
const BTN = { approve: "primary", confirm_dispatch: "primary", facility_confirms: "primary", confirm_receipt: "primary", mark_in_transit: "primary",
  reject: "danger", facility_refutes: "danger", authorise_closure: "danger" };
const STAGES = [["Detected", ["detected", "needs_verification", "triaged"]], ["Investigate", ["investigating"]], ["Sources", ["sourcing"]], ["Plan", ["planning", "replanning"]],
  ["Approval", ["awaiting_approval"], true], ["Dispatch", ["approved", "dispatched"]], ["In transit", ["in_transit"]], ["Received", ["received", "reconciled"]], ["Resolved", ["resolved"]]];

function pipeline(c) {
  const now = STAGES.findIndex(([, states]) => states.includes(c.state));
  const resolved = c.state === "resolved";
  return h("ol", { class: "pipeline", "aria-label": "Progress", style: "list-style:none;padding:0" }, STAGES.map(([label, , humanStep], i) =>
    h("li", { class: "st " + (resolved || i < now ? "done " : "") + (i === now && !resolved ? "now " : "") + (humanStep ? "human" : ""), "aria-current": i === now ? "step" : null },
      h("div", { class: "dot" }), label)));
}

async function renderCase(app, id) {
  const v = await api("/cases/" + id);
  const c = v.case, ins = v.insights || {};
  renderCrumb([h("a", { href: "#", style: "color:inherit", onclick: (e) => { e.preventDefault(); go(state.tab); } }, "Cases"), mname(c.medicine_id) + " · " + fname(c.recipient_id)]);
  const left = h("div", {}), right = h("div", {});
  left.append(headerCard(c, v, ins));
  if (v.plan) left.append(planCard(v.plan, ins));
  const ag = agentCard(ins, v);
  if (ag) left.append(ag);
  left.append(h("div", { class: "card" }, h("div", { class: "card-head" }, h("h2", {}, "Audit trail"), h("span", { class: "tiny muted" }, `${v.events.length} events, append-only`)),
    h("details", {}, h("summary", {}, "Show every recorded step"), timeline(v.events))));
  if (v.my_actions.length) right.append(actionsCard(c, v));
  else right.append(h("div", { class: "card human" }, h("h2", {}, "No action for you"), h("p", { class: "small muted" }, c.state === "resolved" ? "This case is resolved." : "This case is waiting on someone else, or on an automatic step.")));
  right.append(safetyCard(c, v), usageCard(v.usage));
  app.replaceChildren(h("div", { class: "layout" }, left, right));
}

function headerCard(c, v, ins) {
  const b = ins.briefing, hi = state.lang === "hi";
  return h("div", { class: "card brief" },
    h("div", { class: "card-head" }, h("h1", { style: "margin:0" }, mname(c.medicine_id) + " at " + fname(c.recipient_id)),
      h("div", { class: "row" }, c.urgency ? chip(c.urgency + " urgency", c.urgency) : null, chip(c.state, "state-" + c.state))),
    pipeline(c),
    b ? h("div", { style: "margin-top:12px" },
      h("div", { class: "row" }, h("span", { class: "badge " + (b.source === "agent" ? "ai" : "") }, b.source === "agent" ? "AI briefing" : "Standard summary"),
        h("span", { class: "tiny muted" }, b.source === "agent" ? "Check it against the verified plan below." : "AI was unavailable; this is the rules' own summary.")),
      h("h2", { style: "margin-top:8px;font-size:17px" }, hi ? b.headline_hi : b.headline_en), h("p", { class: "body" }, hi ? b.body_hi : b.body_en)) : null,
    h("div", { class: "numbers" },
      h("div", {}, h("div", { class: "v" }, String(c.need_qty)), h("div", { class: "l" }, "units needed")),
      v.plan ? h("div", {}, h("div", { class: "v" }, String(v.plan.total_qty)), h("div", { class: "l" }, "units proposed")) : null,
      h("div", {}, h("div", { class: "v", style: "font-size:16px" }, age(c)), h("div", { class: "l" }, "opened")),
      c.required_approver ? h("div", {}, h("div", { class: "v", style: "font-size:16px" }, human(c.required_approver)), h("div", { class: "l" }, c.approved_by ? "approved by " + c.approved_by : "must approve")) : null),
    h("div", { class: "tiny muted mono" }, c.case_id));
}

function planCard(p, ins) {
  const rows = p.lines.map((l) => h("tr", {}, h("td", {}, fname(l.source_id)), h("td", { class: "mono" }, l.batch_no), h("td", { class: "num" }, String(l.quantity)), h("td", {}, l.expiry)));
  const ok = p.verifier_violations.length === 0;
  const chosen = ins.plan_choice;
  return h("div", { class: "card" },
    h("div", { class: "card-head" }, h("h2", {}, `Proposed plan · ${human(p.kind)}`),
      h("span", { class: "badge " + (ok ? "ok" : "warn") }, ok ? "✓ independent check passed" : "✗ check failed")),
    h("table", {}, h("thead", {}, h("tr", {}, ["From", "Batch", "Units", "Expiry"].map((t, i) => h("th", { class: i === 2 ? "num" : "" }, t)))), h("tbody", {}, rows)),
    p.requires_verification.length ? h("div", { class: "notice warn" }, "Verify stock physically first at: " + p.requires_verification.map(fname).join(", ")) : null,
    h("h3", {}, "Checks run by code"),
    h("div", { class: "safety" }, [
      [ok, "Every quantity re-computed by a second, independent verifier"], [true, "Only batches that expire after the transfer window"],
      [!p.requires_verification.length, "Source stock does not need a physical check"], [true, `Approver chosen by rule ${p.approver_rule_id}`]]
      .map(([yes, t]) => h("div", { class: "check " + (yes ? "yes" : "warn") }, h("span", { class: "g" }, yes ? "✓" : "!"), h("span", {}, t)))),
    h("h3", {}, "Trade-offs"), h("ul", { style: "margin:0;padding-left:18px" }, p.tradeoffs.map((t) => h("li", { class: "small" }, t))),
    chosen && chosen.options && chosen.options.length > 1 ? optionCompare(chosen) : null,
    h("p", { class: "tiny muted" }, `Approver rule ${p.approver_rule_id}: ${p.approver_rule}`));
}

// The planner's choice next to the rules' default. Both come from the same verified option list.
function optionCompare(pc) {
  return h("div", {}, h("h3", {}, "Options the rules verified"),
    h("table", { class: "opt" }, h("thead", {}, h("tr", {}, ["Option", "Units", "From", ""].map((t, i) => h("th", { class: i === 1 ? "num" : "" }, t)))),
      h("tbody", {}, pc.options.map((o) => h("tr", {}, h("td", { class: o.option_id === pc.option_id ? "pick" : "" }, o.option_id), h("td", { class: "num" }, String(o.units)),
        h("td", {}, (o.source_ids || []).map(fname).join(" + ")),
        h("td", {}, o.rank === 1 ? h("span", { class: "badge tag" }, "rules' default") : null, o.option_id === pc.option_id ? h("span", { class: "badge ai tag" }, "AI chose") : null))))));
}

// Everything the agents did, in order, with the evidence they cited. Always labelled as advisory.
function agentCard(ins, v) {
  const inv = ins.investigation, pc = ins.plan_choice, fb = ins.agent_fallback;
  if (!inv && !pc && !fb) return null;
  const sections = [];
  if (inv) sections.push(h("div", { class: "agent" },
    h("div", { class: "who" }, h("span", { class: "badge ai" }, "Investigator"), `Why it happened: ${human(inv.root_cause)}`,
      h("span", { class: "row", style: "gap:6px" }, h("span", { class: "meter", title: "confidence" }, h("i", { style: `width:${pct(inv.confidence)}` })), h("span", { class: "tiny muted" }, pct(inv.confidence) + " confident"))),
    h("p", { class: "small" }, inv.summary), evidenceChips(inv.evidence, inv.trace), traceList(inv.trace)));
  if (pc) sections.push(h("div", { class: "agent" },
    h("div", { class: "who" }, h("span", { class: "badge ai" }, "Planner"), `Chose option ${pc.option_id}` + (pc.chosen_rank > 1 ? `, not the rules' default (${pc.rules_first_choice})` : ", the rules' default")),
    h("p", { class: "small" }, pc.rationale), (pc.concerns || []).map((t) => h("div", { class: "small" }, h("span", { class: "bad" }, "⚠ "), t)), evidenceChips(pc.evidence, inv && inv.trace)));
  if (fb) sections.push(h("div", { class: "notice warn small" }, `The ${fb.agent} step was skipped (${human(fb.reason)}). The deterministic rules were used instead, and this was recorded.`));
  return h("div", { class: "card ai" }, h("div", { class: "card-head" }, h("h2", {}, "Agent activity"), h("span", { class: "badge ai" }, "AI · advisory only")), sections);
}

function evidenceChips(evidence, trace) {
  if (!evidence || !evidence.length) return null;
  const open = h("div", {});
  return h("div", {}, evidence.map((e) => h("div", { class: "small", style: "margin:4px 0" },
    "• " + e.claim + " ",
    h("button", { class: "ref", title: "Show what the agent read", onclick: () => {
      const hit = (trace || []).find((t) => String(t.result).includes(String(e.ref).split(":").pop()));
      open.replaceChildren(h("pre", { class: "src" }, hit ? `${hit.tool}(${JSON.stringify(hit.args)})\n${hit.result}` : "This reference was read during the run; its text is in the audit trail."));
    } }, e.ref))), open);
}

function traceList(trace) {
  if (!trace || !trace.length) return null;
  return h("details", { style: "margin-top:6px" }, h("summary", {}, `${trace.length} tool call${trace.length === 1 ? "" : "s"} the agent made`),
    trace.map((t) => h("details", { class: "tool" }, h("summary", {}, h("code", {}, t.tool), " ", h("span", { class: "mono muted" }, JSON.stringify(t.args)), t.failed ? h("span", { class: "bad" }, " failed") : null),
      h("pre", { class: "src" }, String(t.result)))));
}

function safetyCard(c, v) {
  const ok = !v.plan || v.plan.verifier_violations.length === 0;
  return h("div", { class: "card" }, h("h2", {}, "How this was kept safe"), h("div", { class: "safety", style: "margin-top:8px" }, [
    ["AI proposed. It cannot approve, dispatch or close.", true], ["Code computed every quantity and eligibility.", true],
    ["A second verifier re-checked the plan.", ok], [c.approved_by ? `Approved by ${c.approved_by}.` : "A person with authority still has to decide.", !!c.approved_by]]
    .map(([t, yes]) => h("div", { class: "check " + (yes ? "yes" : "no") }, h("span", { class: "g" }, yes ? "✓" : "○"), h("span", {}, t)))));
}

function usageCard(u) {
  if (!u || !u.calls) return null;
  return h("div", { class: "card" }, h("h2", {}, "AI usage on this case"),
    h("div", { class: "numbers" }, [["calls", u.calls], ["tokens", u.tokens.toLocaleString()], ["cost", usd(u.cost_usd)], ["replayed", u.replayed]]
      .map(([l, v]) => h("div", {}, h("div", { class: "v", style: "font-size:18px" }, String(v)), h("div", { class: "l" }, l)))));
}

function actionsCard(c, v) {
  const reason = h("textarea", { placeholder: "Reason (required for reject, modify, more information, refute, close)", "aria-label": "Reason" });
  const msg = h("div", {});
  const normal = v.my_actions.filter((a) => a !== "confirm_receipt");
  const post = async (action, payload = {}, btn = null) => {
    msg.replaceChildren();
    if (btn) btn.disabled = true;
    try {
      await api(`/cases/${c.case_id}/actions`, { method: "POST", body: { action, reason: reason.value, payload } });
      toast(human(action) + " recorded");
      render();
    } catch (e) { msg.replaceChildren(err(e)); if (btn) btn.disabled = false; }
  };
  const receipt = v.my_actions.includes("confirm_receipt") ? receiptForm(v.plan, post) : null;
  const buttons = normal.map((a) => { const b = h("button", { class: "btn " + (BTN[a] || "") }, human(a)); b.addEventListener("click", () => post(a, {}, b)); return b; });
  return h("div", { class: "card human decision" }, h("div", { class: "card-head" }, h("h2", {}, "Your decision"), h("span", { class: "badge human" }, human(state.user.role))),
    h("p", { class: "small muted" }, "Decisions are recorded under your name."),
    normal.some((a) => NEEDS_REASON.has(a)) ? reason : null, h("div", { class: "btns" }, buttons), receipt, msg);
}

function receiptForm(plan, post) {
  const lines = plan ? plan.lines : [{ batch_no: "", quantity: 0 }];
  const inputs = lines.map((l) => ({ batch: h("input", { value: l.batch_no, "aria-label": "Batch" }), qty: h("input", { type: "number", min: "0", value: l.quantity, "aria-label": "Quantity received" }) }));
  return h("div", { style: "margin-top:12px" }, h("h3", {}, "Confirm what actually arrived"),
    inputs.map((i) => h("div", { class: "row", style: "margin-bottom:6px" }, i.batch, i.qty)),
    h("button", { class: "btn primary", onclick: () => post("confirm_receipt", { lines: inputs.map((i) => ({ batch_no: i.batch.value, quantity: parseInt(i.qty.value || "0", 10) })) }) }, "Confirm receipt"));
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
    if (p.kind === "investigation") bits.push(`AI analysis: ${human(p.root_cause)} (${pct(p.confidence)}). ${p.summary}`);
    else if (p.kind === "plan_choice") bits.push(`AI planner chose ${p.option_id}: ${p.rationale}`);
    else if (p.kind === "briefing") bits.push(p.headline_en);
    else if (p.kind === "agent_fallback") bits.push(`${p.agent} unavailable: ${p.reason}`);
  }
  if (e.action === "confirm_receipt") bits.push(`Received ${p.received_qty} units.`);
  return bits.filter(Boolean);
}
function timeline(events) {
  return h("ul", { class: "timeline", style: "margin-top:10px" }, events.map((e) => {
    const kind = e.actor.kind === "human" ? "human" : e.action === "annotate" ? "agent" : "system";
    const lines = describe(e);
    return h("li", { class: kind },
      h("span", { class: "pin" }, kind === "human" ? "P" : kind === "agent" ? "AI" : "·"),
      h("div", {}, h("strong", {}, human(e.action)), " ", h("span", { class: "muted small" }, `→ ${human(e.to_state)} · ${when(e.at)} · ${e.actor.kind === "human" ? e.actor.id + (e.actor.role ? " (" + human(e.actor.role) + ")" : "") : e.actor.kind}`)),
      e.reason ? h("div", { class: "small" }, "“" + e.reason + "”") : null,
      lines.length ? h("div", { class: "small" }, lines.map((t) => h("div", {}, t))) : null,
      e.evidence_refs.length ? h("div", { class: "mono muted" }, e.evidence_refs.join("  ")) : null,
      h("div", { class: "mono muted" }, `#${e.seq} · ${e.rule_version}`));
  }));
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
  app.replaceChildren(h("h1", {}, "Field Chat"), h("p", { class: "muted" }, "A simulated WhatsApp-style channel for people in the field."),
    h("div", { class: "phone" },
      h("div", { class: "phone-head" }, h("strong", {}, "Aushadhi Relay"), h("span", { class: "small" }, state.user.name.split(",")[0])), body),
    h("p", { class: "small muted", style: "text-align:center" }, "Replies are the same decisions as the console buttons, recorded under your name."));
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
  const go_ = h("button", { class: "btn primary" }, "Check and open case");
  go_.addEventListener("click", async () => {
    go_.disabled = true;
    out.replaceChildren(h("div", { class: "notice row" }, h("span", { class: "spinner", "aria-hidden": "true" }),
      state.health && state.health.agents && state.health.agents.enabled ? "Checking stock records. Agents are investigating the cause and reading field notes…" : "Checking stock records and usage…"));
    try {
      const r = await api("/cases/detect", { method: "POST", body: { recipient_id: f.value, medicine_id: m.value } });
      if (!r.case || !r.case.case_id) { out.replaceChildren(h("div", { class: "notice" }, r.message || "No shortage on the current evidence.")); go_.disabled = false; }
      else { toast("Case opened"); go("cases", r.case.case_id); }
    } catch (e) { out.replaceChildren(err(e)); go_.disabled = false; }
  });
  app.replaceChildren(h("div", { class: "card", style: "max-width:560px" }, h("h1", {}, "Report a shortage"),
    h("p", { class: "muted" }, "The system checks the stock records and usage first. If there is no real shortage it says so and opens nothing."),
    h("label", {}, "Facility"), f, h("label", {}, "Medicine"), m, h("div", { style: "margin-top:14px" }, go_), out));
}

render();

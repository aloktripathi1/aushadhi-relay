/* @ds-bundle: {"format":4,"namespace":"Relay","components":[{"name":"Button"},{"name":"Badge"},{"name":"StatTile"},{"name":"CoverGauge"},{"name":"ProvenanceRail"},{"name":"TriageTable"},{"name":"DecisionBar"},{"name":"Briefing"},{"name":"TransferPlan"},{"name":"DistrictMap"},{"name":"Timeline"},{"name":"ConfirmDialog"},{"name":"AppShell"}]} */
(function () {
  var React = window.React, h = React.createElement, useState = React.useState;
  var cx = function () { return Array.prototype.filter.call(arguments, Boolean).join(" "); };

  /* icons -------------------------------------------------------- */
  var PATHS = {
    inbox: "M3 13l3-8h12l3 8v6H3z M3 13h5l1.5 2.5h5L16 13h5", list: "M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01",
    plus: "M12 5v14M5 12h14", chat: "M4 5h16v11H9l-5 4z", home: "M4 11l8-7 8 7v9H4z", map: "M9 4l-6 2v14l6-2 6 2 6-2V4l-6 2z M9 4v14 M15 6v14",
    chart: "M4 20V4 M4 20h16 M8 16v-5 M12 16V8 M16 16v-3", shield: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z", check: "M5 12.5l4.5 4.5L19 7",
    x: "M6 6l12 12M18 6L6 18", spark: "M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z", clock: "M12 7v5l3 2 M12 3a9 9 0 100 18 9 9 0 000-18z",
    user: "M12 12a4 4 0 100-8 4 4 0 000 8z M4 21c0-4 4-6 8-6s8 2 8 6", arrow: "M5 12h14M13 6l6 6-6 6", search: "M11 4a7 7 0 100 14 7 7 0 000-14z M16.5 16.5L21 21",
    alert: "M12 4l9 16H3z M12 10v4 M12 17h.01", lock: "M6 11h12v9H6z M8 11V8a4 4 0 018 0v3", truck: "M2 6h12v10H2z M14 9h4l3 3v4h-7z M6 19a1.5 1.5 0 100-3 1.5 1.5 0 000 3z M17 19a1.5 1.5 0 100-3 1.5 1.5 0 000 3z",
    chevron: "M9 6l6 6-6 6", code: "M8 7l-5 5 5 5M16 7l5 5-5 5"
  };
  function Icon(p) {
    var s = p.size || 18;
    return h("svg", { className: "rl-icon", viewBox: "0 0 24 24", width: s, height: s, fill: "none", stroke: "currentColor", strokeWidth: 1.9, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": "true" },
      h("path", { d: PATHS[p.name] || "" }));
  }
  function Glyph(p) { /* urgency shape: diamond, triangle, disc, ring. Colour is never the only signal. */
    var c = p.level;
    return h("svg", { className: "rl-icon", viewBox: "0 0 16 16", width: 12, height: 12, "aria-hidden": "true", style: { verticalAlign: "-1px" } },
      c === "critical" ? h("path", { d: "M8 1l7 7-7 7-7-7z", fill: "currentColor" }) :
      c === "high" ? h("path", { d: "M8 1.5l7 12.5H1z", fill: "currentColor" }) :
      c === "medium" ? h("circle", { cx: 8, cy: 8, r: 6, fill: "currentColor" }) :
      h("circle", { cx: 8, cy: 8, r: 5, fill: "none", stroke: "currentColor", strokeWidth: 2 }));
  }
  var WORD = { critical: "Critical", high: "High", medium: "Medium", low: "Low", overdue: "Overdue", ok: "OK", verified: "Verified", ai: "AI proposed", human: "Person approves" };

  /* primitives --------------------------------------------------- */
  function Button(p) {
    var variant = p.variant || "secondary";
    return h("button", Object.assign({ type: "button", className: cx("rl-btn", variant !== "secondary" && variant, p.size === "sm" && "sm", p.className), disabled: p.disabled, onClick: p.onClick, "aria-label": p["aria-label"] }, p.attrs || {}),
      p.icon ? h(Icon, { name: p.icon, size: 16 }) : null, p.children);
  }
  function Badge(p) {
    var t = p.tone || "low";
    var lead = ["critical", "high", "medium", "low"].indexOf(t) > -1 ? h(Glyph, { level: t }) :
      t === "overdue" ? h(Icon, { name: "clock", size: 13 }) : t === "ok" ? h(Icon, { name: "check", size: 13 }) :
      t === "verified" ? h(Icon, { name: "check", size: 13 }) : t === "ai" ? h(Icon, { name: "spark", size: 13 }) :
      t === "human" ? h(Icon, { name: "user", size: 13 }) : null;
    return h("span", { className: cx("rl-badge", t, p.className) }, lead, p.children || WORD[t] || t);
  }
  function StatTile(p) {
    return h("div", { className: cx("rl-stat", p.tone) }, h("div", { className: "v" }, p.value), h("div", { className: "l" }, p.label),
      p.note ? h("div", { className: "d" }, p.tone === "alert" ? h(Icon, { name: "alert", size: 14 }) : null, p.note) : null);
  }

  /* cover gauge: the one number that drives urgency --------------- */
  function levelFor(days) { return days < 3 ? "critical" : days < 7 ? "medium" : "ok"; }
  function CoverGauge(p) {
    var target = p.target || 30, days = p.days, lvl = levelFor(days), pct = Math.max(2, Math.min(100, days / target * 100));
    var z1 = (3 / target * 100) + "%", z2 = (4 / target * 100) + "%";
    var word = lvl === "critical" ? "Critical: under 3 days" : lvl === "medium" ? "Low: under 7 days" : "Enough cover";
    var bar = h("div", { className: "rl-gauge-bar", style: { "--z1": z1, "--z2": z2 }, role: "img", "aria-label": days.toFixed(1) + " days of cover left, target " + target }, h("i"), h("i"), h("i"),
      h("div", { className: "rl-gauge-fill", style: { width: pct + "%" } }), h("div", { className: "rl-gauge-pin", style: { left: pct + "%" } }));
    if (p.mini) return h("div", { className: cx("rl-gauge mini", lvl) }, h("div", { className: "rl-row rl-spread" }, h("b", null, days.toFixed(1) + " days"), h("span", { className: "rl-muted rl-sm" }, "of " + target)), bar);
    return h("div", { className: cx("rl-gauge", lvl) },
      h("div", { className: "rl-gauge-top" }, h("span", { className: "n" }, days.toFixed(1)), h("span", { className: "rl-muted" }, "days of cover left"),
        h(Badge, { tone: lvl === "ok" ? "ok" : lvl }, word)),
      bar,
      h("div", { className: "rl-gauge-scale" }, h("span", null, "0"), h("span", null, "3"), h("span", null, "7"), h("span", null, "target " + target + " days")),
      p.perDay ? h("div", { className: "rl-muted rl-sm" }, "Uses about " + p.perDay + " units a day") : null);
  }

  /* who did what: AI proposes, code verifies, a person approves --- */
  function ProvenanceRail(p) {
    var ICON = { ai: "spark", code: "check", human: "user" };
    var STATE = { done: "Done", now: "Waiting", pending: "Not yet" };
    return h("ol", { className: "rl-prov", "aria-label": "Who did what" }, p.steps.map(function (s, i) {
      return h("li", { key: i, className: cx(s.actor, s.state) },
        h("span", { className: "dot" }, h(Icon, { name: s.state === "done" && s.actor === "human" ? "check" : ICON[s.actor], size: 16 })),
        h("div", null, h("div", { className: "rl-row rl-spread" }, h("span", { className: "who" }, s.title), h("span", { className: "state", style: { color: s.state === "now" ? "var(--human)" : "var(--ink-muted)" } }, STATE[s.state])),
          h("div", { className: "rl-muted rl-sm" }, s.detail)));
    }));
  }

  /* triage table -------------------------------------------------- */
  function TriageTable(p) {
    var rows = p.rows || [];
    return h("div", { className: "rl-table", role: "table", "aria-label": p.label || "Cases" },
      h("div", { className: "rl-trow head", role: "row" }, ["Urgency", "Medicine and place", "Days of cover", "Need", "Waiting on", ""].map(function (c, i) {
        return h("span", { key: i, className: cx("rl-label", i === 2 && "hide-sm", i === 3 && "hide-md hide-sm", i === 4 && "hide-sm"), style: i === 3 ? { textAlign: "right" } : null, role: "columnheader" }, c);
      })),
      rows.map(function (r) {
        return h("button", { key: r.id, type: "button", role: "row", className: cx("rl-trow", p.selected === r.id && "sel"), onClick: function () { p.onSelect && p.onSelect(r.id); } },
          h("span", { className: "rl-row", style: { flexWrap: "wrap" } }, h(Badge, { tone: r.urgency }), r.overdue ? h(Badge, { tone: "overdue" }) : null),
          h("span", null, h("div", { className: "t1" }, r.medicine), h("div", { className: "rl-muted rl-sm" }, r.facility + " · " + r.state)),
          h("span", { className: "hide-sm" }, h(CoverGauge, { mini: true, days: r.days, target: r.target || 30 })),
          h("span", { className: "num hide-md hide-sm" }, r.need),
          h("span", { className: "rl-sla hide-sm" }, h("b", { className: r.overdue ? "late" : null }, r.waiting), h("span", { className: "rl-muted" }, r.sla)),
          h("span", null, r.mine ? h("span", { className: "rl-badge human" }, h(Icon, { name: "user", size: 13 }), "Your turn") : h(Icon, { name: "chevron", size: 16 })));
      }));
  }

  /* decision bar: the case header and the approval in one place ---- */
  function DecisionBar(p) {
    return h("section", { className: "rl-decision", "aria-label": "Decision" },
      h("div", { className: "rl-decision-top" },
        h("div", { className: "rl-row rl-wrap" }, h(Badge, { tone: p.urgency }), p.overdue ? h(Badge, { tone: "overdue" }) : null, h("span", { className: "rl-badge low" }, p.state), h("span", { className: "rl-mono rl-muted" }, p.caseId)),
        h("h1", null, p.title), h("div", { className: "rl-muted" }, p.subtitle)),
      h("div", { className: "rl-facts" }, p.facts.map(function (f, i) {
        return h("div", { key: i }, h("div", { className: "rl-label" }, f.label), h("div", { className: "v" }, f.value), f.note ? h("div", { className: "rl-muted rl-sm" }, f.note) : null);
      })),
      p.mine ? h("div", { className: "rl-decision-act" },
        h("div", null, h("b", null, "Your decision"), h("div", { className: "rl-sm rl-muted" }, p.actHint)),
        h("div", { className: "rl-row rl-wrap" }, h(Button, { variant: "ghost", onClick: p.onAsk }, "Ask a question"), h(Button, { variant: "danger", onClick: p.onReject }, "Reject"), h(Button, { variant: "approve", icon: "check", onClick: p.onApprove }, "Review and approve"))) :
        h("div", { className: "rl-decision-act", style: { background: "var(--surface-sunken)" } }, h("span", { className: "rl-row" }, h(Icon, { name: "lock", size: 16 }), h("span", { className: "rl-sm" }, p.lockedHint || "Waiting on someone else. You can read everything but cannot act."))));
  }

  /* AI briefing with cited records -------------------------------- */
  function Briefing(p) {
    var open = useState(null), sel = open[0], setSel = open[1];
    var parts = p.parts.map(function (x, i) {
      return typeof x === "string" ? h("span", { key: i }, x) : h("button", { key: i, type: "button", className: "rl-cite", "aria-label": "Show record " + x.ref, onClick: function () { setSel(sel === x.ref ? null : x.ref); } }, x.ref);
    });
    var src = (p.sources || []).filter(function (s) { return !sel || s.ref === sel; });
    return h("section", { className: "rl-brief", "aria-label": "AI briefing" },
      h("div", { className: "rl-row rl-spread rl-wrap" }, h(Badge, { tone: "ai" }, "AI briefing"), h("span", { className: "rl-sm rl-muted" }, "Check it against the verified plan below")),
      h("h2", null, p.headline), h("p", null, parts),
      h("div", { className: "rl-sources" }, src.map(function (s) { return h("span", { key: s.ref, className: "rl-source" }, h("span", { className: "rl-mono", style: { color: "var(--ai)" } }, s.ref), s.label); })));
  }

  /* transfer plan: legs and verified options ------------------------ */
  function TransferPlan(p) {
    var st = useState(p.selected || (p.options && p.options[0] && p.options[0].id)), sel = st[0], setSel = st[1];
    return h("div", { className: "rl-grid" },
      h("div", { className: "rl-legs" }, p.legs.map(function (l, i) {
        return h("div", { key: i, className: "rl-leg" }, h("div", { className: "q" }, l.qty, h("small", null, "units")),
          h("div", null, h("div", { style: { fontWeight: 650 } }, l.from, " ", h(Icon, { name: "arrow", size: 14 }), " ", l.to), h("div", { className: "rl-muted rl-sm" }, "Batch ", h("span", { className: "rl-mono" }, l.batch), " · expires " + l.expiry + " · about " + l.km + " km straight line")),
          h(Badge, { tone: l.expiryWarn ? "medium" : "verified" }, l.expiryWarn ? "Expires soon" : "Rules verified"));
      })),
      p.options ? h("div", { role: "radiogroup", "aria-label": "Verified options", className: "rl-opts" }, p.options.map(function (o) {
        return h("button", { key: o.id, type: "button", role: "radio", "aria-checked": String(sel === o.id), className: "rl-opt", onClick: function () { setSel(o.id); p.onSelect && p.onSelect(o.id); } },
          h("span", { className: "rl-radio" }), h("span", null, h("div", { style: { fontWeight: 650 } }, o.name), h("div", { className: "rl-muted rl-sm" }, o.detail)),
          o.picked ? h(Badge, { tone: "ai" }, "AI chose this") : h(Badge, { tone: "verified" }, "Verified"));
      })) : null);
  }

  /* schematic district map (invented geography) -------------------- */
  function DistrictMap(p) {
    var f = p.facilities, by = {}; f.forEach(function (x) { by[x.id] = x; });
    var W = 600, H = 320;
    var grid = []; for (var gx = 50; gx < W; gx += 50) grid.push(h("line", { key: "x" + gx, className: "grid", x1: gx, y1: 0, x2: gx, y2: H })); for (var gy = 40; gy < H; gy += 40) grid.push(h("line", { key: "y" + gy, className: "grid", x1: 0, y1: gy, x2: W, y2: gy }));
    var routes = (p.routes || []).map(function (r, i) {
      var a = by[r.from], b = by[r.to], mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2 - 26;
      return h("path", { key: "r" + i, className: cx("route", r.kind === "alt" && "alt"), d: "M" + a.x + " " + a.y + " Q" + mx + " " + my + " " + b.x + " " + b.y });
    });
    var pts = f.map(function (x) {
      var live = p.live && p.live[x.id], cls = x.id === p.recipient ? "dst" : (p.sources || []).indexOf(x.id) > -1 ? "src" : x.type === "warehouse" ? "hub" : "";
      return h("g", { key: x.id, onClick: p.onPick ? function () { p.onPick(x.id); } : null, style: p.onPick ? { cursor: "pointer" } : null },
        live ? h("circle", { className: "pulse", cx: x.x, cy: x.y, r: 20 }) : null,
        x.type === "warehouse" ? h("rect", { className: cx("fac", cls), x: x.x - 9, y: x.y - 9, width: 18, height: 18, rx: 3 }) : x.type === "chc" ? h("path", { className: cx("fac", cls), d: "M" + x.x + " " + (x.y - 11) + " L" + (x.x + 11) + " " + x.y + " L" + x.x + " " + (x.y + 11) + " L" + (x.x - 11) + " " + x.y + "Z" }) : h("circle", { className: cx("fac", cls), cx: x.x, cy: x.y, r: 9 }),
        h("text", { className: "tx", x: x.x, y: x.y + 28, textAnchor: "middle" }, x.name));
    });
    return h("div", null, h("svg", { className: "rl-map", viewBox: "0 0 " + W + " " + H, role: "img", "aria-label": p.label || "District map, schematic" }, grid, routes, pts),
      h("div", { className: "rl-row rl-wrap rl-sm rl-muted", style: { marginTop: 8, gap: 16 } },
        h("span", null, "Square: warehouse"), h("span", null, "Diamond: CHC"), h("span", null, "Circle: PHC"),
        (p.routes || []).some(function (r) { return r.kind !== "alt"; }) ? h("span", null, "Solid line: proposed route") : null,
        (p.routes || []).some(function (r) { return r.kind === "alt"; }) ? h("span", null, "Dashed: other verified option") : null,
        p.live ? h("span", null, "Pulse: live shortage") : null));
  }

  /* audit trail ------------------------------------------------------ */
  function Timeline(p) {
    return h("ol", { className: "rl-time", "aria-label": "Audit trail" }, p.events.map(function (e, i) {
      return h("li", { key: i, className: e.actor }, h("time", null, e.time), h("i"), h("div", null, h("div", { style: { fontWeight: 600 } }, e.title), e.detail ? h("div", { className: "rl-muted rl-sm" }, e.detail) : null));
    }));
  }

  /* approval dialog -------------------------------------------------- */
  function ConfirmDialog(p) {
    var st = useState(false), ack = st[0], setAck = st[1];
    return h("div", { className: "rl-scrim" }, h("div", { className: "rl-dialog", role: "dialog", "aria-modal": "true", "aria-labelledby": "rl-dlg-t" },
      h("header", null, h("div", { className: "rl-label" }, "Final step"), h("h2", { id: "rl-dlg-t", className: "rl-serif", style: { fontSize: 22, lineHeight: "28px", fontWeight: 600 } }, p.title)),
      h("div", { className: "body" }, h("p", { className: "rl-muted" }, p.lead),
        h("div", { className: "rl-sum" }, p.lines.map(function (l, i) { return h("div", { key: i }, h("span", { className: "rl-muted" }, l[0]), h("b", null, l[1])); })),
        h("label", { className: "rl-check" }, h("input", { type: "checkbox", checked: ack, onChange: function (e) { setAck(e.target.checked); } }), h("span", null, p.ack))),
      h("footer", null, h(Button, { variant: "ghost", onClick: p.onCancel }, "Go back"), h(Button, { variant: "approve", icon: "check", disabled: !ack, onClick: p.onConfirm }, p.confirmLabel || "Approve transfer"))));
  }

  /* app shell -------------------------------------------------------- */
  function AppShell(p) {
    var lang = p.lang || "en";
    return h("div", { className: "rl", lang: lang }, h("div", { className: "rl-shell", style: { minHeight: p.minHeight || "100vh" } },
      h("aside", { className: "rl-rail", "aria-label": "Main" },
        h("div", { className: "rl-brand" }, h("span", { className: "rl-mark" }, h(Icon, { name: "plus", size: 20 })), h("span", null, h("b", null, "Aushadhi Relay"), h("small", null, "Medicine supply decisions"))),
        h("nav", { className: "rl-nav", "aria-label": "Sections" }, p.nav.map(function (g, gi) {
          return h(React.Fragment, { key: gi }, h("div", { className: "rl-label" }, g.label), g.items.map(function (it) {
            return h("button", { key: it.id, type: "button", "aria-current": p.active === it.id ? "page" : null, onClick: function () { p.onNav && p.onNav(it.id); } }, h(Icon, { name: it.icon }), h("span", { style: { flex: 1 } }, it.label), it.count ? h("span", { className: "rl-count" }, it.count) : null);
          }));
        })),
        h("div", { className: "rl-rail-foot" }, h(Badge, { tone: "ai" }, "AI agents on"), h("div", { style: { marginTop: 6 } }, "Agents explain and choose among verified options. They cannot approve."))),
      h("div", { className: "rl-main-col" },
        h("header", { className: "rl-top" }, h("div", { className: "rl-crumb" }, (p.crumb || []).map(function (c, i) { return h(React.Fragment, { key: i }, i ? h("span", { className: "rl-muted" }, "/") : null, h("span", { className: i < p.crumb.length - 1 ? "rl-muted" : null }, c)); })),
          h("div", { className: "rl-row" }, h(Button, { variant: "ghost", size: "sm", icon: "search" }, "Search or jump to  Ctrl K"),
            h("div", { className: "rl-lang", role: "group", "aria-label": "Language" }, h("button", { type: "button", "aria-pressed": String(lang === "en"), onClick: function () { p.onLang && p.onLang("en"); } }, "EN"), h("button", { type: "button", "aria-pressed": String(lang === "hi"), onClick: function () { p.onLang && p.onLang("hi"); } }, "हिं")),
            p.user ? h("div", { className: "rl-row", style: { gap: 10 } }, h("span", { className: "rl-avatar" }, p.user.initials), h("div", { style: { lineHeight: "16px" } }, h("div", { style: { fontWeight: 600, fontSize: 13 } }, p.user.name), h("div", { className: "rl-muted", style: { fontSize: 12 } }, p.user.role))) : null)),
        h("main", { className: "rl-page", id: "app" }, p.children),
        h("footer", { className: "rl-foot" }, h("span", { className: "rl-badge low" }, "Synthetic data"), h("span", null, "Decision support only. A person with authority approves every transfer. All people, stock and rules shown here are invented.")))));
  }

  /* sign-in ---------------------------------------------------------- */
  function SignIn(p) {
    return h("div", { className: "rl", lang: "en" }, h("div", { className: "rl-auth", style: { minHeight: p.minHeight || "100vh" } },
      h("section", { className: "rl-auth-brand", "aria-label": "About" },
        h("div", { className: "rl-row" }, h("span", { className: "rl-mark" }, h(Icon, { name: "plus", size: 20 })), h("b", null, "Aushadhi Relay")),
        h("h1", null, "Medicine shortages, caught early and decided by people."),
        h("p", null, "Watches stock across a district's public health facilities, works out why a shortage is happening and proposes a transfer plan. An officer with the right authority approves every transfer."),
        h("ul", { className: "rl-trust" }, [["1", "AI proposes", "Agents investigate the cause and choose among options the rules already verified."], ["2", "Code verifies", "Quantities, expiry, eligibility and approver rules come from deterministic code."], ["3", "A person approves", "Nothing moves until a named person approves. Agents cannot approve, dispatch or close."]].map(function (x) {
          return h("li", { key: x[0] }, h("span", { className: "n" }, x[0]), h("div", null, h("b", null, x[1]), x[2]));
        }))),
      h("section", { className: "rl-auth-panel", "aria-label": "Sign in" },
        h("div", null, h("h2", { className: "rl-serif", style: { fontSize: 26, lineHeight: "32px", fontWeight: 600 } }, "Sign in"), h("p", { className: "rl-muted", style: { marginTop: 4 } }, "Use the Google account your district officer added. What you may do is set by your administrator.")),
        h(Button, { variant: "primary", className: "lg" }, "Continue with Google"),
        h("div", { className: "rl-label", style: { textAlign: "center" } }, "or choose a demo role"),
        h("div", { className: "rl-grid", style: { gap: 8 } }, p.roles.map(function (r) {
          return h("button", { key: r.id, type: "button", className: "rl-role", onClick: function () { p.onPick && p.onPick(r.id); } }, h("span", { className: "rl-avatar" }, r.initials), h("span", null, h("b", null, r.name), h("div", { className: "rl-muted rl-sm" }, r.role + " · " + r.place)), h(Icon, { name: "chevron", size: 16 }));
        })),
        h("p", { className: "rl-muted rl-sm" }, "Demo only: all people, facilities and stock here are invented."))));
  }

  /* sample data (all invented) ---------------------------------------- */
  var demo = {
    facilities: [
      { id: "wh-01", name: "District Warehouse", type: "warehouse", x: 190, y: 150 }, { id: "chc-01", name: "Kalyanpur CHC", type: "chc", x: 340, y: 80 },
      { id: "phc-01-01", name: "Rampur PHC", type: "phc", x: 480, y: 220 }, { id: "phc-01-02", name: "Bhagwanpur PHC", type: "phc", x: 90, y: 250 }, { id: "phc-01-03", name: "Nayagaon PHC", type: "phc", x: 350, y: 260 }
    ],
    roles: [
      { id: "sd", initials: "SD", name: "Sunita Devi", role: "Facility incharge", place: "phc-01-01" }, { id: "rv", initials: "DR", name: "Dr. Rakesh Verma", role: "CHC medical officer", place: "chc-01" },
      { id: "mk", initials: "MK", name: "Manoj Kumar", role: "Store manager", place: "wh-01" }, { id: "as", initials: "AS", name: "Anita Singh", role: "District officer", place: "district" }
    ],
    cases: [
      { id: "c1", urgency: "critical", medicine: "Paracetamol 500 mg", facility: "Rampur PHC", state: "Awaiting approval", days: 1.8, need: 420, waiting: "Anita Singh", sla: "due in 3 h", mine: true },
      { id: "c2", urgency: "critical", overdue: true, medicine: "Iron-folic acid", facility: "Nayagaon PHC", state: "Awaiting approval", days: 2.4, need: 360, waiting: "Anita Singh", sla: "5 h past deadline", mine: true },
      { id: "c3", urgency: "high", medicine: "ORS sachets", facility: "Bhagwanpur PHC", state: "Needs verification", days: 4.2, need: 600, waiting: "Sunita Devi", sla: "due tomorrow" },
      { id: "c4", urgency: "medium", medicine: "Amoxicillin 250 mg", facility: "Nayagaon PHC", state: "In transit", days: 8.5, need: 240, waiting: "Manoj Kumar", sla: "arrives today" },
      { id: "c5", urgency: "low", medicine: "Zinc 20 mg", facility: "Kalyanpur CHC", state: "Approved", days: 12, need: 180, waiting: "Manoj Kumar", sla: "dispatch by Fri" }
    ],
    legs: [
      { qty: 300, from: "District Warehouse", to: "Rampur PHC", batch: "PCM-2406-B", expiry: "Mar 2027", km: 14 },
      { qty: 120, from: "Kalyanpur CHC", to: "Rampur PHC", batch: "PCM-2402-A", expiry: "Feb 2027", km: 22, expiryWarn: false }
    ],
    options: [
      { id: "A", name: "Option A: Warehouse plus Kalyanpur CHC", detail: "420 units, 2 legs, covers the full 30 days, arrives tomorrow", picked: true },
      { id: "B", name: "Option B: Warehouse only", detail: "300 units, 1 leg, covers 21 days, arrives tomorrow" }
    ],
    briefing: {
      headline: "Rampur PHC runs out of Paracetamol 500 mg in about two days.",
      hi: "रामपुर PHC में पैरासिटामोल लगभग दो दिन में खत्म हो जाएगा।",
      parts: ["Stock is 25 units and use is 14 a day.", { ref: "R1" }, " Use rose after the village fair,", { ref: "R2" }, " and the March indent was held at the warehouse.", { ref: "R3" }, " Option A moves 420 units from two nearby sources and restores a 30 day supply.", { ref: "R4" }],
      sources: [{ ref: "R1", label: "Stock ledger, Rampur PHC" }, { ref: "R2", label: "Field note, 12 Dec" }, { ref: "R3", label: "Indent log, warehouse" }, { ref: "R4", label: "Verified plan, option A" }]
    },
    timeline: [
      { time: "08:02", actor: "code", title: "Watchdog opened the case", detail: "need = 30 d x 14 per day = 420 units; 1.8 days of cover" },
      { time: "08:03", actor: "ai", title: "Investigator read 6 records and 3 field notes", detail: "Cause: demand spike plus a held indent" },
      { time: "08:04", actor: "code", title: "Rules verified 2 transfer options", detail: "Quantity, expiry, eligibility and approver checked" },
      { time: "08:04", actor: "ai", title: "Planner chose option A", detail: "Cites R1 to R4" },
      { time: "08:05", actor: "ai", title: "Communicator drafted the briefing", detail: "English and Hindi" }
    ],
    prov: [
      { actor: "ai", state: "done", title: "AI proposed", detail: "Investigated the cause and chose option A. Cannot approve." },
      { actor: "code", state: "done", title: "Code verified", detail: "420 units available, batches in date, approver rule applied." },
      { actor: "human", state: "now", title: "Anita Singh must approve", detail: "District officer. Nothing moves until she decides." }
    ],
    nav: [
      { label: "Work", items: [{ id: "inbox", label: "Inbox", icon: "inbox", count: 2 }, { id: "cases", label: "All cases", icon: "list" }, { id: "report", label: "Report a shortage", icon: "plus" }, { id: "chat", label: "Field Chat", icon: "chat", count: 1 }] },
      { label: "Insight", items: [{ id: "overview", label: "Overview", icon: "home" }, { id: "availability", label: "Availability", icon: "map" }, { id: "reports", label: "Reports", icon: "chart" }] }
    ]
  };

  window.Relay = { Icon: Icon, Button: Button, Badge: Badge, StatTile: StatTile, CoverGauge: CoverGauge, ProvenanceRail: ProvenanceRail, TriageTable: TriageTable, DecisionBar: DecisionBar, Briefing: Briefing, TransferPlan: TransferPlan, DistrictMap: DistrictMap, Timeline: Timeline, ConfirmDialog: ConfirmDialog, AppShell: AppShell, SignIn: SignIn, demo: demo };
})();

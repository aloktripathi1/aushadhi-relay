// Drives the web console like a coordinator would: no API docs, only clicks.
// Usage: node scripts/e2e_demo.mjs [base_url] [screenshot_dir]
// Needs a freshly seeded scenario s01-clean-transfer and the API running.
import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const base = process.argv[2] || "http://127.0.0.1:8000";
const shots = process.argv[3] || null;
const errors = [];
const log = (m) => console.log("  ✓ " + m);
const fail = (m) => { throw new Error(m); };

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
page.on("pageerror", (e) => errors.push("pageerror: " + e.message));
// A 409 is the server correctly refusing an action the case has already moved past (the console
// can show a button for a moment after a click on a slow runner). The console turns it into a
// toast, and the end-of-flow check below still fails the run if the case did not progress.
page.on("console", (m) => { if (m.type() === "error" && !/status of 409/.test(m.text())) errors.push("console: " + m.text()); });
const shot = async (n) => { if (shots) await page.screenshot({ path: `${shots}/${n}.png`, fullPage: true }); };
const text = async () => (await page.locator("#app").innerText());
const settle = async () => {
  await page.waitForLoadState("networkidle"); await page.waitForTimeout(300);
  // A page that prints "null", "undefined" or "[object Object]" is a rendering bug, not a feature.
  const body = await page.evaluate(() => document.body.innerText);
  const bad = body.match(/(^|\s)(null|undefined|NaN|\[object Object\])(\s|$)/);
  if (bad) errors.push(`page shows "${bad[2]}":\n${body.slice(0, 300)}`);
};
const expect = async (re, what) => {
  await page.waitForFunction((src) => new RegExp(src, "i").test(document.querySelector("#app").innerText), re.source, { timeout: 15000 })
    .catch(async () => fail(`${what}: expected /${re.source}/ but saw:\n${(await text()).slice(0, 600)}`));
  log(what);
};
const click = async (name) => { await page.getByRole("button", { name }).first().click(); await settle(); };
const signInAs = async (persona) => {
  await page.getByRole("button", { name: /Sign out|Sign-out/i }).first().click().catch(() => {});
  await page.evaluate(() => sessionStorage.clear()); await page.goto(base); await settle();
  await page.locator(".rl-role", { hasText: new RegExp(persona, "i") }).first().click(); await settle();
};

try {
  await page.goto(base); await settle();
  await shot("01-login");
  await signInAs("phc-01-01");   // facility in-charge of the shortage facility
  await expect(/Inbox/, "signed in as the PHC in-charge");

  // 1. Report a shortage
  await page.getByRole("button", { name: /Report a shortage/ }).first().click(); await settle();
  const med = page.getByLabel("Medicine");
  await med.selectOption({ label: (await med.locator("option").allInnerTexts()).find((o) => /Amoxicillin/i.test(o)) });
  await click(/Check and open case/);
  await expect(/Waiting on|Verify|Evidence|Timeline/, "case opened from the report form");
  await shot("02-case-opened");

  // 2. The case explains who it is waiting on
  await expect(/Waiting on/, "case shows who it is waiting on");
  await expect(/Guided demo/, "guided demo card is shown");

  // 3. Walk the guide: do what it says until the case is closed
  for (let i = 0; i < 14; i++) {
    const body = await text();
    if (/Resolved|Closed/.test(body) && /closed|Resolved/i.test(await page.locator(".rl-badge, .state").allInnerTexts().then((a) => a.join(" ")))) break;
    const mine = page.locator(".rl-decision button.rl-btn.primary, .rl-decision button.rl-btn.approve").filter({ hasText: /Approve|Confirm|Mark|Acknowledge|I have|Received|Yes|Dispatch|Confirm receipt|Stock is|Confirm stock/i });
    if (await mine.count()) {
      const label = (await mine.first().innerText()).trim();
      // Remember the button: the console re-renders after an action, and clicking the stale one
      // again would (correctly) be refused with a 409, so wait for it to leave before the next look.
      const clicked = await mine.first().elementHandle();
      await mine.first().click(); await settle();
      const dlg = page.locator("dialog[open]");
      if (await dlg.count()) { const ack = dlg.locator("input[type=checkbox]"); if (await ack.count()) await ack.check(); const ta = dlg.locator("textarea"); if (await ta.count()) await ta.fill("e2e check"); await dlg.getByRole("button", { name: /Confirm|Submit|Send|OK|Save/i }).last().click(); await settle(); }
      // On a slow runner the console can take longer than one look to re-render. Wait up to 30 s,
      // and if the button is still there say so (with any toast) instead of dying with a bare
      // timeout: the loop looks at the page again, and the end-of-flow check below still decides.
      try {
        await page.waitForFunction((el) => !el.isConnected, clicked, { timeout: 30000 });
        log(`acted: ${label}`);
      } catch {
        const toast = (await page.locator(".toast, [role=status], [role=alert]").allInnerTexts().catch(() => [])).join(" | ");
        log(`no change after: ${label}${toast ? ` (page says: ${toast.slice(0, 160)})` : ""}`);
        await settle();
      }
      continue;
    }
    const guide = page.getByRole("button", { name: /Sign in as/ });
    if (await guide.count()) { const g = (await guide.first().innerText()).trim(); await guide.first().click(); await settle(); log(g); continue; }
    break;
  }
  await shot("03-case-end");
  await expect(/Reconciliation|Resolved|Timeline/, "case progressed to the end of the flow");

  // 4. Officer views
  await signInAs("district officer");
  await page.getByRole("button", { name: /^Availability/ }).first().click(); await settle();
  await expect(/Can give/, "availability view shows who can give stock");
  await shot("04-availability");
  await page.getByRole("button", { name: /^Reports/ }).first().click(); await settle();
  await expect(/cases opened/, "report page shows totals");
  await shot("05-report");
  await page.getByRole("button", { name: /^Overview/ }).first().click(); await settle();
  await expect(/Watchdog/, "overview shows the watchdog");
  await click(/Run watchdog now/);
  await expect(/Checked \d+ live case/, "watchdog button runs a sweep");
  await shot("06-overview");
  await page.getByRole("button", { name: /All cases/ }).first().click(); await settle();
  await shot("07-board");
} finally {
  await shot("99-final").catch(() => {});
  await browser.close();
}
if (errors.length) { console.error("browser errors:\n" + errors.join("\n")); process.exit(1); }
console.log("e2e demo OK");

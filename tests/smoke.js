// Quick smoke test: opens the main pages on a desktop and a phone screen and fails on any JavaScript error
// or a page that stays empty. Outside requests (Wiki images, fonts) are blocked, so it is fast and only tests our own code.
// Run: python3 -m http.server 8000 & node tests/smoke.js   (needs playwright-core; CHROME=path to use another browser)
const { chromium } = require("playwright-core");
const fs = require("fs");

const BASE = process.env.BASE || "http://localhost:8000/";
const players = JSON.parse(fs.readFileSync("players.json", "utf8")).players.map(p => p.name.toLowerCase().split(/\s+/).join("-"));
for (const f of ["competition.json", "updates.json", "data/history.json"]) JSON.parse(fs.readFileSync(f, "utf8")); // valid JSON
const PAGES = ["", "#player/" + players[0], "#compare/" + players[0] + "/" + players[1], "#players", "#archive", "#timeline", "#wrapped/" + players[0]];
const SCREENS = { desktop: { viewport: { width: 1440, height: 900 } }, phone: { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true } };

(async () => {
  const browser = await chromium.launch(process.env.CHROME ? { executablePath: process.env.CHROME } : { channel: "chrome" });
  const problems = [];
  for (const [screen, opts] of Object.entries(SCREENS)) {
    const ctx = await browser.newContext(opts);
    await ctx.route(url => !url.href.startsWith(BASE), r => r.abort());
    const page = await ctx.newPage();
    let where = "";
    page.on("pageerror", e => problems.push(`${screen} ${where}: ${e.message}`));
    page.on("console", m => { if (m.type() === "error" && !m.text().startsWith("Failed to load resource")) problems.push(`${screen} ${where}: ${m.text()}`); });
    for (const hash of PAGES) {
      where = hash || "home";
      await page.goto(BASE + hash);
      await page.waitForFunction(() => document.getElementById("sub")?.textContent !== "Loading data…", null, { timeout: 15000 }).catch(() => {});
      await page.waitForTimeout(500);
      const sub = await page.textContent("#sub");
      if (/Could not load|Loading data/.test(sub)) problems.push(`${screen} ${where}: ${sub}`);
      if (hash.includes("/") || hash === "#players" || hash === "#archive") {
        const len = await page.evaluate(() => document.getElementById("pageIn").innerText.trim().length);
        if (len < 100) problems.push(`${screen} ${where}: page is empty`);
      }
      // click every open/fold button once, to catch errors that only happen on a click
      await page.evaluate(() => document.querySelectorAll("#page button, main button").forEach(b => { if (b.offsetParent && !/copy/i.test(b.id + b.textContent)) b.click(); }));
      await page.waitForTimeout(200);
      console.log(`${screen} ${where}: ok so far`);
    }
    await ctx.close();
  }
  await browser.close();
  if (problems.length) { console.error("\nProblems:\n- " + [...new Set(problems)].join("\n- ")); process.exit(1); }
  console.log("\nAll pages load without errors.");
})().catch(e => { console.error(e); process.exit(1); });

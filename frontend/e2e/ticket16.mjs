// Real stack: idea -> Spec -> Tickets -> approve -> build runs on the server with the browser CLOSED.
import { chromium } from "playwright-core";
import { execSync, spawnSync } from "node:child_process";

const out = process.argv[2] ?? "shots";
const base = process.env.FACTORY_WEB ?? "http://localhost:3710";
const api = process.env.FACTORY_API ?? "http://localhost:8710";
const browser = await chromium.launch({ executablePath: "/usr/bin/chromium", args: ["--no-sandbox"] });
let ctx = await browser.newContext({ viewport: { width: 1032, height: 1376 }, hasTouch: true });
let page = await ctx.newPage();
await page.goto(base);
await page.evaluate(() => localStorage.clear());
await page.reload();

const replies = () => page.locator(".bubble.orchestrator:not(.pending)").count();
async function say(text) {
  const before = await replies();
  await page.getByLabel("Message to the Orchestrator").fill(text);
  await page.getByRole("button", { name: "Send" }).click();
  await page.waitForFunction((n) => document.querySelectorAll(".bubble.orchestrator:not(.pending)").length > n ||
    document.querySelector(".needs-you"), before, { timeout: 240000 });
  await page.waitForTimeout(5000);
}
const needs = (kind) => page.locator(`.needs-you[href$="/${kind}"]`).waitFor({ timeout: 420000 });

await say(`Feature: a greeting page for this small Next.js app (TypeScript, tests with node:test in lib/ run by npm test). The feature has exactly three tickets, in this order. Use these exact attributes:
1. Kind: code, Risk: none, Size: small, Clarity: clear. A /greet page (app/greet/page.tsx): /greet shows <h1>Hello, world!</h1> and /greet?name=Ada shows <h1>Hello, Ada!</h1>. Put the logic in a pure function greeting(name?: string) in lib/greet.ts with tests in lib/greet.test.ts.
2. Kind: code, Risk: none, Size: small, Clarity: clear. Blocked by 1. The home page lists a "Say hello" link to /greet: make navLinks() in lib/site.ts return it (update lib/site.test.ts accordingly).
3. Kind: writing, Risk: none, Size: small, Clarity: clear. Blocked by 2. A "Usage" section in README.md explaining the /greet page, with the commands to run and test the app.
That is all the detail there is. Please write the Spec now.`);
for (let i = 0; i < 3 && !(await page.locator(".needs-you").count()); i++) await say("Yes, that is right. Please write the Spec now.");
await needs("spec");
await page.locator(".needs-you").click();
await page.getByRole("button", { name: "Approve Spec" }).click();
await page.waitForURL(base + "/");
await needs("tickets");
await page.locator(".needs-you").click();
await page.getByRole("button", { name: "Approve tickets" }).waitFor();
await page.screenshot({ path: `${out}/01-ticket-set.png`, fullPage: true });
await page.getByRole("button", { name: "Approve tickets" }).click();
await page.waitForURL(base + "/");

const featureId = Number(await page.evaluate(() => localStorage.getItem("selectedFeature")));
const stamp = () => new Date().toISOString().slice(11, 19);
const log = (...a) => console.log(stamp(), ...a);
const getJson = async (p) => (await fetch(`${api}${p}`)).json();
const sh = (cmd) => execSync(cmd, { encoding: "utf8" }).trim();

await page.screenshot({ path: `${out}/01-tickets-approved-board.png` });
await browser.close();
log("BROWSER CLOSED: from now on only the server works");

// Watch only through the API. Kill the factory once, in the middle of ticket 2.
let killed = false, last = "";
for (let i = 0; i < 900; i++) {
  let f, tickets;
  try { f = await getJson(`/api/features/${featureId}`); tickets = await getJson(`/api/features/${featureId}/tickets?system=true`); }
  catch { await new Promise((r) => setTimeout(r, 3000)); continue; }
  const line = `${f.step}/${f.status}  ` + tickets.map((t) => `${t.system ? "check" : t.seq}:${t.stage}`).join(" ");
  if (line !== last) { log(line); last = line; }
  if (!killed && tickets.find((t) => t.seq === 2 && t.stage === "in_progress")) {
    await new Promise((r) => setTimeout(r, 15000));  // let ticket 2's Developer get going
    const pid = sh("ss -ltnp 2>/dev/null | grep ':8710 ' | grep -o 'pid=[0-9]*' | cut -d= -f2");
    execSync(`kill -9 ${pid}`);
    log(`KILL -9 factory (pid ${pid}) while ticket 2 is in progress`);
    await new Promise((r) => setTimeout(r, 20000));
    spawnSync("bash", ["/tmp/start_factory.sh"], { stdio: "ignore" });
    for (let j = 0; j < 60; j++) { try { await getJson("/api/health"); break; } catch { await new Promise((r) => setTimeout(r, 1000)); } }
    log("factory restarted");
    killed = true;
  }
  if (f.step === "pr_review" || (f.status === "waiting_on_me" && f.step !== "tickets_review")) break;
  await new Promise((r) => setTimeout(r, 5000));
}
const final = await getJson(`/api/features/${featureId}`);
log("FINAL:", final.step, final.status);
if (final.step !== "pr_review") { console.log("NOT READY", JSON.stringify(final.attention)); process.exit(2); }

// The Owner comes back: review the draft pull request
const b2 = await chromium.launch({ executablePath: "/usr/bin/chromium", args: ["--no-sandbox"] });
const p2 = await (await b2.newContext({ viewport: { width: 1032, height: 1376 }, hasTouch: true })).newPage();
log("BROWSER OPENED again");
await p2.goto(base);
await p2.evaluate((id) => localStorage.setItem("selectedFeature", String(id)), featureId);
await p2.reload();
await p2.waitForSelector(".card");
await p2.waitForTimeout(800);
await p2.screenshot({ path: `${out}/02-board-after-reopening.png` });
await p2.goto(`${base}/features/${featureId}/pr`);
await p2.getByRole("button", { name: /Approve: mark ready/ }).waitFor();
await p2.waitForTimeout(1500);
await p2.screenshot({ path: `${out}/03-pr-screen.png`, fullPage: true });
await p2.goto(`${base}/features/${featureId}/tickets/1?tab=stats`);
await p2.waitForTimeout(2000);
await p2.screenshot({ path: `${out}/04-ticket-1-stats.png`, fullPage: true });
const pr = JSON.parse(sh("gh pr list --repo jaeyow/factory-sandbox --state open --json number,isDraft,headRefName,baseRefName,commits,url --limit 3"));
log("GITHUB:", JSON.stringify(pr.map((x) => ({ number: x.number, draft: x.isDraft, head: x.headRefName, base: x.baseRefName, commits: x.commits.length, url: x.url }))));
await p2.goto(`${base}/features/${featureId}/pr`);
await p2.getByRole("button", { name: /Approve: mark ready/ }).click();
await p2.waitForURL(base + "/");
await p2.goto(`${base}/features/${featureId}/pr`);
await p2.getByText(/marked ready on GitHub/).waitFor();
await p2.screenshot({ path: `${out}/05-pr-approved.png`, fullPage: true });
const after = JSON.parse(sh(`gh pr view ${pr[0].number} --repo jaeyow/factory-sandbox --json isDraft,state,mergedAt`));
log("GITHUB after approval:", JSON.stringify(after));
await b2.close();
log("DONE");

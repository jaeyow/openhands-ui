// Real stack: idea -> Spec -> Tickets -> approve -> build runs on the server with the browser CLOSED.
import { chromium } from "playwright-core";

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

await say(`Feature: greetings for this tiny Python web app (standard library only, unittest for tests). The feature has exactly three tickets, in this order. Use these exact attributes so the factory routes them as I intend:
1. Kind: code, Risk: none, Size: small, Clarity: clear. A /greet page: /greet shows <h1>Hello, world!</h1> and /greet?name=Ada shows <h1>Hello, Ada!</h1> (escape the name for HTML), with unit tests for a render_greet(name) function.
2. Kind: code, Risk: data, Size: medium, Clarity: clear. Blocked by 1. Count greetings: every visit to /greet adds one to a counter stored in a JSON file (counter.json next to app.py), and the home page shows "Greetings served: N". Unit tests for the counter functions.
3. Kind: writing, Risk: none, Size: small, Clarity: clear. Blocked by 2. A README section "Greetings" documenting /greet and the counter.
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

// the Owner overrides ticket 2 (the rules chose Claude Code because it touches data) before it starts
const featureId = Number(await page.evaluate(() => localStorage.getItem("selectedFeature")));
await page.waitForFunction(() => document.querySelector(".column[aria-label='In progress'] .card"), null, { timeout: 120000 });
await page.screenshot({ path: `${out}/02-board-agent-tags.png` });
await page.goto(`${base}/features/${featureId}/tickets/2`);
await page.getByLabel("Override the agent").selectOption("omp");
await page.getByLabel("Reason (kept on record)").fill("Keeping this one cheap; I will check it myself.");
await page.getByRole("button", { name: "Save" }).click();
await page.getByText("Saved. It applies").waitFor();
await page.screenshot({ path: `${out}/03-override-ticket-2.png`, fullPage: true });
await page.goto(`${base}/features/${featureId}/tickets/1`);
await page.waitForFunction(() => /escalated from omp/.test(document.body.innerText), null, { timeout: 900000 });
await page.waitForTimeout(500);
await page.screenshot({ path: `${out}/04-ticket-1-escalated.png`, fullPage: true });
await browser.close();
console.log("BROWSER CLOSED at", new Date().toISOString(), "feature", featureId);

// nothing but the server works from here; we only watch through the API
const end = Date.now() + 60 * 60 * 1000;
let last = "";
while (Date.now() < end) {
  const tickets = await (await fetch(`${api}/api/features/${featureId}/tickets`)).json();
  const f = await (await fetch(`${api}/api/features/${featureId}`)).json();
  const line = `${new Date().toISOString().slice(11, 19)} ${f.step}/${f.status} ` + tickets.map((t) => `${t.seq}:${t.stage}`).join(" ");
  if (line.slice(9) !== last) { console.log(line); last = line.slice(9); }
  if (f.step === "built" || f.status === "waiting_on_me") break;
  await new Promise((r) => setTimeout(r, 10000));
}

const b2 = await chromium.launch({ executablePath: "/usr/bin/chromium", args: ["--no-sandbox"] });
const p2 = await (await b2.newContext({ viewport: { width: 1032, height: 1376 }, hasTouch: true })).newPage();
await p2.goto(base);
await p2.evaluate((id) => localStorage.setItem("selectedFeature", String(id)), featureId);
await p2.reload();
await p2.waitForSelector(".card");
await p2.waitForTimeout(800);
await p2.screenshot({ path: `${out}/05-all-completed.png` });
await p2.goto(`${base}/features/${featureId}/tickets/2`);
await p2.waitForTimeout(1500);
await p2.screenshot({ path: `${out}/06-ticket-2-final.png`, fullPage: true });
await b2.close();

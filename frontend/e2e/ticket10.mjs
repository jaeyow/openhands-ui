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

await say(`Feature: a greeting page for this tiny Python web app (standard library only, unittest for tests). The feature has exactly two tickets, in this order. Use these exact attributes so the factory routes them as I intend:
1. Kind: code, Risk: none, Size: small, Clarity: clear. A /greet page: /greet shows <h1>Hello, world!</h1> and /greet?name=Ada shows <h1>Hello, Ada!</h1> (escape the name for HTML), with unit tests for a render_greet(name) function.
2. Kind: code, Risk: none, Size: small, Clarity: clear. Blocked by 1. A "Say hello" link on the home page that goes to /greet, with a unit test that the link is present in render_home().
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
// 1. Pause while ticket 1 runs, and watch it say "Pausing" then "Paused"
await page.waitForFunction(() => document.querySelector(".column[aria-label='In progress'] .card"), null, { timeout: 120000 });
await page.getByRole("button", { name: "Pause", exact: true }).click();
await page.getByText(/Pausing/).waitFor({ timeout: 15000 });
await page.screenshot({ path: `${out}/02-pausing.png` });
await page.locator(".pill", { hasText: /^Paused$/ }).waitFor({ timeout: 120000 });
await page.screenshot({ path: `${out}/03-paused.png` });
await page.getByRole("button", { name: "Resume" }).click();
// 2..4. Drive the rest as the Owner would: raise caps when the factory asks, cancel ticket 2 once, retry it.
let raises = 0, cancelled = false, shotCap = false;
const stateOf = async () => (await (await fetch(`${api}/api/features/${featureId}`)).json());
const stagesOf = async () => (await (await fetch(`${api}/api/features/${featureId}/tickets`)).json()).map((t) => `${t.seq}:${t.stage}`).join(" ");
for (let i = 0; i < 600; i++) {
  if (await page.locator(".attention", { hasText: "Cap reached" }).count()) {
    if (!shotCap) {
      await page.screenshot({ path: `${out}/04-cap-hit-needs-you.png` });
      console.log("CAP PANEL:", await page.locator(".attention p").first().innerText());
      shotCap = true;
    }
    await page.getByRole("button", { name: /Raise the cap/ }).click();
    raises++;
    if (raises === 1) { await page.waitForTimeout(1500); await page.screenshot({ path: `${out}/05-cap-raised-continuing.png` }); }
  }
  if (!cancelled && (await stagesOf()).includes("2:in_progress") && await page.getByRole("button", { name: "Cancel ticket 2" }).count()) {
    await page.waitForTimeout(6000);
    if (await page.getByRole("button", { name: "Cancel ticket 2" }).count()) {
      await page.getByRole("button", { name: "Cancel ticket 2" }).click();
      await page.locator(".attention", { hasText: "cancelled" }).waitFor({ timeout: 20000 });
      await page.screenshot({ path: `${out}/06-cancelled-needs-you.png` });
      console.log("CANCELLED ticket 2 at", new Date().toISOString());
      await page.getByRole("button", { name: /Retry ticket 2/ }).click();
      await page.locator(".attention").waitFor({ state: "detached", timeout: 15000 });
      cancelled = true;
    }
  }
  if ((await stateOf()).step === "built") break;
  await page.waitForTimeout(3000);
}
await page.waitForTimeout(1500);
await page.screenshot({ path: `${out}/07-done-board.png` });
await browser.close();
console.log("DONE at", new Date().toISOString(), "feature", featureId, "cap raises by the Owner:", raises, "cancelled:", cancelled);

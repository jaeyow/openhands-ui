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

await say(`Feature: a greeting page for this tiny Python web app (standard library only, unittest for tests). The feature has exactly two tickets, in this order, each code and risk none, small enough for one short agent session:
1. A /greet page: visiting /greet shows <h1>Hello, world!</h1>, and /greet?name=Ada shows <h1>Hello, Ada!</h1> (escape the name for HTML). Add unit tests for a render_greet(name) function.
2. A link "Say hello" on the home page that goes to /greet, with a unit test checking the link is present in render_home().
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
// wait (via the API) for the server to finish building, with this browser doing nothing
for (let i = 0; i < 400; i++) {
  const f = await (await fetch(`${api}/api/features/${featureId}`)).json();
  if (f.step === "built" || f.status === "waiting_on_me") break;
  await new Promise((r) => setTimeout(r, 5000));
}
for (const tab of ["", "activity", "changes", "proof", "stats", "logs"]) {
  await page.goto(`${base}/features/${featureId}/tickets/1${tab ? `?tab=${tab}` : ""}`);
  await page.waitForTimeout(2500);
  if (tab === "logs") {
    for (const b of await page.locator(".proof-toggle").all()) await b.click();
    await page.waitForTimeout(500);
  }
  await page.screenshot({ path: `${out}/0${["", "activity", "changes", "proof", "stats", "logs"].indexOf(tab) + 1}-${tab || "ticket"}.png`, fullPage: true });
}
await browser.close();
console.log("DONE");

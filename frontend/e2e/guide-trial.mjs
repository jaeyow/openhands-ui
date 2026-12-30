// Follows docs/getting-started.md section 5 on a fresh local product, through the real UI.
import { chromium } from "playwright-core";
import { execSync } from "node:child_process";
const out = process.argv[2] ?? "shots";
const base = process.env.FACTORY_WEB ?? "http://localhost:3730";
const api = process.env.FACTORY_API ?? "http://localhost:8730";
const product = process.env.PRODUCT_REPO;
const stamp = () => new Date().toISOString().slice(11, 19);
const log = (...a) => console.log(stamp(), ...a);
const browser = await chromium.launch({ executablePath: "/usr/bin/chromium", args: ["--no-sandbox"] });
const page = await (await browser.newContext({ viewport: { width: 1032, height: 1376 }, hasTouch: true })).newPage();
await page.goto(base);
await page.evaluate(() => localStorage.clear());
await page.reload();
const replies = () => page.locator(".bubble.orchestrator:not(.pending)").count();
async function say(text) {
  const before = await replies();
  await page.getByLabel("Message to the Orchestrator").fill(text);
  await page.getByRole("button", { name: "Send" }).click();
  await page.waitForFunction((n) => document.querySelectorAll(".bubble.orchestrator:not(.pending)").length > n || document.querySelector(".needs-you"), before, { timeout: 300000 });
  await page.waitForTimeout(5000);
}
const needs = (kind) => page.locator(`.needs-you[href$="/${kind}"]`).waitFor({ timeout: 900000 });

await page.screenshot({ path: `${out}/01-first-screen.png` });
await say("Add a /health page to the trial app that returns the text ok with status 200. Add a unit test for the function that produces it. It is one small ticket. Please write the Spec now.");
for (let i = 0; i < 4 && !(await page.locator(".needs-you").count()); i++) await say("Yes, that is right. Please write the Spec now.");
await needs("spec"); log("Spec is waiting");
await page.locator(".needs-you").click();
await page.screenshot({ path: `${out}/02-spec.png`, fullPage: true });
await page.getByRole("button", { name: "Approve Spec" }).click();
await page.waitForURL(base + "/");
await needs("tickets"); log("Tickets are waiting");
await page.locator(".needs-you").click();
await page.screenshot({ path: `${out}/03-tickets.png`, fullPage: true });
await page.getByRole("button", { name: "Approve tickets" }).click();
await page.waitForURL(base + "/");
const fid = Number(await page.evaluate(() => localStorage.getItem("selectedFeature")));
log("building starts; browser stays open this time");
await page.waitForFunction(() => document.querySelector(".column[aria-label='In progress'] .card"), null, { timeout: 120000 });
await page.screenshot({ path: `${out}/04-board-building.png` });
await needs("pr"); log("finished feature is waiting for review");
await page.locator(".needs-you").click();
await page.getByRole("button", { name: "Approve", exact: true }).waitFor();
await page.waitForTimeout(2000);
await page.screenshot({ path: `${out}/05-finished-feature-review.png`, fullPage: true });
const preview = await page.locator("a[href^='http://localhost:38']").first().getAttribute("href").catch(() => null);
log("preview link:", preview);
if (preview) { const r = await fetch(preview + "/health"); log("preview /health ->", r.status, JSON.stringify(await r.text())); }
await page.getByRole("button", { name: "Approve", exact: true }).click();
await page.waitForURL(base + "/");
await page.goto(`${base}/features/${fid}/pr`);
await page.getByText(/Approved\. The feature stays on branch/).waitFor();
await page.screenshot({ path: `${out}/06-approved.png`, fullPage: true });
log("DONE");
await browser.close();

// Real UI against the real stack: Spec approved -> Ticket set proposed -> send back -> revised -> approve -> board.
import { chromium } from "playwright-core";

const out = process.argv[2] ?? "shots";
const base = process.env.FACTORY_WEB ?? "http://localhost:3710";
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
  await page.waitForFunction((n) => document.querySelectorAll(".bubble.orchestrator:not(.pending)").length > n ||
    document.querySelector(".needs-you"), before, { timeout: 240000 });
  await page.waitForTimeout(5000);
}
async function waitNeedsYou(kind) {
  // wait for the badge that points at the expected screen (the badge can be stale for up to 4 s)
  await page.locator(kind ? `.needs-you[href$="/${kind}"]` : ".needs-you").waitFor({ timeout: 420000 });
}
const RESUME = process.env.RESUME_AT_TICKETS === "1";

if (!RESUME) {
  await say("Small feature: a dark mode toggle on the settings page of a weather web app. Light, Dark or System (default), saved on this device only, applies to every page, tested with a browser test. That is all the detail there is, please write the Spec now.");
  for (let i = 0; i < 3 && !(await page.locator(".needs-you").count()); i++) {
    await say("Yes, that is right. Please write the Spec now.");
  }
  await waitNeedsYou("spec");
  await page.locator(".needs-you").click();
  await page.getByRole("button", { name: "Approve Spec" }).click();
  await page.waitForURL(base + "/");
  await page.screenshot({ path: `${out}/01-spec-approved-planning-tickets.png` });
}

await waitNeedsYou("tickets");
await page.screenshot({ path: `${out}/02-board-banner-tickets-waiting.png` });
await page.locator(".needs-you").click();
await page.getByRole("button", { name: "Approve tickets" }).waitFor();
await page.screenshot({ path: `${out}/03-ticket-set-v1.png`, fullPage: true });

await page.getByRole("button", { name: "Send back…" }).click();
await page.getByLabel("What should change?").fill("Add one more ticket at the end that writes a short how-to for using the toggle (kind writing).");
await page.getByRole("button", { name: "Send back", exact: true }).click();
await page.waitForURL(base + "/");
await page.waitForTimeout(6000);
await waitNeedsYou("tickets");
await page.locator(".needs-you").click();
await page.getByText("version 2").waitFor();
await page.screenshot({ path: `${out}/04-ticket-set-v2.png`, fullPage: true });
await page.getByRole("button", { name: "Approve tickets" }).click();
await page.waitForURL(base + "/");
await page.waitForFunction(() => document.querySelectorAll(".card").length > 0);
await page.waitForTimeout(500);
await page.screenshot({ path: `${out}/05-board-tickets-in-to-do.png` });
console.log("OK");
await browser.close();

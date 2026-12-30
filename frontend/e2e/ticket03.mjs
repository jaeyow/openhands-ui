// Drives the real UI against the real stack and saves screenshots. Usage: node e2e/ticket03.mjs <outdir>
import { chromium } from "playwright-core";

const out = process.argv[2] ?? "shots";
const base = process.env.FACTORY_WEB ?? "http://localhost:3710";
const browser = await chromium.launch({ executablePath: "/usr/bin/chromium", args: ["--no-sandbox"] });
const ctx = await browser.newContext({ viewport: { width: 1032, height: 1376 }, hasTouch: true });
const page = await ctx.newPage();
await page.goto(base);
await page.evaluate(() => localStorage.clear());
await page.reload();
await page.screenshot({ path: `${out}/01-empty-board-ipad-portrait.png` });

await page.getByLabel("Message to the Orchestrator").fill("Add a dark mode toggle to the settings page");
await page.getByRole("button", { name: "Send" }).click();
await page.getByText("Thinking…").waitFor({ timeout: 30000 });
await page.screenshot({ path: `${out}/02-sent-orchestrator-thinking.png` });
await page.locator(".bubble.orchestrator:not(.pending)").first().waitFor({ timeout: 180000 });
await page.screenshot({ path: `${out}/03-orchestrator-replied.png` });

const reply = await page.locator(".bubble.orchestrator:not(.pending) .text").first().innerText();
console.log("ORCHESTRATOR REPLY:", reply);

await page.getByLabel("Message to the Orchestrator").fill("It should cover every page and remember my choice");
await page.getByRole("button", { name: "Send" }).click();
await page.waitForFunction(() => document.querySelectorAll(".bubble.orchestrator:not(.pending)").length >= 2, null, { timeout: 180000 });
await page.screenshot({ path: `${out}/04-second-reply.png` });

await page.setViewportSize({ width: 1376, height: 1032 });
await page.screenshot({ path: `${out}/05-ipad-landscape.png` });
await browser.close();

// Real UI against the real stack: interview -> Spec -> send back -> revised Spec -> approve.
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
  await page.waitForTimeout(5000); // let the 4 s poll show or hide Needs you
}

await say("I want a small feature: a dark mode toggle on the settings page of a weather web app.");
const answers = [
  "Yes, follow the system setting by default with a manual override. Save the choice on this device only.",
  "That is everything I know: cover all pages, no account needed, test it with a browser test. Please write the Spec now.",
  "Yes, write the Spec now.",
];
for (const a of answers) {
  if (await page.locator(".needs-you").count()) break;
  await page.screenshot({ path: `${out}/0${answers.indexOf(a) + 1}-interview.png` });
  await say(a);
}
await page.locator(".needs-you").waitFor({ timeout: 240000 });
await page.screenshot({ path: `${out}/04-needs-you-on-board.png` });

await page.locator(".needs-you").click();
await page.getByRole("button", { name: "Approve Spec" }).waitFor();
await page.screenshot({ path: `${out}/05-spec-screen-v1.png`, fullPage: true });

await page.getByRole("button", { name: "Send back…" }).click();
await page.getByLabel("What should change?").fill("Add a clear out-of-scope section: no per-user accounts and no theming beyond light and dark.");
await page.screenshot({ path: `${out}/06-send-back.png` });
await page.getByRole("button", { name: "Send back", exact: true }).click();
await page.waitForURL(base + "/");
await page.screenshot({ path: `${out}/07-after-send-back.png` });

await page.locator(".needs-you").waitFor({ timeout: 300000 });
await page.locator(".needs-you").click();
await page.getByText("version 2").waitFor();
await page.screenshot({ path: `${out}/08-spec-screen-v2.png`, fullPage: true });
await page.getByRole("button", { name: "Approve Spec" }).click();
await page.waitForURL(base + "/");
await page.waitForFunction(() => !document.querySelector(".needs-you"));
await page.screenshot({ path: `${out}/09-approved-board.png` });
console.log("OK");
await browser.close();

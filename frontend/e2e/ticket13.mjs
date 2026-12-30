// Real stack: idea -> Spec -> Tickets -> approve -> build runs on the server with the browser CLOSED.
import { chromium } from "playwright-core";
import { execSync } from "node:child_process";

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
const sh = (cmd) => execSync(cmd, { encoding: "utf8" }).trim();
const needsPr = () => page.locator('.needs-you[href$="/pr"]').waitFor({ timeout: 1500000 });
const needsTickets = () => page.locator('.needs-you[href$="/tickets"]').waitFor({ timeout: 900000 });

// 1. wait for the whole feature to be built, checked and published as a DRAFT pull request
await page.goto(base); await needsPr();
await page.locator(".needs-you").click();
await page.getByRole("button", { name: /Approve: mark ready/ }).waitFor();
await page.waitForTimeout(2000);
await page.screenshot({ path: `${out}/02-pr-screen-draft.png`, fullPage: true });
const pr1 = JSON.parse(sh("gh pr list --repo jaeyow/factory-sandbox --state open --json number,isDraft,headRefName,baseRefName,url,commits --limit 5"));
console.log("GITHUB after publish:", JSON.stringify(pr1.map((p) => ({ number: p.number, draft: p.isDraft, head: p.headRefName, base: p.baseRefName, commits: p.commits.length, url: p.url }))));

// 2. Send it back with a reason: the Orchestrator plans extra tickets on the same feature
await page.getByRole("button", { name: "Send back…" }).click();
await page.getByLabel("What should change?").fill("Also change the home page heading to say 'Factory Sandbox!' with an exclamation mark, and update its test.");
await page.screenshot({ path: `${out}/03-pr-send-back.png` });
await page.getByRole("button", { name: "Send back", exact: true }).click();
await page.waitForURL(base + "/");
await needsTickets();
await page.locator(".needs-you").click();
await page.getByRole("button", { name: "Approve tickets" }).waitFor();
await page.screenshot({ path: `${out}/04-extra-tickets.png`, fullPage: true });
await page.getByRole("button", { name: "Approve tickets" }).click();
await page.waitForURL(base + "/");

// 3. The extra ticket is built; the whole feature is checked again; the SAME pull request is updated
await needsPr();
await page.locator(".needs-you").click();
await page.getByRole("button", { name: /Approve: mark ready/ }).waitFor();
await page.waitForTimeout(2000);
await page.screenshot({ path: `${out}/05-pr-screen-updated.png`, fullPage: true });
const pr2 = JSON.parse(sh("gh pr list --repo jaeyow/factory-sandbox --state open --json number,isDraft,headRefName,commits --limit 5"));
console.log("GITHUB after update:", JSON.stringify(pr2.map((p) => ({ number: p.number, draft: p.isDraft, head: p.headRefName, commits: p.commits.length }))));

// 4. Approve: it becomes ready for review; nothing is merged
await page.getByRole("button", { name: /Approve: mark ready/ }).click();
await page.waitForURL(base + "/");
await page.goto(`${base}/features/${featureId}/pr`);
await page.getByText(/marked ready on GitHub/).waitFor();
await page.waitForTimeout(1000);
await page.screenshot({ path: `${out}/06-pr-approved.png`, fullPage: true });
const pr3 = JSON.parse(sh(`gh pr view ${pr2[0].number} --repo jaeyow/factory-sandbox --json number,isDraft,state,mergedAt,url`));
console.log("GITHUB after approval:", JSON.stringify(pr3));
await browser.close();
console.log("DONE");

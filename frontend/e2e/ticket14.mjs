// iPad-sized browser captures through the tailnet lock. (display-mode cannot be emulated in this headless Chromium.)
import { chromium } from "playwright-core";
const out = process.argv[2] ?? "shots";
const base = process.env.FACTORY_WEB ?? "http://localhost:3711";
const browser = await chromium.launch({ executablePath: "/usr/bin/chromium", args: ["--no-sandbox"] });

async function shot(name, viewport, headers) {
  const ctx = await browser.newContext({ viewport, hasTouch: true, extraHTTPHeaders: headers });
  const page = await ctx.newPage();
  const cdp = await ctx.newCDPSession(page);
  await page.goto(base);
  await page.waitForTimeout(1500);
  await cdp.send("Emulation.setEmulatedMedia", { features: [{ name: "display-mode", value: "standalone" }] });
  await page.waitForTimeout(300);
  const standalone = await page.evaluate(() => matchMedia("(display-mode: standalone)").matches);
  console.log(`${name}: display-mode standalone = ${standalone}, title = ${await page.title()}`);
  await page.screenshot({ path: `${out}/${name}.png` });
  await ctx.close();
}
const owner = { "Tailscale-User-Login": "owner@example.com" };
await shot("01-ipad-portrait", { width: 1032, height: 1376 }, owner);
await shot("02-ipad-landscape", { width: 1376, height: 1032 }, owner);
await shot("03-stranger-gets-403", { width: 1032, height: 700 }, { "Tailscale-User-Login": "stranger@example.com" });
await browser.close();

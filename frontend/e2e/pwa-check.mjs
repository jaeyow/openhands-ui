// Checks everything Safari on an iPad needs to install the app to the home screen. Usage: node e2e/pwa-check.mjs
const base = process.env.FACTORY_WEB ?? "http://localhost:3711";
const headers = { "Tailscale-User-Login": process.env.TS_LOGIN ?? "owner@example.com" };
const get = (p) => fetch(base + p, { headers });
let failed = 0;
const check = (ok, what, extra = "") => { console.log(`${ok ? "PASS" : "FAIL"}  ${what}${extra ? "  " + extra : ""}`); if (!ok) failed++; };

const html = await (await get("/")).text();
check(/<link rel="manifest" href="\/manifest\.webmanifest"/.test(html), "page links the web app manifest");
check(/rel="apple-touch-icon"/.test(html), "page has an apple-touch-icon (the iPad home-screen icon)");
check(/name="mobile-web-app-capable" content="yes"|name="apple-mobile-web-app-capable" content="yes"/.test(html), "page asks to open full screen from the home screen");
check(/name="apple-mobile-web-app-title" content="Factory"/.test(html), "home-screen title is 'Factory'");
check(/viewport-fit=cover/.test(html), "viewport uses the whole screen (viewport-fit=cover)");
check(/name="theme-color" content="#2459d8"/.test(html), "theme colour set");

const res = await get("/manifest.webmanifest");
const m = await res.json();
check(res.ok && /manifest\+json|json/.test(res.headers.get("content-type") ?? ""), "manifest is served as JSON", res.headers.get("content-type") ?? "");
check(m.display === "standalone", "display: standalone (no browser bars)", m.display);
check(m.start_url === "/" && m.scope === "/", "start_url and scope are /");
check(!!m.name && !!m.short_name, "has a name and short name", `${m.name} / ${m.short_name}`);

function pngSize(buf) {
  const sig = buf.subarray(0, 8).toString("hex") === "89504e470d0a1a0a";
  return sig ? [buf.readUInt32BE(16), buf.readUInt32BE(20)] : null;
}
for (const icon of m.icons) {
  const r = await get(icon.src);
  const size = pngSize(Buffer.from(await r.arrayBuffer()));
  const [w, h] = icon.sizes.split("x").map(Number);
  check(r.ok && size && size[0] === w && size[1] === h, `icon ${icon.src} is a real ${icon.sizes} PNG (${icon.purpose})`, size ? size.join("x") : "not a PNG");
}
check(m.icons.some((i) => i.sizes === "192x192") && m.icons.some((i) => i.sizes === "512x512"), "has 192 and 512 icons");
check(m.icons.some((i) => i.purpose === "maskable"), "has a maskable icon");
const apple = await get("/apple-icon.png");
const asz = pngSize(Buffer.from(await apple.arrayBuffer()));
check(apple.ok && asz && asz[0] === 180 && asz[1] === 180, "apple-icon.png is a 180x180 PNG", asz ? asz.join("x") : "");
console.log(failed ? `\n${failed} CHECK(S) FAILED` : "\nALL CHECKS PASSED");
process.exit(failed ? 1 : 0);

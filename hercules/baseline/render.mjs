// Copyright (c) 2026 the Hercules contributors
// SPDX-License-Identifier: AGPL-3.0-only
// Usage: BASELINE_PASSWORD=<password> node render.mjs BASE_URL SLUG PROJECT_ID PAGE_ID ASSET_ID   (set by run.sh)
import { chromium } from "playwright-core";
const [BASE, SLUG, PID, PAGE, AID] = process.argv.slice(2);
const browser = await chromium.launch();
const ctx = await browser.newContext();
const page = await ctx.newPage();
const failed = [];
page.on("requestfailed", (r) => failed.push(r.url()));
const t0 = Date.now();
const tok = (await (await ctx.request.get(`${BASE}/auth/get-csrf-token/`)).json()).csrf_token;
const r = await ctx.request.post(`${BASE}/auth/sign-in/`, {
  form: { email: "admin@hercules.test", password: process.env.BASELINE_PASSWORD, csrfmiddlewaretoken: tok, next_path: "" },
  headers: { Referer: `${BASE}/`, Origin: BASE }, maxRedirects: 0,
});
if (r.status() !== 302) {
  await browser.close();
  throw new Error(`Unexpected sign-in status: ${r.status()}`);
}
const url = `${BASE}/${SLUG}/projects/${PID}/pages/${PAGE}/`;
await page.goto(url, { waitUntil: "domcontentloaded" });
const img = page.locator(".ProseMirror img").first();
let result;
try {
  await img.waitFor({ state: "visible", timeout: 60000 });
  await page.waitForFunction((el) => el.complete && el.naturalWidth > 0, await img.elementHandle(), { timeout: 30000 });
  const info = await img.evaluate((el) => ({ src: el.currentSrc, w: el.naturalWidth, h: el.naturalHeight }));
  // fetch the exact bytes the browser rendered, from the same session
  const body = await (await ctx.request.get(info.src)).body();
  const { createHash } = await import("node:crypto");
  result = { rendered: true, natural: `${info.w}x${info.h}`, src_has_asset: info.src.includes(AID), rendered_sha256: createHash("sha256").update(body).digest("hex") };
} catch (e) {
  result = { rendered: false, error: String(e).slice(0, 200), html: (await page.locator(".ProseMirror").first().innerHTML().catch(() => "")).slice(0, 300) };
}
result.sign_in = r.status();
result.failed_requests = failed.filter((u) => !u.includes("/_next/")).length;
result.seconds = (Date.now() - t0) / 1000;
console.log("RENDER", JSON.stringify(result));
await browser.close();
process.exit(result.rendered ? 0 : 1);

// Copyright (c) 2026 the Hercules contributors
// SPDX-License-Identifier: AGPL-3.0-only
// Usage: BASELINE_PASSWORD=<password> node render.mjs BASE_URL SLUG PROJECT_ID PAGE_ID ASSET_ID   (set by run.sh)
import { createHash } from "node:crypto";
import { inflateSync } from "node:zlib";
import { chromium } from "playwright-core";
const [BASE, SLUG, PID, PAGE, AID] = process.argv.slice(2);
function pixelHash(buf) {
  if (buf.readUInt32BE(0) !== 0x89504e47) throw new Error("not a PNG image");
  let pos = 8;
  const idat = [];
  let width = 0;
  let height = 0;
  while (pos < buf.length) {
    const len = buf.readUInt32BE(pos);
    const type = buf.toString("ascii", pos + 4, pos + 8);
    const chunk = buf.subarray(pos + 8, pos + 8 + len);
    pos += 12 + len;
    if (type === "IHDR") {
      width = chunk.readUInt32BE(0);
      height = chunk.readUInt32BE(4);
      if (chunk[8] !== 8 || chunk[9] !== 2) throw new Error("unsupported PNG format");
    } else if (type === "IDAT") {
      idat.push(chunk);
    } else if (type === "IEND") {
      break;
    }
  }
  const raw = inflateSync(Buffer.concat(idat));
  const stride = width * 3;
  const pixels = Buffer.alloc(height * stride);
  let prev = Buffer.alloc(stride);
  let p = 0;
  for (let y = 0; y < height; y++) {
    const filt = raw[p++];
    const row = Buffer.from(raw.subarray(p, p + stride));
    p += stride;
    for (let i = 0; i < stride; i++) {
      const left = i >= 3 ? row[i - 3] : 0;
      const above = prev[i];
      const corner = i >= 3 ? prev[i - 3] : 0;
      let predict = 0;
      if (filt === 1) predict = left;
      else if (filt === 2) predict = above;
      else if (filt === 3) predict = (left + above) >> 1;
      else if (filt === 4) {
        const q = left + above - corner;
        const pa = Math.abs(q - left);
        const pb = Math.abs(q - above);
        const pc = Math.abs(q - corner);
        predict = pa <= pb && pa <= pc ? left : pb <= pc ? above : corner;
      } else if (filt !== 0) throw new Error("unsupported PNG filter");
      row[i] = (row[i] + predict) & 255;
    }
    row.copy(pixels, y * stride);
    prev = row;
  }
  return createHash("sha256").update(pixels).digest("hex");
}
const browser = await chromium.launch();
const ctx = await browser.newContext();
const page = await ctx.newPage();
const failed = [];
// A request the page cancels itself (net::ERR_ABORTED) is not a failure; every failure is logged with its URL.
page.on("requestfailed", (r) => {
  const error = r.failure()?.errorText ?? "";
  console.error(`REQUESTFAILED ${error} ${r.url()}`);
  if (error !== "net::ERR_ABORTED") failed.push(r.url());
});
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
  result = { rendered: true, natural: `${info.w}x${info.h}`, src_has_asset: info.src.includes(AID), rendered_sha256: pixelHash(body) };
} catch (e) {
  result = { rendered: false, error: String(e).slice(0, 200), html: (await page.locator(".ProseMirror").first().innerHTML().catch(() => "")).slice(0, 300) };
}
result.sign_in = r.status();
result.failed_requests = failed.filter((u) => !u.includes("/_next/")).length;
result.seconds = (Date.now() - t0) / 1000;
console.log("RENDER", JSON.stringify(result));
await browser.close();
process.exit(result.rendered ? 0 : 1);

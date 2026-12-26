// Copyright (c) 2026 the Hercules contributors
// SPDX-License-Identifier: AGPL-3.0-only
// Synthetic fixture member using the web editor.
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { createInterface } from "node:readline";
import { chromium } from "playwright-core";

const [base, itemURL, pageURL, pdfName, pdfPath, pdfSha256] = process.argv.slice(2);
// The person's browser stays on loopback: every page request, redirect, WebSocket and context.request
// call is checked. Only URLs the fixture stores as content (stored-urls.txt) are tolerated, never fetched.
const stored = new Set(
  readFileSync(new URL("./stored-urls.txt", import.meta.url), "utf8")
    .split("\n")
    .filter((line) => line.trim() && !line.startsWith("#"))
    .map((line) => line.split(" # ")[0].trim()),
);
const outside = new Set();
const loopback = (url) => {
  const { protocol, hostname } = new URL(url);
  return !["http:", "https:", "ws:", "wss:"].includes(protocol) || ["localhost", "127.0.0.1", "[::1]"].includes(hostname);
};
const note = (url) => {
  if (!loopback(url) && !stored.has(url)) outside.add(url);
  return loopback(url);
};
const browser = await chromium.launch({ args: ["--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost"] });
let context;
// context.request does not pass through the browser, so follow its redirects one checked hop at a time.
async function get(url) {
  for (let hop = 0; hop < 5; hop += 1) {
    if (!note(url)) throw new Error(`refused non-loopback request ${url}`);
    const response = await context.request.get(url, { maxRedirects: 0 });
    const location = response.headers().location;
    if (response.status() < 300 || response.status() > 399 || !location) return response;
    url = new URL(location, url).href;
  }
  throw new Error(`more than 5 redirects, last ${url}`);
}
try {
  context = await browser.newContext();
  context.setDefaultTimeout(30000);
  context.on("request", (request) => note(request.url()));
  context.on("page", (page) => page.on("websocket", (socket) => note(socket.url())));
  await context.route((url) => !loopback(url.href), (route) => route.abort("blockedbyclient"));
  const csrf = await get(`${base}/auth/get-csrf-token/`);
  const { csrf_token } = await csrf.json();
  if (!note(`${base}/auth/sign-in/`)) throw new Error(`refused non-loopback request ${base}/auth/sign-in/`);
  const login = await context.request.post(`${base}/auth/sign-in/`, {
    form: { email: "member.w2@hercules.test", password: process.env.EXIT_PASSWORD, csrfmiddlewaretoken: csrf_token, next_path: "" },
    headers: { Referer: `${base}/`, Origin: base },
    maxRedirects: 0,
  });
  if (login.status() !== 302) throw new Error(`Sign-in returned HTTP ${login.status()}`);

  const item = await context.newPage();
  await item.goto(itemURL, { waitUntil: "domcontentloaded" });
  await item.getByText(pdfName).first().waitFor();
  // The person opens the attachment through the signed-in web session (asset view, then the signed link).
  const download = await get(`${base}${pdfPath}`);
  if (download.status() !== 200) throw new Error(`PDF download returned HTTP ${download.status()}`);
  const digest = createHash("sha256").update(await download.body()).digest("hex");
  if (digest !== pdfSha256) throw new Error(`PDF download sha256 ${digest} differs from ${pdfSha256}`);
  await item.getByText("W34 agent description").first().waitFor();
  await item.close();

  const page = await context.newPage();
  await page.goto(pageURL, { waitUntil: "domcontentloaded" });
  const body = page.locator(".ProseMirror").filter({ hasText: "W34 agent paragraph" }).first();
  const paragraph = body.locator("p").filter({ hasText: "W34 agent paragraph" }).first();
  await paragraph.waitFor();
  const image = body.locator("img").first();
  await image.waitFor({ state: "visible" });
  await page.waitForFunction(
    (element) => element.complete && element.naturalWidth === 64 && element.naturalHeight === 64,
    await image.elementHandle(),
  );
  await paragraph.click();
  await page.keyboard.press("End");
  await page.keyboard.type(" and human words");
  await page.waitForTimeout(13000); // The live editor debounces saves by 10 seconds.
  if (outside.size) throw new Error("the browser requested a non-loopback URL");
  console.log("EDITED");
  const input = createInterface({ input: process.stdin });
  for await (const line of input) {
    if (line.trim() === "close") break;
  }
  input.close();
} finally {
  await browser.close();
  for (const url of outside) {
    console.error(
      `EXIT FAIL product: the browser requested ${url} (not loopback, not in hercules/agent/stored-urls.txt); remove the request or list it with a reason`,
    );
  }
  if (outside.size) process.exitCode = 1;
}

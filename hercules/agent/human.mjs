// Copyright (c) 2026 the Hercules contributors
// SPDX-License-Identifier: AGPL-3.0-only
// Synthetic fixture member using the web editor.
import { createHash } from "node:crypto";
import { createInterface } from "node:readline";
import { chromium } from "playwright-core";

const [base, itemURL, pageURL, pdfName, pdfPath, pdfSha256] = process.argv.slice(2);
const browser = await chromium.launch();
try {
  const context = await browser.newContext();
  context.setDefaultTimeout(30000);
  const csrf = await context.request.get(`${base}/auth/get-csrf-token/`);
  const { csrf_token } = await csrf.json();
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
  const download = await context.request.get(`${base}${pdfPath}`);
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
  console.log("EDITED");
  const input = createInterface({ input: process.stdin });
  for await (const line of input) {
    if (line.trim() === "close") break;
  }
  input.close();
} finally {
  await browser.close();
}

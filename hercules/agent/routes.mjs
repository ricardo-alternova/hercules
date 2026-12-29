// Copyright (c) 2026 the Hercules contributors
// SPDX-License-Identifier: AGPL-3.0-only
/* oxlint-disable no-await-in-loop -- Browser actions and their observations must stay in order. */
// Usage: PW_MODULE=/path/to/playwright-core/index.mjs CHROMIUM_EXE=/path/to/headless-shell
//        node hercules/agent/routes.mjs BASE PASSWORD_FILE
import { readFile } from "node:fs/promises";

const [baseArg, passwordFile] = process.argv.slice(2);
const baseURL = new URL(baseArg);
if (
  !passwordFile ||
  baseURL.protocol !== "http:" ||
  !["localhost", "127.0.0.1", "[::1]"].includes(baseURL.hostname) ||
  baseURL.href !== baseURL.origin + "/"
) {
  throw new Error("Use an HTTP loopback copy and its password file");
}
const base = baseURL.origin;
const oracle = (await readFile(new URL("./routes-w5.txt", import.meta.url), "utf8")).trim().split("\n");
const password = (await readFile(passwordFile, "utf8")).trim();
const { chromium } = process.env.PW_MODULE ? await import(process.env.PW_MODULE) : await import("playwright-core");
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM_EXE,
  args: [
    "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost",
    "--proxy-server=http://127.0.0.1:1",
    "--proxy-bypass-list=localhost",
    "--disable-background-networking",
  ],
});

async function stableVerdict(page, userId) {
  let last = "";
  let repeats = 0;
  const deadline = Date.now() + 20000;
  while (repeats < 3 && Date.now() < deadline) {
    await page.waitForTimeout(700);
    const text = await page.evaluate(() => document.body.innerText.replace(/\s+/g, " ").slice(0, 4000));
    let verdict = "ok";
    // The not-found screens' own words, not any «404» (a file name on the page can hold one).
    if (/page not found|doesn't exist|does not exist/i.test(text)) verdict = "NOTFOUND";
    else if (/don't have access|not authorized|no access|permission|isn't available to you/i.test(text))
      verdict = "DENIED";
    else if (/something went wrong|unexpected error/i.test(text)) verdict = "ERROR";
    else if (/loading/i.test(text) && text.length < 200) verdict = "LOADING";
    const current = page.url().replace(base, "").replace(userId, "ME") + " " + verdict;
    repeats = current === last ? repeats + 1 : 1;
    last = current;
  }
  return last + (repeats < 3 ? " UNSTABLE" : "");
}

let differences = 0;
try {
  for (const role of ["owner", "member", "guest"]) {
    const context = await browser.newContext({ serviceWorkers: "block", viewport: { width: 1440, height: 900 } });
    await context.route(
      (url) => url.origin !== base,
      (route) => route.abort("blockedbyclient")
    );
    context.setDefaultTimeout(15000);
    const noRedirect = { maxRedirects: 0 };
    const csrf = await context.request.get(base + "/auth/get-csrf-token/", noRedirect);
    const { csrf_token } = await csrf.json();
    const login = await context.request.post(base + "/auth/sign-in/", {
      ...noRedirect,
      form: { email: role + ".w2@hercules.test", password, csrfmiddlewaretoken: csrf_token, next_path: "" },
      headers: { Referer: base + "/", Origin: base },
    });
    if (login.status() !== 302 || login.headers().location?.includes("error_code")) {
      throw new Error(`Sign-in failed for ${role} with HTTP ${login.status()}`);
    }
    const response = await context.request.get(base + "/api/users/me/", noRedirect);
    const { id } = await response.json();
    if (!id) throw new Error(`Missing user ID for ${role}`);
    const page = await context.newPage();
    const rows = oracle.filter((row) => row.startsWith(role + " "));
    if (rows.length !== 61) throw new Error(`Expected 61 routes for ${role}`);
    for (const expected of rows) {
      const [, route] = expected.split(" ");
      if (!route.startsWith("/") || route.startsWith("//")) throw new Error("Invalid fixture route");
      let actual;
      try {
        await page.goto(base + route.replace(/OWNER/g, id), { waitUntil: "domcontentloaded" });
        await page.waitForLoadState("networkidle", { timeout: 15000 }).catch(() => {});
        await page
          .waitForFunction(() => document.body.innerText.trim().length > 30, null, { timeout: 15000 })
          .catch(() => {});
        actual = role + " " + route + " " + (await stableVerdict(page, id));
      } catch (error) {
        actual = role + " " + route + " ERROR " + error.message;
      }
      console.log(actual);
      if (actual !== expected) {
        differences += 1;
        console.error(`Expected: ${expected}\nObserved: ${actual}`);
      }
    }
    await context.close();
  }
} finally {
  await browser.close();
}
console.log(`Route contract: ${oracle.length} reads, ${differences} differences`);
if (differences) process.exitCode = 1;

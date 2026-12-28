// Copyright (c) 2026 the Hercules contributors
// SPDX-License-Identifier: AGPL-3.0-only
import assert from "node:assert/strict";
const expected = {
  dup: { retainedAfterLostAnswer: true, onServerAfterFirst: 1, onServerAfterRetry: 1 },
  api: { replay: true, conflict: true, noHeader: true },

  pagelive: {
    onServerAfterReconnect: true,
  },
  desc: {
    unsavedShownOffline: true,
    editorKeepsText: true,
    savedAfterReconnect: true,
  },
  descbg: {
    unsavedShownAfterFailure: true,
    editorKeepsText: true,
    savedAfterResume: true,
  },
  comment: {
    editorKeepsTextAfterFailure: true,
    onServerAfterRetry: 1,
    editorClearedAfterSuccess: true,
  },
  upload: {
    retryShown: true,
    visibleAdded: 1,
    recordsAdded: 1,
  },
  uploadlost: {
    retryShown: true,
    visibleAdded: 1,
    recordsAdded: 1,
  },
  uploadremove: {
    removeShown: true,
    visibleAdded: 0,
    recordsAdded: 0,
  },
  stale: {
    reloadedWhileUnsaved: false,
    savedBeforeReload: true,
    reloadedAfterSave: true,
  },
  draftresume: {
    draftKept: true,
    workItemShown: true,
  },
  resume: {
    editorKeepsTextAfterRevalidation: true,
    savedWhenServerBack: true,
  },
};
// W6.3 fault tests on a disposable copy: one case per research Q3 row plus the W6.3 cases.
// Usage: PW_FILE=<password file> DB=<db container> node faults.mjs BASE case[,case]
// Every non-loopback request is aborted (guard). Synthetic fixture users only.
import { execFileSync } from "node:child_process";
import { readFile } from "node:fs/promises";
import { chromium } from "playwright-core";

const password = process.env.COMPAT_PASSWORD ?? (await readFile(process.env.PW_FILE, "utf8")).trim();
const WS = "w2-north",
  P = "f68ab87f-147a-438b-ae82-e9753939feed";
const ISSUE = "25ad202a-c1cd-451d-b77e-489dd45c0f57",
  PAGE = "ac2fb47c-d52b-4f6c-a785-d2b983b69421";
const blocked = [];
const ARGS = [
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1",
  "--proxy-server=http://127.0.0.1:1",
  "--proxy-bypass-list=localhost;127.0.0.1",
  "--disable-background-networking",
  "--disable-component-update",
  "--disable-sync",
  "--no-first-run",
];
async function launch() {
  return chromium.launch({ executablePath: process.env.CHROMIUM_EXE, args: ARGS });
}
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
function loopback(url) {
  return ["localhost", "127.0.0.1"].includes(url.hostname);
}
async function guard(context) {
  await context.route(
    (url) => /^(http|https):$/.test(url.protocol) && !loopback(url),
    (route) => {
      blocked.push(route.request().url());
      return route.abort("blockedbyclient");
    }
  );
  await context.routeWebSocket(
    (url) => !loopback(url),
    (socket) => {
      blocked.push(socket.url());
      return socket.close();
    }
  );
}
async function signIn(c, base, email) {
  let t = await c.request.get(base + "/auth/get-csrf-token/");
  if (t.status() === 429) {
    await new Promise((r) => setTimeout(r, ((+t.headers()["retry-after"] || 60) + 1) * 1000));
    t = await c.request.get(base + "/auth/get-csrf-token/");
  }
  const token = (await t.json()).csrf_token;
  const r = await c.request.post(base + "/auth/sign-in/", {
    form: { email, password, csrfmiddlewaretoken: token, next_path: "" },
    headers: { Referer: base + "/", Origin: base },
    maxRedirects: 0,
  });
  if (r.status() !== 302 || (r.headers().location || "").includes("error_code"))
    throw new Error("sign-in " + email + " " + r.status() + " " + r.headers().location);
}
async function send(c, base, method, path, data) {
  const csrf = (await c.cookies(base)).find((k) => k.name.includes("csrf"));
  const r = await c.request.fetch(base + path, {
    method,
    data,
    headers: { Origin: base, Referer: base + "/", "X-CSRFToken": csrf?.value || "" },
    maxRedirects: 0,
  });
  return { status: r.status(), body: await r.text() };
}
const [base, casesArg] = process.argv.slice(2);
const cases = casesArg?.split(",") ?? Object.keys(expected);
if (!/^https?:\/\/(localhost|127\.0\.0\.1):\d+$/.test(base)) throw new Error("A loopback origin is required");
const browser = await launch();
const R = { base, blocked };
const stamp = Date.now();
const OWNER = "owner.w2@hercules.test";
const observer = await browser.newContext({ serviceWorkers: "block" });
await guard(observer);
await signIn(observer, base, OWNER);
const issuePath = `/api/workspaces/${WS}/projects/${P}/issues/${ISSUE}/`;
const commentsPath = `/api/workspaces/${WS}/projects/${P}/issues/${ISSUE}/comments/`;
const issuesPath = `/api/workspaces/${WS}/projects/${P}/issues/`;
const pagePath = `/api/workspaces/${WS}/projects/${P}/pages/${PAGE}/`;
const count = async (path, m) => (await send(observer, base, "GET", path)).body.split(m).length - 1;
// Comments carrying the marker, by id (the body repeats the text in comment_html and comment_stripped).
const comments = async (m) => {
  const body = JSON.parse((await send(observer, base, "GET", commentsPath)).body);
  return (Array.isArray(body) ? body : (body.results ?? [])).filter((x) => (x.comment_html || "").includes(m)).length;
};
const sql = (q) =>
  execFileSync("docker", [
    "exec",
    process.env.DB,
    "sh",
    "-c",
    `PGPASSWORD="$POSTGRES_PASSWORD" psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "${q}"`,
  ])
    .toString()
    .trim();

async function ctx(email, viewport = { width: 390, height: 844 }) {
  const c = await browser.newContext({
    serviceWorkers: "block",
    viewport,
    isMobile: viewport.width < 500,
    hasTouch: viewport.width < 500,
  });
  await guard(c);
  await signIn(c, base, email);
  return c;
}
async function openIssue(c) {
  const p = await c.newPage();
  await p.goto(`${base}/${WS}/projects/${P}/issues/${ISSUE}/`, { waitUntil: "networkidle" });
  await sleep(2500);
  return p;
}
const desc = (p) => p.locator(".ProseMirror").first();
const descText = async (p) =>
  await desc(p)
    .innerText()
    .catch(() => "");
async function typeDesc(p, text) {
  await desc(p).click();
  await p.keyboard.press("Control+End");
  await p.keyboard.insertText(" " + text);
}
const comment = (p) => p.locator(`#add_comment_${ISSUE} .ProseMirror`);
async function typeComment(p, text) {
  const e = comment(p);
  await e.scrollIntoViewIfNeeded();
  await e.click();
  await p.keyboard.insertText(text);
}
const clickComment = (p) => p.getByRole("button", { name: "Comment", exact: true }).click();
const bodyHas = async (p, s) =>
  (
    await p
      .locator("body")
      .innerText()
      .catch(() => "")
  ).includes(s);
// Headless Chromium never hides a tab; this sends the events a real return from the background sends.
const background = (p) =>
  p.evaluate(async () => {
    // oxlint-disable-next-line unicorn/consistent-function-scoping -- Playwright serializes the enclosing callback.
    const set = (v) => Object.defineProperty(document, "visibilityState", { value: v, configurable: true });
    set("hidden");
    document.dispatchEvent(new Event("visibilitychange"));
    await new Promise((r) => setTimeout(r, 500));
    set("visible");
    document.dispatchEvent(new Event("visibilitychange"));
    window.dispatchEvent(new Event("focus"));
  });
const failPatch = (p, mode) =>
  p.route(
    (u) => u.pathname === issuePath,
    (r) => (r.request().method() === "PATCH" && mode.on ? r.fulfill({ status: 503, body: "{}" }) : r.continue())
  );

// Q3 row 1: live page, offline typing then reconnect.
if (cases.includes("pagelive")) {
  const M = "PAGERECONNECT" + stamp,
    c = await ctx(OWNER),
    p = await c.newPage();
  await p.goto(`${base}/${WS}/projects/${P}/pages/${PAGE}/`, { waitUntil: "networkidle" });
  await sleep(3000);
  await desc(p).click();
  await p.keyboard.press("Control+End");
  await c.setOffline(true);
  await p.keyboard.insertText(" " + M);
  await sleep(2000);
  await c.setOffline(false);
  await p.evaluate(() => window.dispatchEvent(new Event("online")));
  await sleep(14000);
  R.pagelive = { onServerAfterReconnect: (await count(pagePath, M)) > 0 };
  await c.close();
}
// Q3 row 2: description typed offline, then reconnect.
if (cases.includes("desc")) {
  const M = "DESCOFFLINE" + stamp,
    c = await ctx(OWNER),
    p = await openIssue(c);
  await c.setOffline(true);
  await typeDesc(p, M);
  await sleep(3500);
  const unsavedShown = await bodyHas(p, "Unsaved");
  await c.setOffline(false);
  await p.evaluate(() => window.dispatchEvent(new Event("online")));
  await sleep(4000);
  R.desc = {
    unsavedShownOffline: unsavedShown,
    editorKeepsText: (await descText(p)).includes(M),
    savedAfterReconnect: (await count(issuePath, M)) > 0,
  };
  await c.close();
}
// Q3 row 3: a save fails while online, then the tab returns from the background.
if (cases.includes("descbg")) {
  const M = "DESCBG" + stamp,
    c = await ctx(OWNER),
    p = await openIssue(c),
    mode = { on: true };
  await failPatch(p, mode);
  await typeDesc(p, M);
  await sleep(3500);
  const unsavedShown = await bodyHas(p, "Unsaved");
  mode.on = false;
  await background(p);
  await sleep(4000);
  R.descbg = {
    unsavedShownAfterFailure: unsavedShown,
    editorKeepsText: (await descText(p)).includes(M),
    savedAfterResume: (await count(issuePath, M)) > 0,
  };
  await c.close();
}
// Q3 row 4: comment submitted offline.
if (cases.includes("comment")) {
  const M = "COMMENTOFFLINE" + stamp,
    c = await ctx(OWNER),
    p = await openIssue(c);
  await typeComment(p, M);
  await c.setOffline(true);
  await clickComment(p);
  await sleep(2500);
  const kept = (await comment(p).innerText()).includes(M);
  await c.setOffline(false);
  await sleep(1000);
  if (kept) {
    await clickComment(p);
    await sleep(2500);
  }
  R.comment = {
    editorKeepsTextAfterFailure: kept,
    onServerAfterRetry: await comments(M),
    editorClearedAfterSuccess: !(await comment(p).innerText()).includes(M),
  };
  await c.close();
}
// Q3 row 5: the comment is stored but the response is lost; the user retries.
if (cases.includes("dup")) {
  const M = "COMMENTLOST" + stamp,
    c = await ctx(OWNER),
    p = await openIssue(c);
  let lose = true;
  await p.route(/\/comments\/$/, async (r) => {
    if (r.request().method() !== "POST" || !lose) return r.continue();
    lose = false;
    await r.fetch();
    await r.abort("connectionreset");
  });
  await typeComment(p, M);
  await clickComment(p);
  await sleep(2500);
  const kept = (await comment(p).innerText()).includes(M);
  const first = await comments(M);
  if (kept) await clickComment(p);
  await sleep(2500);
  R.dup = {
    retainedAfterLostAnswer: kept,
    onServerAfterFirst: first,
    onServerAfterRetry: await comments(M),
  };
  await c.close();
}

// Q3 row 7: upload cut at /uploads, then retry; and the upload succeeds but the confirmation is lost.
async function attachmentRows() {
  return +sql(
    `select count(*) from file_assets where issue_id='${ISSUE}' and entity_type='ISSUE_ATTACHMENT' and deleted_at is null`
  );
}
async function attachmentsVisible() {
  return JSON.parse(
    (await send(observer, base, "GET", `/api/assets/v2/workspaces/${WS}/projects/${P}/issues/${ISSUE}/attachments/`))
      .body
  ).length;
}
async function uploadCase(name, failRoute, remove = false) {
  const c = await ctx(OWNER, { width: 1440, height: 900 }),
    p = await openIssue(c);
  const rowsBefore = await attachmentRows(),
    visibleBefore = await attachmentsVisible();
  let fail = true;
  await p.route(failRoute.pattern, async (r) => {
    if (r.request().method() !== failRoute.method || !fail) return r.continue();
    fail = false;
    if (failRoute.afterServer) {
      await r.fetch();
    }
    await r.abort("connectionreset");
  });
  const file = {
    name: `${name}-${stamp}.txt`,
    mimeType: "text/plain",
    buffer: Buffer.from("synthetic attachment " + stamp),
  };
  await p.locator('input[type="file"]').first().setInputFiles(file);
  await sleep(4000);
  const action = p
    .getByRole("status")
    .filter({ hasText: "Upload failed" })
    .getByRole("button", { name: remove ? "Remove" : "Retry", exact: true });
  const shown = await action.isVisible().catch(() => false);
  if (shown) await action.click();
  else await p.locator('input[type="file"]').first().setInputFiles(file);
  await sleep(4000);
  R[name] = {
    [remove ? "removeShown" : "retryShown"]: shown,
    visibleAdded: (await attachmentsVisible()) - visibleBefore,
    recordsAdded: (await attachmentRows()) - rowsBefore,
  };
  await c.close();
}
if (cases.includes("upload"))
  await uploadCase("upload", { pattern: /\/uploads\/?/, method: "POST", afterServer: false });
if (cases.includes("uploadlost"))
  await uploadCase("uploadlost", { pattern: /\/attachments\/[0-9a-f-]+\/$/, method: "PATCH", afterServer: true });
if (cases.includes("uploadremove"))
  await uploadCase("uploadremove", { pattern: /\/uploads\/?/, method: "POST", afterServer: false }, true);
// Q3 row 8: a new deploy while text is unsaved (the stale-asset handler fires).
if (cases.includes("stale")) {
  const M = "DESCSTALE" + stamp,
    c = await ctx(OWNER),
    p = await openIssue(c),
    mode = { on: true };
  let loads = 0;
  p.on("load", () => loads++);
  await failPatch(p, mode);
  await typeDesc(p, M);
  await sleep(3000);
  await p.evaluate(() => sessionStorage.removeItem("__plane_chunk_reload"));
  await p.evaluate(() => window.dispatchEvent(new Event("vite:preloadError", { cancelable: true })));
  await sleep(3000);
  const reloadedWhileUnsaved = loads > 0;
  mode.on = false;
  await background(p);
  await sleep(5000);
  R.stale = { reloadedWhileUnsaved, savedBeforeReload: (await count(issuePath, M)) > 0, reloadedAfterSave: loads > 0 };
  await c.close();
}
// Q3 row 9: return from background revalidates without replacing local text.
if (cases.includes("resume")) {
  const M = "DESCRESUME" + stamp,
    c = await ctx(OWNER),
    p = await openIssue(c),
    mode = { on: true };
  await failPatch(p, mode);
  await typeDesc(p, M);
  await sleep(3500);
  await background(p);
  await p.evaluate(() => window.dispatchEvent(new Event("online")));
  await sleep(4000);
  const kept = (await descText(p)).includes(M);
  mode.on = false;
  await background(p);
  await sleep(4000);
  R.resume = { editorKeepsTextAfterRevalidation: kept, savedWhenServerBack: (await count(issuePath, M)) > 0 };
  await c.close();
}
// Q3 row 9, comment box: an unsent comment survives a revalidation that fails offline and the reconnect.
if (cases.includes("draftresume")) {
  const M = "DRAFTRESUME" + stamp,
    c = await ctx(OWNER),
    p = await openIssue(c);
  await typeComment(p, M);
  await c.setOffline(true);
  await background(p);
  await sleep(3000);
  await c.setOffline(false);
  await p.evaluate(() => window.dispatchEvent(new Event("online")));
  await background(p);
  await sleep(4000);
  R.draftresume = {
    draftKept: (
      await comment(p)
        .innerText()
        .catch(() => "")
    ).includes(M),
    workItemShown: await desc(p)
      .isVisible()
      .catch(() => false),
  };
  await c.close();
}

// Idempotency through the API (route contract): with and without the header.
if (cases.includes("api")) {
  const post = async (path, data, key) => {
    const csrf = (await observer.cookies(base)).find((k) => k.name.includes("csrf"));
    const r = await observer.request.post(base + path, {
      data,
      headers: {
        Origin: base,
        Referer: base + "/",
        "X-CSRFToken": csrf?.value || "",
        ...(key ? { "Idempotency-Key": key } : {}),
      },
    });
    const body = await r.json().catch(() => ({}));
    return {
      status: r.status(),
      id: body.id,
      replayed: r.headers()["idempotent-replayed"] ?? null,
      code: body.code ?? null,
      keys: Object.keys(body).length,
    };
  };
  const C = { comment_html: "<p>Synthetic idempotency comment</p>" },
    W = { name: `APIKEY${stamp}` };
  const checkCreate = async (path, original, changed) => {
    const key = `retry-${stamp}`;
    const first = await post(path, original, key);
    const replay = await post(path, original, key);
    const conflict = await post(path, changed, key);
    const withoutHeader = await post(path, original);
    const alsoWithoutHeader = await post(path, original);
    assert.equal(first.status, 201);
    assert.equal(replay.status, 201);
    assert.equal(replay.replayed, "true");
    assert.equal(replay.id, first.id);
    assert.equal(replay.keys, first.keys);
    assert.equal(conflict.status, 409);
    assert.equal(conflict.code, "idempotency_key_reused");
    assert.equal(withoutHeader.status, 201);
    assert.equal(alsoWithoutHeader.status, 201);
    assert.notEqual(withoutHeader.id, alsoWithoutHeader.id);
  };
  await checkCreate(commentsPath, C, { comment_html: "<p>Changed</p>" });
  await checkCreate(issuesPath, W, { name: "Changed" });
  R.api = { replay: true, conflict: true, noHeader: true };
}

console.log(JSON.stringify(R, null, 2));
await browser.close();
assert.deepEqual(blocked, []);
for (const name of cases) assert.deepEqual(R[name], expected[name], name);

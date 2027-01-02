// Copyright (c) 2026 the Hercules contributors
// SPDX-License-Identifier: AGPL-3.0-only
import assert from "node:assert/strict";
const expected = {
  expiry: {
    dialogShown: true,
    urlStayed: true,
    textKept: true,
    dialogClosed: true,
    invalidShown: true,
    saved: true,
    focusInEditor: true,
  },
  expiryother: {
    dialogShown: true,
    editorShowsText: false,
    signedInAsMember: true,
    savedOnServer: false,
    notice: true,
  },
  expirycode: { noPassword: true, requested: true, codeSubmitted: true, saved: true },
  expiryoauth: { noPassword: true, warning: true, noForm: true, noDescription: true, unsaved: true },
  othertab: {
    tabBUrl: "/?signed_out=other_tab",
    documentReplaced: true,
    leftInTime: true,
    banner: "You signed out in another tab.",
  },
  othertabunsaved: {
    tabBUrl: "/?signed_out=other_tab_unsaved",
    documentReplaced: true,
    leftInTime: true,
    banner: "You signed out in another tab. Some text in this tab wasn't saved.",
  },
  livestore: { editors: 2, beforeSignOut: { title: false, body: false }, after16s: { title: true, body: true } },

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
    focusKept: true,
    deletionActivities: 0,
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
  uploadexpired: { retryShown: true, resigned: 1, visibleAdded: 1, recordsAdded: 1 },
  remove403: { removeFailedShown: true, dismissShown: true, rowGone: true, focusKept: true },
  remove404: { removeFailedShown: true, dismissShown: true, rowGone: true, focusKept: true },
  uploadlostremove: { listedAfterRefresh: true, rowsShownAfterRemove: 0, countBackToStart: true, recordsAdded: 0 },
  composerswitch: {
    keptOnFirst: true,
    prompted: true,
    otherItemEmpty: true,
    otherItemCommentDisabled: true,
    firstItemEmptyOnReturn: true,
  },
  crossaccount: { unsavedShown: true, savedOnServer: false, savedAsMember: false, notice: true },
  crossaccountcomment: { keptAfterFailure: true, posted: 0, notice: true },
  expbg: { dialogShown: true, notFoundShown: false, textKept: true, saved: true },
  expbgpeek: { dialogShown: true, notFoundShown: false, textKept: true, saved: true },
  dialog844: { signInInView: true, closedAfterSignIn: true },
  layout768: { nameVisible: true, removeInsideRow: true, badgeClearOfCrumbs: true },
  unsavedreach: { reachedByTab: true, tooltipOnFocus: true, tooltipOnTap: true, statusText: true },
  updatenotice: { withUnsaved: true, commentOnlyToast: true },
  linkunsaved: { prompted: true, stayedWithText: true, savedAfterStay: true },
  offlinedialog: { offlineError: true, textKept: true, closed: true, saved: true },
  retry30: { unsavedShown: true, notSavedBefore: true, savedAfter30s: true, badgeCleared: true },
  peekesc: { unsavedShown: true, stayedOnCancel: true, closedOnLeave: true, savedAfterLeave: true },
  peekclose: { unsavedShown: true, stayedOnCancel: true, closedOnLeave: true, savedAfterLeave: true },
  back: { unsavedShown: true, stayedOnCancel: true, leftOnLeave: true, sameDocument: true, savedAfterLeave: true },
  signoutunsaved: { prompted: true, stillSignedIn: true, textKept: true },
  stalechunk: {
    missingChunks: true,
    textKept: true,
    reloadedWhileUnsaved: false,
    saved: true,
    reloadedAfterSave: true,
  },
  dialogtrap: { shortcuts: true, install: true, installFocusReturned: true, session: true },
  peekoffline: { loadingOffline: true, editorsOnline: true, navigations: 0 },
  editorchunk: {
    lazyRequest: true,
    inBox: true,
    pageKept: true,
    reloadsBeforeRetry: 0,
    reloadsAfterRetry: 1,
    inBoxAfterReload: true,
    waitedForSave: true,
    storedBeforeReload: true,
  },
  // W7.2 fix-verify (rulings 226 to 229): the lazy editors and chart before they load and when they fail.
  chartchunk: {
    lazyRequest: true,
    inBox: true,
    pageKept: true,
    reloadsBeforeRetry: 0,
    reloadsAfterRetry: 1,
    inBoxAfterReload: true,

    loadingStatus: true,
  },
  modalpremount: { discardConfirms: true, created: true, processingToast: false },
  modaledit: { submitted: true, nameSaved: true, descriptionKept: true },
  chunkunsaved: { reloads: 0, titleKept: true, inBox: true, retryKeptTitle: true },
  peekreconnect: { offlineDuringLoad: true, errorPage: false, editorsOnline: true, navigations: 0 },
  historyearly: {
    pendingCopyDisabled: true,
    pendingRestoreDisabled: true,
    closedWithoutApplying: false,
    restored: true,
  },
  loadingbox: {
    1440: { listFill: true, cls: 0 },
    768: { listFill: true, cls: 0 },
    390: { listFill: true, cls: 0 },
  },
  focusforward: {
    1440: {
      composerBoxFocused: true,
      composerEditorFocused: true,
      composerTyped: true,
      modalBoxFocused: true,
      modalEditorFocused: true,
    },
    390: {
      composerBoxFocused: true,
      composerEditorFocused: true,
      composerTyped: true,
      modalBoxFocused: true,
      modalEditorFocused: true,
    },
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
const waitForAuthBudget = (response) => {
  const seconds = (Number(response.headers()["retry-after"]) || 60) + 1;
  console.error(`AUTHWAIT ${new Date().toISOString()} ${new URL(response.url()).pathname} ${seconds}s`);
  return new Promise((resolve) => setTimeout(resolve, seconds * 1000));
};
async function submitSessionSignIn(page, submit) {
  const [csrf] = await Promise.all([
    page.waitForResponse((response) => new URL(response.url()).pathname === "/auth/get-csrf-token/", {
      timeout: 10000,
    }),
    submit.click(),
  ]);
  if (csrf.status() === 429) {
    // The synthetic sign-ins share the anonymous request budget.
    await waitForAuthBudget(csrf);
    await submit.click();
  }
}
async function signIn(c, base, email) {
  let t = await c.request.get(base + "/auth/get-csrf-token/");
  if (t.status() === 429) {
    await waitForAuthBudget(t);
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
const selected = casesArg?.split(",") ?? Object.keys(expected);
const cases = {
  includes(name) {
    if (!selected.includes(name)) return false;
    console.error(`CASE ${new Date().toISOString()} ${name}`);
    return true;
  },
};
if (!/^https?:\/\/(localhost|127\.0\.0\.1):\d+$/.test(base)) throw new Error("A loopback origin is required");
const browser = await launch();
const R = { base, blocked };
const stamp = Date.now();
const OWNER = "owner.w2@hercules.test";
const MEMBER = "member.w2@hercules.test";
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
  await editorReady(p);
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
// W7.4a: a case waits for the event it asserts, never for a fixed delay. until() resolves as soon as check() is truthy
// and after `bound` ms returns the last observation, so the assertion below still decides; a bound is a ceiling only.
// A fixed sleep stays only for one of two reasons, named first in its «// kept:» note: «window» (the assertion is
// that nothing happens in the window) or «no marker» (the precondition has no observable marker to wait for).
async function until(check, bound) {
  const end = Date.now() + bound;
  for (;;) {
    // oxlint-disable-next-line no-await-in-loop -- one observation at a time
    const value = await Promise.resolve()
      .then(check)
      .catch(() => false);
    if (value || Date.now() >= end) return value;
    // oxlint-disable-next-line no-await-in-loop -- the poll interval
    await sleep(100);
  }
}
// A loaded screen is ready once its first editor accepts input; a page also once it stops syncing.
const editorReady = (p) =>
  p
    .locator('.ProseMirror[contenteditable="true"]')
    .first()
    .waitFor({ timeout: 15000 })
    .catch(() => {});
const pageReady = async (p) => {
  await editorReady(p);
  await until(async () => !(await bodyHas(p, "Syncing…")), 15000);
};
const waitUnsaved = (p) => until(() => bodyHas(p, "Unsaved"), 10000);
const waitSaved = (m) => until(async () => (await count(issuePath, m)) > 0, 15000);
const statusHas = async (p, text) =>
  (
    await p
      .getByRole("status")
      .filter({ hasText: "Unsaved" })
      .innerText()
      .catch(() => "")
  ).includes(text);
const COMMENT_FAILED = "Your comment wasn't posted.";
// The description save sent after the session ended has been refused (401), so no late refusal reopens the dialog.
const expiredSave = (p) =>
  p
    .waitForResponse((r) => new URL(r.url()).pathname === issuePath && r.request().method() === "PATCH", {
      timeout: 10000,
    })
    .catch(() => {});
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
  await pageReady(p);
  await desc(p).click();
  await p.keyboard.press("Control+End");
  await c.setOffline(true);
  await p.keyboard.insertText(" " + M);
  await until(async () => (await descText(p)).includes(M), 2000);
  await c.setOffline(false);
  await p.evaluate(() => window.dispatchEvent(new Event("online")));
  await until(async () => (await count(pagePath, M)) > 0, 30000);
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
  await waitUnsaved(p);
  const unsavedShown = await bodyHas(p, "Unsaved");
  await c.setOffline(false);
  await p.evaluate(() => window.dispatchEvent(new Event("online")));
  // HERC-COMPAT-010: the editor asks who is signed in (1 s bound) before sending again; when the copy's single API
  // worker gives no answer in time (restarting or busy), the text goes out with the 30 s retry instead.
  await until(async () => (await count(issuePath, M)) > 0, 40000);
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
  await waitUnsaved(p);
  const unsavedShown = await bodyHas(p, "Unsaved");
  mode.on = false;
  await background(p);
  await waitSaved(M);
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
  await until(() => bodyHas(p, COMMENT_FAILED), 10000);
  const kept = (await comment(p).innerText()).includes(M);
  await c.setOffline(false);
  await until(() => p.evaluate(() => navigator.onLine), 5000);
  if (kept) {
    await clickComment(p);
    await until(async () => (await comments(M)) > 0 && !(await comment(p).innerText()).includes(M), 10000);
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
  await until(async () => (await comments(M)) > 0 && (await bodyHas(p, COMMENT_FAILED)), 10000);
  const kept = (await comment(p).innerText()).includes(M);
  const first = await comments(M);
  const retried = p
    .waitForResponse((r) => r.url().endsWith("/comments/") && r.request().method() === "POST", { timeout: 10000 })
    .catch(() => {});
  if (kept) await clickComment(p);
  await retried;
  R.dup = {
    retainedAfterLostAnswer: kept,
    onServerAfterFirst: first,
    onServerAfterRetry: await comments(M),
  };
  await c.close();
}

const attachmentFile = (name) => ({
  name: `${name}-${stamp}.txt`,
  mimeType: "text/plain",
  buffer: Buffer.from("synthetic attachment " + stamp),
});
const overlaps = (a, b) => a.x < b.x + b.w && b.x < a.x + a.width && a.y < b.y + b.h && b.y < a.y + a.height;
// A new deploy removed a chunk this tab needs.
const preload = (p) =>
  p.evaluate(() => {
    sessionStorage.removeItem("__plane_chunk_reload");
    window.dispatchEvent(new Event("vite:preloadError", { cancelable: true }));
  });
const failedRow = (p, text = "Upload failed") => p.getByRole("status").filter({ hasText: text });
const focusOnControl = (p) =>
  p.evaluate(() => {
    const active = document.activeElement;
    return !!active && active !== document.body && active.matches("button, a[href]");
  });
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
  const action = p
    .getByRole("status")
    .filter({ hasText: "Upload failed" })
    .getByRole("button", { name: remove ? "Remove" : "Retry", exact: true });
  await until(() => action.isVisible(), 15000);
  const shown = await action.isVisible().catch(() => false);
  const since = new Date().toISOString();
  if (shown && remove) {
    // Keyboard: Remove keeps focus on a control in the list (ruling 198 adversarial (3)).
    await action.focus();
    await p.keyboard.press("Enter");
  } else if (shown) await action.click();
  else await p.locator('input[type="file"]').first().setInputFiles(file);
  await until(
    async () =>
      remove
        ? (await p.getByText(file.name).count()) === 0 && (await attachmentRows()) === rowsBefore
        : (await attachmentsVisible()) > visibleBefore && (await attachmentRows()) > rowsBefore,
    15000
  );
  R[name] = {
    [remove ? "removeShown" : "retryShown"]: shown,
    visibleAdded: (await attachmentsVisible()) - visibleBefore,
    recordsAdded: (await attachmentRows()) - rowsBefore,
  };
  if (remove) {
    R[name].focusKept = await focusOnControl(p);
    // Ruling 197 (4): an upload that never finished leaves no deletion activity.
    R[name].deletionActivities = +sql(
      `select count(*) from issue_activities where issue_id='${ISSUE}' and field='attachment' and verb='deleted' and created_at >= '${since}'`
    );
  }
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
  await waitUnsaved(p);
  await p.evaluate(() => sessionStorage.removeItem("__plane_chunk_reload"));
  await p.evaluate(() => window.dispatchEvent(new Event("vite:preloadError", { cancelable: true })));
  await until(() => statusHas(p, "An update will load once your changes are saved."), 3000);
  const reloadedWhileUnsaved = loads > 0;
  mode.on = false;
  await background(p);
  await until(async () => (await count(issuePath, M)) > 0 && loads > 0, 15000);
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
  await waitUnsaved(p);
  await background(p);
  await p.evaluate(() => window.dispatchEvent(new Event("online")));
  await sleep(4000); // kept: window: the revalidation must not replace the text, and one that changes nothing has no end event
  const kept = (await descText(p)).includes(M);
  mode.on = false;
  await background(p);
  await waitSaved(M);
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
  await sleep(3000); // kept: window: the offline revalidation fails without an event
  await c.setOffline(false);
  await p.evaluate(() => window.dispatchEvent(new Event("online")));
  await background(p);
  await sleep(4000); // kept: window: the draft must survive the reconnect revalidation, which has no end event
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

// Q3 row 6: session expires while typing a description; same account signs in again.
if (cases.includes("expiry")) {
  const M = "DESCEXPIRED" + stamp,
    c = await ctx(OWNER),
    p = await openIssue(c);
  const originalURL = p.url();
  await c.clearCookies({ name: "session-id" });
  const refused = expiredSave(p);
  await typeDesc(p, M);
  await refused;
  await p
    .getByRole("dialog")
    .waitFor({ timeout: 10000 })
    .catch(() => {});
  const dialog = p.getByRole("dialog");
  R.expiry = {
    urlStayed: p.url() === originalURL,
    dialogShown: await dialog.isVisible().catch(() => false),
    textKept: (await descText(p)).includes(M),
  };
  if (R.expiry.dialogShown) {
    const submit = dialog.getByRole("button", { name: "Sign in", exact: true });
    await dialog.locator("#session-password").fill("incorrect synthetic password");
    await submitSessionSignIn(p, submit);
    await dialog.getByRole("alert").waitFor();
    R.expiry.invalidShown = await dialog.getByText("That email and password don't match.").isVisible();
    await dialog.locator("#session-password").fill(password);
    await submitSessionSignIn(p, submit);
    await dialog.waitFor({ state: "hidden", timeout: 15000 }).catch(() => {});
    await until(() => p.evaluate(() => !!document.activeElement?.closest(".ProseMirror")), 5000);
    await waitSaved(M);
    R.expiry.dialogClosed = !(await dialog.isVisible().catch(() => false));
    R.expiry.urlStayed &&= p.url() === originalURL;
    R.expiry.focusInEditor = await p.evaluate(() => !!document.activeElement?.closest(".ProseMirror"));
  }
  R.expiry.saved = (await count(issuePath, M)) > 0;
  await c.close();
}
// Session expires; a different account signs in from the dialog: the text is discarded, never saved as them.
if (cases.includes("expiryother")) {
  const M = "DESCOTHER" + stamp,
    c = await ctx(OWNER),
    p = await openIssue(c);
  await c.clearCookies({ name: "session-id" });
  const refused = expiredSave(p);
  await typeDesc(p, M);
  await refused;
  await p
    .getByRole("dialog")
    .waitFor({ timeout: 10000 })
    .catch(() => {});
  const dialog = p.getByRole("dialog");
  R.expiryother = { dialogShown: await dialog.isVisible().catch(() => false) };
  if (R.expiryother.dialogShown) {
    await dialog.locator("#session-email").fill(MEMBER);
    await dialog.locator("#session-password").fill(password);
    await dialog.getByRole("button", { name: "Sign in" }).click();
    await until(
      () => p.getByText("You signed in as a different account. Unsaved text was discarded.").isVisible(),
      15000
    );
    const activeUser = await c.request.get(base + "/api/users/me/", { maxRedirects: 0 });
    R.expiryother.signedInAsMember = activeUser.ok() && (await activeUser.json()).email === MEMBER;
    R.expiryother.editorShowsText = (await descText(p)).includes(M);
    R.expiryother.notice = await p
      .getByText("You signed in as a different account. Unsaved text was discarded.")
      .isVisible()
      .catch(() => false);
  }
  R.expiryother.savedOnServer = (await count(issuePath, M)) > 0;
  await c.close();
}
// Exercise the dialog's capability switches without editing the fixture's instance settings.
async function sessionMethod(method) {
  const c = await ctx(OWNER);
  const p = await c.newPage();
  const oauthOnly = method === "expiryoauth";
  await p.route(base + "/api/instances/", async (route) => {
    const response = await route.fetch();
    const payload = await response.json();
    payload.config = {
      ...payload.config,
      is_email_password_enabled: false,
      is_magic_login_enabled: !oauthOnly,
      is_smtp_configured: !oauthOnly,
      is_google_enabled: oauthOnly,
    };
    await route.fulfill({ response, json: payload });
  });
  let requested = false;
  let codeSubmitted = false;
  await p.route(base + "/auth/magic-generate/", async (route) => {
    requested = route.request().postDataJSON().email === OWNER;
    await route.fulfill({ status: 200, json: { key: "synthetic" } });
  });
  await p.route(base + "/auth/magic-sign-in/", async (route) => {
    const body = new URLSearchParams(route.request().postData());
    codeSubmitted = body.get("code") === "12345678" && body.get("email") === OWNER && !!body.get("csrfmiddlewaretoken");
    if (!codeSubmitted) return route.fulfill({ status: 400 });
    // The fixture has password login only. Use the normal endpoint for the synthetic account's session cookie.
    body.delete("code");
    body.set("password", password);
    await route.continue({ url: base + "/auth/sign-in/", postData: body.toString() });
  });
  await p.goto(`${base}/${WS}/projects/${P}/issues/${ISSUE}/`, { waitUntil: "networkidle" });
  await desc(p).waitFor();
  // Expire on the first save: a background read must not open the dialog before the editor receives the text.
  const expireOnSave = async (route) => {
    const request = route.request();
    if (request.method() !== "PATCH") return route.continue();
    await p.unroute(base + issuePath, expireOnSave);
    await c.clearCookies({ name: "session-id" });
    const { status, body } = await send(c, base, "PATCH", issuePath, request.postDataJSON());
    assert.equal(status, 401);
    await route.fulfill({ status, body, contentType: "application/json" });
  };
  await p.route(base + issuePath, expireOnSave);
  const marker = method.toUpperCase() + stamp;
  await typeDesc(p, marker);
  const dialog = p.getByRole("dialog");
  await dialog.waitFor({ timeout: 10000 });
  const noPassword = (await dialog.locator("#session-password").count()) === 0;
  if (oauthOnly) {
    const leave = dialog.getByRole("button", { name: "Go to the sign-in page" });
    const warning = await dialog.getByText("Text that isn't saved will be lost.", { exact: false }).isVisible();
    const noForm = (await dialog.getByRole("button", { name: "Sign in", exact: true }).count()) === 0;
    const noDescription = !(await dialog.getByText("Your session ended.", { exact: false }).isVisible());
    await leave.click();
    await p.waitForURL((url) => url.pathname === "/" && url.searchParams.has("next_path"));
    R[method] = { noPassword, warning, noForm, noDescription, unsaved: (await count(issuePath, marker)) === 0 };
  } else {
    await dialog.getByRole("button", { name: "Email me a code" }).click();
    await dialog.locator("#session-code").fill("12345678");
    await dialog.getByRole("button", { name: "Sign in", exact: true }).click();
    await dialog.waitFor({ state: "hidden", timeout: 10000 });
    await p.getByText("Saved", { exact: true }).waitFor();
    R[method] = { noPassword, requested, codeSubmitted, saved: (await count(issuePath, marker)) > 0 };
  }
  await p.unrouteAll({ behavior: "wait" });
  await c.close();
}
if (cases.includes("expirycode")) await sessionMethod("expirycode");
if (cases.includes("expiryoauth")) await sessionMethod("expiryoauth");
// Ruling 178/181: sign-out in one tab; the other tab of the origin closes its live socket and leaves.
// unsaved: tab B holds an unsent comment, which sign-out cannot store.
async function otherTab(name, unsaved) {
  const c = await ctx(OWNER, { width: 1440, height: 900 });
  const b = await c.newPage();
  let replaced = false;
  b.on("framenavigated", (f) => {
    if (f === b.mainFrame() && new URL(f.url()).pathname === "/") replaced = true;
  });
  if (unsaved) {
    await b.goto(`${base}/${WS}/projects/${P}/issues/${ISSUE}/`, { waitUntil: "networkidle" });
    await editorReady(b);
    await typeComment(b, "OTHERTAB" + stamp);
  } else {
    await b.goto(`${base}/${WS}/projects/${P}/pages/${PAGE}/`, { waitUntil: "networkidle" });
    await pageReady(b);
  }
  const a = await c.newPage();
  await a.goto(`${base}/${WS}/projects/${P}/issues/`, { waitUntil: "networkidle" });
  await a.getByRole("button", { name: "Open user menu" }).waitFor({ timeout: 15000 });
  await a.getByRole("button", { name: "Open user menu" }).click();
  await a.getByText("Sign out", { exact: true }).click();
  const t0 = Date.now();
  await b.waitForURL((u) => u.pathname === "/", { timeout: 15000 }).catch(() => {});
  const left = (Date.now() - t0) / 1000;
  const banner = await until(
    async () => (await b.locator("[role=status]").allInnerTexts()).find((t) => t.startsWith("You signed out")),
    15000
  );
  R[name] = {
    tabBUrl: b.url().replace(base, ""),
    leftInTime: left <= 3,
    documentReplaced: replaced,
    banner,
  };
  await c.close();
}
if (cases.includes("othertab")) await otherTab("othertab", false);
if (cases.includes("othertabunsaved")) await otherTab("othertabunsaved", true);
// Ruling 179 (2): page title and body the live server received but has not stored when the user signs out in another tab.
if (cases.includes("livestore")) {
  const M = "LIVEBODY" + stamp,
    T = "LIVETITLE" + stamp,
    c = await ctx(OWNER, { width: 1440, height: 900 });
  const a = await c.newPage();
  await a.goto(`${base}/${WS}/projects/${P}/issues/`, { waitUntil: "networkidle" });
  await a.getByRole("button", { name: "Open user menu" }).waitFor({ timeout: 15000 });
  await a.getByRole("button", { name: "Open user menu" }).click();
  const b = await c.newPage();
  await b.goto(`${base}/${WS}/projects/${P}/pages/${PAGE}/`, { waitUntil: "networkidle" });
  await pageReady(b);
  await until(async () => (await b.locator(".ProseMirror").count()) >= 2, 5000);
  const editors = b.locator(".ProseMirror");
  R.livestore = { editors: await editors.count() };
  await editors.nth(0).click();
  await b.keyboard.press("End");
  await b.keyboard.insertText(" " + T);
  await editors.nth(1).click();
  await b.keyboard.press("Control+End");
  await b.keyboard.insertText(" " + M);
  await sleep(500); // kept: no marker: the live server must receive both edits before sign-out; the client marks no receipt
  const page = async () => JSON.parse((await send(observer, base, "GET", pagePath)).body);
  const before = await page();
  R.livestore.beforeSignOut = {
    title: (before.name || "").includes(T),
    body: (before.description_html || "").includes(M),
  };
  await a.bringToFront();
  await a.getByText("Sign out", { exact: true }).click();
  await until(async () => {
    const stored = await page();
    return (stored.name || "").includes(T) && (stored.description_html || "").includes(M);
  }, 30000);
  const after = await page();
  R.livestore.after16s = { title: (after.name || "").includes(T), body: (after.description_html || "").includes(M) };
  await c.close();
}
// W6.3 fix-verify (rulings 195 to 199).
// Ruling 195 (2): storage refuses the cached signature (expired); Retry signs the same record again.
if (cases.includes("uploadexpired")) {
  const c = await ctx(OWNER, { width: 1440, height: 900 }),
    p = await openIssue(c);
  const rowsBefore = await attachmentRows(),
    visibleBefore = await attachmentsVisible();
  let expired;
  let resigned = 0;
  await p.route(/\/attachments\/$/, (r) => {
    if (r.request().method() === "POST" && r.request().postDataJSON()?.asset_id) resigned++;
    return r.continue();
  });
  await p.route(/\/uploads\/?/, (r) => {
    if (r.request().method() !== "POST") return r.continue();
    const form = r.request().postDataBuffer()?.toString("latin1") ?? "";
    const policy = /name="policy"\r\n\r\n([^\r]+)/i.exec(form)?.[1];
    expired ??= policy;
    if (policy !== expired) return r.continue();
    return r.fulfill({
      status: 403,
      contentType: "application/xml",
      body: "<Error><Code>AccessDenied</Code><Message>Invalid according to Policy: Policy expired.</Message></Error>",
    });
  });
  await p.locator('input[type="file"]').first().setInputFiles(attachmentFile("uploadexpired"));
  const retry = failedRow(p).getByRole("button", { name: "Retry", exact: true });
  await until(() => retry.isVisible(), 15000);
  const retryShown = await retry.isVisible().catch(() => false);
  if (retryShown) await retry.click({ timeout: 5000 }).catch(() => {});
  await until(async () => (await attachmentsVisible()) > visibleBefore && (await attachmentRows()) > rowsBefore, 15000);
  R.uploadexpired = {
    retryShown,
    resigned,
    visibleAdded: (await attachmentsVisible()) - visibleBefore,
    recordsAdded: (await attachmentRows()) - rowsBefore,
  };
  await c.close();
}
// Ruling 195 (2): removing the failed upload is refused (403) or finds nothing (404); Dismiss clears the row.
async function removeRefused(name, status) {
  const c = await ctx(OWNER, { width: 1440, height: 900 }),
    p = await openIssue(c);
  let failUpload = true;
  await p.route(/\/uploads\/?/, (r) => {
    if (r.request().method() !== "POST" || !failUpload) return r.continue();
    failUpload = false;
    return r.abort("connectionreset");
  });
  await p.route(/\/attachments\/[0-9a-f-]+\/$/, (r) =>
    r.request().method() === "DELETE"
      ? r.fulfill({ status, contentType: "application/json", body: '{"error":"synthetic"}' })
      : r.continue()
  );
  // The record stays pending on the copy: its name never reads as a not-found page.
  const file = attachmentFile(status === 404 ? "remove-missing" : "remove-refused");
  await p.locator('input[type="file"]').first().setInputFiles(file);
  await until(() => failedRow(p).getByRole("button", { name: "Remove", exact: true }).isVisible(), 15000);
  await failedRow(p)
    .getByRole("button", { name: "Remove", exact: true })
    .click()
    .catch(() => {});
  await until(() => failedRow(p, "Couldn't remove").isVisible(), 10000);
  const refused = failedRow(p, "Couldn't remove");
  const dismiss = refused.getByRole("button", { name: "Dismiss", exact: true });
  R[name] = {
    removeFailedShown: await refused.isVisible().catch(() => false),
    dismissShown: await dismiss.isVisible().catch(() => false),
  };
  if (R[name].dismissShown) {
    await dismiss.focus();
    await p.keyboard.press("Enter");
    await until(async () => (await p.getByText(file.name).count()) === 0 && (await focusOnControl(p)), 5000);
  }
  R[name].rowGone = (await p.getByText(file.name).count()) === 0;
  R[name].focusKept = await focusOnControl(p);
  await c.close();
}
if (cases.includes("remove403")) await removeRefused("remove403", 403);
if (cases.includes("remove404")) await removeRefused("remove404", 404);
// Ruling 197 (1): the confirmation is lost, a refresh lists the record, then Remove: row and count both go.
if (cases.includes("uploadlostremove")) {
  const c = await ctx(OWNER, { width: 1440, height: 900 }),
    p = await openIssue(c);
  const rowsBefore = await attachmentRows();
  let lose = true;
  await p.route(/\/attachments\/[0-9a-f-]+\/$/, async (r) => {
    if (r.request().method() !== "PATCH" || !lose) return r.continue();
    lose = false;
    await r.fetch();
    await r.abort("connectionreset");
  });
  const file = attachmentFile("uploadlostremove");
  const header = async () =>
    +(await p
      .locator("button[aria-expanded]")
      .filter({ hasText: "Attachments" })
      .locator("span.text-tertiary")
      .first()
      .innerText()
      .catch(() => "0"));
  // The header counts records the server holds (pending ones too, ruling 193 (4)); Remove takes it back to the start.
  await until(async () => (await header()) > 0, 10000);
  const countBefore = await header();
  await p.locator('input[type="file"]').first().setInputFiles(file);
  await until(() => failedRow(p).isVisible(), 15000);
  // The list revalidates on focus at most every few seconds, so the tab returns until the refresh lists the record.
  await until(async () => {
    await background(p);
    return (await p.getByText(file.name).count()) >= 2;
  }, 12000);
  const listedAfterRefresh = (await p.getByText(file.name).count()) >= 2;
  await failedRow(p)
    .getByRole("button", { name: "Remove", exact: true })
    .click()
    .catch(() => {});
  await until(
    async () =>
      (await p.getByText(file.name).count()) === 0 &&
      (await header()) === countBefore &&
      (await attachmentRows()) === rowsBefore,
    10000
  );
  R.uploadlostremove = {
    listedAfterRefresh,
    rowsShownAfterRemove: await p.getByText(file.name).count(),
    countBackToStart: (await header()) === countBefore,
    recordsAdded: (await attachmentRows()) - rowsBefore,
  };
  await c.close();
}
// Ruling 195 (3): a failed comment on one item never shows under another item in the peek.
if (cases.includes("composerswitch")) {
  const M = "COMPOSERSWITCH" + stamp,
    c = await ctx(OWNER, { width: 1440, height: 900 }),
    p = await c.newPage();
  let prompts = 0;
  p.on("dialog", (d) => {
    prompts++;
    return d.accept();
  });
  await p.goto(`${base}/${WS}/projects/${P}/issues/`, { waitUntil: "networkidle" });
  await p
    .getByText("Atlas item 02", { exact: true })
    .first()
    .waitFor({ timeout: 15000 })
    .catch(() => {});
  const peek = async (name) => {
    await p
      .getByText(name, { exact: true })
      .first()
      .click({ timeout: 10000 })
      .catch(() => {});
    await sleep(2500); // kept: no marker: nothing shows that the peek finished switching to the named item
  };
  await peek("Atlas item 02");
  await peek("Atlas item 03");
  await peek("Atlas item 02");
  await p.route(/\/comments\/$/, (r) => (r.request().method() === "POST" ? r.abort("connectionreset") : r.continue()));
  const box = p.locator("[id^=add_comment_] .ProseMirror");
  await box.click({ timeout: 10000 }).catch(() => {});
  await p.keyboard.insertText(M);
  await clickComment(p);
  await until(() => bodyHas(p, COMMENT_FAILED), 10000);
  const boxText = () => box.innerText({ timeout: 5000 }).catch(() => "");
  const keptOnFirst = (await boxText()).includes(M);
  await peek("Atlas item 03");
  const button = p.getByRole("button", { name: "Comment", exact: true });
  R.composerswitch = {
    keptOnFirst,
    prompted: prompts > 0,
    otherItemEmpty: !(await boxText()).includes(M),
    otherItemCommentDisabled: await button.isDisabled().catch(() => false),
  };
  // Switching the peek asks (accepted here); the first item's composer starts empty again.
  await peek("Atlas item 02");
  R.composerswitch.firstItemEmptyOnReturn = !(await boxText()).includes(M);
  await c.close();
}
// Ruling 196 (1): the owner's save failed; the owner's session ends and a member signs in in another tab.
if (cases.includes("crossaccount")) {
  const M = "CROSSACCOUNT" + stamp,
    c = await ctx(OWNER),
    p = await openIssue(c),
    mode = { on: true };
  await failPatch(p, mode);
  await typeDesc(p, M);
  await waitUnsaved(p);
  const unsavedShown = await bodyHas(p, "Unsaved");
  await signIn(c, base, MEMBER);
  mode.on = false;
  await background(p);
  await until(
    () => p.getByText("You signed in as a different account. Unsaved text was discarded.").isVisible(),
    15000
  );
  R.crossaccount = {
    unsavedShown,
    savedOnServer: (await count(issuePath, M)) > 0,
    savedAsMember:
      sql(
        `select count(*) from issues i join users u on u.id = i.updated_by_id where i.id = '${ISSUE}' and u.email = '${MEMBER}' and i.description_html like '%${M}%'`
      ) !== "0",
    notice: await p
      .getByText("You signed in as a different account. Unsaved text was discarded.")
      .isVisible()
      .catch(() => false),
  };
  await c.close();
}
// Ruling 203 M10: a comment that failed to post is never sent again once another account has signed in.
if (cases.includes("crossaccountcomment")) {
  const M = "CROSSCOMMENT" + stamp,
    c = await ctx(OWNER, { width: 1440, height: 900 }),
    p = await openIssue(c);
  let fail = true;
  await p.route(/\/comments\/$/, (r) =>
    r.request().method() === "POST" && fail ? r.abort("connectionreset") : r.continue()
  );
  await typeComment(p, M);
  await clickComment(p);
  await until(() => bodyHas(p, COMMENT_FAILED), 10000);
  const keptAfterFailure = (
    await comment(p)
      .innerText()
      .catch(() => "")
  ).includes(M);
  await signIn(c, base, MEMBER);
  fail = false;
  await clickComment(p).catch(() => {});
  await until(
    () => p.getByText("You signed in as a different account. Unsaved text was discarded.").isVisible(),
    15000
  );
  R.crossaccountcomment = {
    keptAfterFailure,
    posted: await comments(M),
    notice: await p
      .getByText("You signed in as a different account. Unsaved text was discarded.")
      .isVisible()
      .catch(() => false),
  };
  await c.close();
}
// Ruling 198 adversarial (1): a revalidation while the session is expired keeps the item and its text.
async function expiredRevalidation(name, open) {
  const M = name.toUpperCase() + stamp,
    c = await ctx(OWNER, { width: 1440, height: 900 }),
    p = await c.newPage();
  await open(p);
  await c.clearCookies({ name: "session-id" });
  const refused = expiredSave(p);
  await typeDesc(p, M);
  await refused;
  await p
    .getByRole("dialog")
    .waitFor({ timeout: 10000 })
    .catch(() => {});
  const dialog = p.getByRole("dialog");
  const dialogShown = await dialog.isVisible().catch(() => false);
  await background(p);
  await p.evaluate(() => window.dispatchEvent(new Event("focus")));
  await sleep(3000); // kept: window: the revalidation must not swap the editor for «does not exist»; no end event
  R[name] = {
    dialogShown,
    notFoundShown: await bodyHas(p, "does not exist"),
    textKept: (await descText(p)).includes(M),
  };
  if (dialogShown) {
    await dialog
      .locator("#session-password")
      .fill(password, { timeout: 5000 })
      .catch(() => {});
    await dialog
      .getByRole("button", { name: "Sign in", exact: true })
      .click({ timeout: 5000 })
      .catch(() => {});
    await waitSaved(M);
  }
  R[name].saved = (await count(issuePath, M)) > 0;
  await c.close();
}
if (cases.includes("expbg"))
  await expiredRevalidation("expbg", async (p) => {
    await p.goto(`${base}/${WS}/browse/ATL-1/`, { waitUntil: "networkidle" });
    await editorReady(p);
  });
if (cases.includes("expbgpeek"))
  await expiredRevalidation("expbgpeek", async (p) => {
    await p.goto(`${base}/${WS}/projects/${P}/issues/`, { waitUntil: "networkidle" });
    await p
      .getByText("Atlas item 01", { exact: true })
      .first()
      .waitFor({ timeout: 15000 })
      .catch(() => {});
    await p
      .getByText("Atlas item 01", { exact: true })
      .first()
      .click({ timeout: 10000 })
      .catch(() => {});
    await editorReady(p);
  });
// Ruling 198 design (1): phone landscape keeps Sign in reachable in the session dialog.
if (cases.includes("dialog844")) {
  const c = await ctx(OWNER, { width: 844, height: 390 }),
    p = await openIssue(c);
  await c.clearCookies({ name: "session-id" });
  await typeDesc(p, "DIALOG844" + stamp);
  const dialog = p.getByRole("dialog");
  await dialog.waitFor({ timeout: 10000 }).catch(() => {});
  const submit = dialog.getByRole("button", { name: "Sign in", exact: true });
  const box = await submit.boundingBox().catch(() => null);
  R.dialog844 = { signInInView: !!box && box.y >= 0 && box.y + box.height <= 390 };
  await dialog
    .locator("#session-password")
    .fill(password, { timeout: 5000 })
    .catch(() => {});
  await submit.click({ timeout: 5000 }).catch(() => {});
  await dialog.waitFor({ state: "hidden", timeout: 15000 }).catch(() => {});
  R.dialog844.closedAfterSignIn = !(await dialog.isVisible().catch(() => false));
  await c.close();
}
// Ruling 198 design (2), (3): at 768 the failed upload row and the Unsaved badge stay clear.
if (cases.includes("layout768")) {
  const c = await ctx(OWNER, { width: 768, height: 1024 }),
    p = await openIssue(c),
    mode = { on: true };
  await p.route(/\/uploads\/?/, (r) => (r.request().method() === "POST" ? r.abort("connectionreset") : r.continue()));
  const file = attachmentFile("layout768");
  await p.locator('input[type="file"]').first().setInputFiles(file);
  await until(() => failedRow(p).getByRole("button", { name: "Remove", exact: true }).isVisible(), 15000);
  const name = p.getByText(file.name).first();
  const remove = failedRow(p).getByRole("button", { name: "Remove", exact: true });
  const nameBox = await name.boundingBox().catch(() => null);
  const removeBox = await remove.boundingBox().catch(() => null);
  const rowBox = await failedRow(p)
    .locator("xpath=..")
    .boundingBox()
    .catch(() => null);
  await failPatch(p, mode);
  await typeDesc(p, "LAYOUT768" + stamp);
  await waitUnsaved(p);
  // The whole badge, not only its label.
  const badge = await p
    .getByRole("status")
    .filter({ hasText: "Unsaved" })
    .boundingBox()
    .catch(() => null);
  // Every crumb's visible box (clipped by overflow-hidden ancestors) next to the badge.
  const crumbs = await p.evaluate(() => {
    const status = [...document.querySelectorAll("[role=status]")].find((e) => e.textContent?.includes("Unsaved"));
    const row = status?.closest(".justify-between");
    return [...(row?.querySelectorAll("a, button, span") ?? [])]
      .filter((e) => !status.contains(e) && e.children.length === 0 && e.textContent.trim())
      .map((e) => {
        let { left, top, right, bottom } = e.getBoundingClientRect();
        for (let a = e.parentElement; a; a = a.parentElement) {
          if (getComputedStyle(a).overflowX === "visible") continue;
          const r = a.getBoundingClientRect();
          left = Math.max(left, r.left);
          right = Math.min(right, r.right);
          top = Math.max(top, r.top);
          bottom = Math.min(bottom, r.bottom);
        }
        return { x: left, y: top, w: Math.max(0, right - left), h: Math.max(0, bottom - top) };
      });
  });
  R.layout768 = {
    nameVisible: !!nameBox && nameBox.width > 40,
    removeInsideRow: !!removeBox && !!rowBox && removeBox.x + removeBox.width <= rowBox.x + rowBox.width + 0.5,
    badgeClearOfCrumbs:
      !!badge && crumbs.length > 0 && crumbs.every((crumb) => crumb.w === 0 || !overlaps(badge, crumb)),
  };
  await c.close();
}
// Ruling 198 design (4) and ruling 199 (3): the Unsaved explanation by keyboard, by tap and for screen readers.
if (cases.includes("unsavedreach")) {
  const explanation = "Your latest changes aren't saved yet. We'll keep trying while this tab is open.";
  const c = await ctx(OWNER, { width: 1440, height: 900 }),
    p = await openIssue(c),
    mode = { on: true };
  await failPatch(p, mode);
  await typeDesc(p, "UNSAVEDREACH" + stamp);
  await waitUnsaved(p);
  let reached = false;
  await p.locator("body").click({ position: { x: 5, y: 5 } });
  for (let i = 0; i < 60 && !reached; i++) {
    // oxlint-disable-next-line no-await-in-loop -- one key at a time, checking focus after each
    await p.keyboard.press("Tab");
    // oxlint-disable-next-line no-await-in-loop -- one key at a time, checking focus after each
    reached = await p.evaluate(
      () => !!document.activeElement?.closest("[role=status]")?.textContent?.includes("Unsaved")
    );
  }
  await until(() => p.getByRole("tooltip").filter({ hasText: explanation }).isVisible(), 5000);
  const tooltipOnFocus = await p
    .getByRole("tooltip")
    .filter({ hasText: explanation })
    .isVisible()
    .catch(() => false);
  await p.keyboard.press("Escape");
  await p.locator("body").click({ position: { x: 5, y: 5 } });
  const touch = await ctx(OWNER),
    t = await openIssue(touch),
    touchMode = { on: true };
  await failPatch(t, touchMode);
  await typeDesc(t, "UNSAVEDTAP" + stamp);
  await waitUnsaved(t);
  await t
    .getByText("Unsaved", { exact: true })
    .tap()
    .catch(() => {});
  await until(() => t.getByRole("tooltip").filter({ hasText: explanation }).isVisible(), 5000);
  R.unsavedreach = {
    reachedByTab: reached,
    tooltipOnFocus,
    tooltipOnTap: await t
      .getByRole("tooltip")
      .filter({ hasText: explanation })
      .isVisible()
      .catch(() => false),
    statusText: (
      await p
        .getByRole("status")
        .filter({ hasText: "Unsaved" })
        .innerText({ timeout: 5000 })
        .catch(() => "")
    ).includes(explanation),
  };
  await touch.close();
  await c.close();
}
// Ruling 198 design (6), ruling 199: a waiting update says so, with Unsaved text and with only an unsent comment.
if (cases.includes("updatenotice")) {
  const sentence = "An update will load once your changes are saved.";
  const c = await ctx(OWNER),
    p = await openIssue(c),
    mode = { on: true };
  await failPatch(p, mode);
  await typeDesc(p, "UPDATENOTICE" + stamp);
  await waitUnsaved(p);
  await preload(p);
  await until(() => statusHas(p, sentence), 5000);
  const withUnsaved = (
    await p
      .getByRole("status")
      .filter({ hasText: "Unsaved" })
      .innerText()
      .catch(() => "")
  ).includes(sentence);
  await c.close();
  const d = await ctx(OWNER),
    q = await openIssue(d);
  await typeComment(q, "UPDATENOTICECOMMENT" + stamp);
  await sleep(500); // kept: no marker: the app must register the draft as unsent; nothing in the DOM shows it
  await preload(q);
  await until(() => bodyHas(q, sentence), 5000);
  R.updatenotice = { withUnsaved, commentOnlyToast: await bodyHas(q, sentence) };
  await d.close();
}
// The walks the audit did not cover: a link away with Unsaved, offline with the dialog open.
if (cases.includes("linkunsaved")) {
  const M = "LINKUNSAVED" + stamp,
    c = await ctx(OWNER, { width: 1440, height: 900 }),
    p = await c.newPage(),
    mode = { on: true };
  const prompts = [];
  p.on("dialog", (d) => {
    prompts.push(d.type());
    return prompts.length === 1 ? d.dismiss() : d.accept();
  });
  await p.goto(`${base}/${WS}/browse/ATL-2/`, { waitUntil: "networkidle" });
  await editorReady(p);
  await p.route(
    (u) => u.pathname === `/api/workspaces/${WS}/projects/${P}/issues/f0a78a1f-9e40-4016-ad05-68c12017722f/`,
    (r) => (r.request().method() === "PATCH" && mode.on ? r.fulfill({ status: 503, body: "{}" }) : r.continue())
  );
  await typeDesc(p, M);
  await waitUnsaved(p);
  // An in-app link to another work item.
  await p.evaluate(() => {
    const a = document.createElement("a");
    a.href = "/w2-north/browse/ATL-1/";
    a.textContent = "synthetic link";
    a.id = "synthetic-link";
    document.body.append(a);
  });
  await p
    .locator("#synthetic-link")
    .click({ timeout: 5000 })
    .catch(() => {});
  await until(() => prompts.length > 0, 5000);
  const stayed = p.url().endsWith("/browse/ATL-2/") && (await descText(p)).includes(M);
  mode.on = false;
  await background(p);
  await until(() => bodyHas(p, "Saved"), 15000);
  R.linkunsaved = { prompted: prompts.length > 0, stayedWithText: stayed, savedAfterStay: await bodyHas(p, "Saved") };
  await c.close();
}
if (cases.includes("offlinedialog")) {
  const M = "OFFLINEDIALOG" + stamp,
    c = await ctx(OWNER),
    p = await openIssue(c);
  await c.clearCookies({ name: "session-id" });
  await typeDesc(p, M);
  const dialog = p.getByRole("dialog");
  const submit = dialog.getByRole("button", { name: "Sign in", exact: true });
  await dialog.waitFor({ timeout: 10000 }).catch(() => {});
  await c.setOffline(true);
  await dialog
    .locator("#session-password")
    .fill(password, { timeout: 5000 })
    .catch(() => {});
  await submit.click({ timeout: 5000 }).catch(() => {});
  // The offline attempt has finished once its error shows and Sign in accepts a click again.
  await until(
    async () =>
      (await dialog.getByText("We couldn't reach the server. Your text is still here. Try again.").isVisible()) &&
      (await submit.isEnabled()),
    10000
  );
  const offlineError = await dialog
    .getByText("We couldn't reach the server. Your text is still here. Try again.")
    .isVisible()
    .catch(() => false);
  await c.setOffline(false);
  await submitSessionSignIn(p, submit);
  await dialog.waitFor({ state: "hidden", timeout: 15000 }).catch(() => {});
  await waitSaved(M);
  R.offlinedialog = {
    offlineError,
    textKept: (await descText(p)).includes(M),
    closed: !(await dialog.isVisible().catch(() => false)),
    saved: (await count(issuePath, M)) > 0,
  };
  await c.close();
}
// Ruling 199 (3): while online, unsaved text is sent again every 30 s with no online or visibility event.
if (cases.includes("retry30")) {
  const M = "RETRY30" + stamp,
    c = await ctx(OWNER, { width: 1440, height: 900 }),
    p = await openIssue(c),
    mode = { on: true };
  await failPatch(p, mode);
  await typeDesc(p, M);
  await waitUnsaved(p);
  const unsavedShown = await bodyHas(p, "Unsaved");
  mode.on = false;
  await sleep(20000); // kept: window: the 30 s retry must not send early
  const notSavedBefore = (await count(issuePath, M)) === 0;
  await until(async () => (await count(issuePath, M)) > 0 && !(await bodyHas(p, "Unsaved")), 20000);
  R.retry30 = {
    unsavedShown,
    notSavedBefore,
    savedAfter30s: (await count(issuePath, M)) > 0,
    badgeCleared: !(await bodyHas(p, "Unsaved")),
  };
  await c.close();
}
// Ruling 202 (1): the screen goes away by anything but a link while the description is Unsaved: it asks, Cancel keeps
// the screen and the text, and after leaving the text keeps trying until it is stored.
async function leaveUnsaved(name, open, leave, left) {
  const M = name.toUpperCase() + stamp,
    c = await ctx(OWNER, { width: 1440, height: 900 }),
    p = await c.newPage(),
    mode = { on: true };
  const prompts = [];
  p.on("dialog", (d) => {
    prompts.push(d.type());
    return prompts.length === 1 ? d.dismiss() : d.accept();
  });
  await open(p);
  await failPatch(p, mode);
  await typeDesc(p, M);
  await waitUnsaved(p);
  const unsavedShown = await bodyHas(p, "Unsaved");
  await leave(p);
  await until(() => prompts.length === 1, 5000);
  const stayedOnCancel = prompts.length === 1 && !(await left(p)) && (await descText(p)).includes(M);
  const timeOrigin = await p.evaluate(() => performance.timeOrigin);
  await leave(p);
  await sleep(2000); // kept: no marker: the retained save registers after the screen unmounts; online must follow it
  const leftOnLeave = prompts.length === 2 && (await left(p));
  const sameDocument = (await p.evaluate(() => performance.timeOrigin)) === timeOrigin;
  mode.on = false;
  await p.evaluate(() => window.dispatchEvent(new Event("online")));
  await waitSaved(M);
  R[name] = {
    unsavedShown,
    stayedOnCancel,
    leftOnLeave,
    sameDocument,
    savedAfterLeave: (await count(issuePath, M)) > 0,
  };
  await c.close();
}
const openPeek = async (p) => {
  await p.goto(`${base}/${WS}/projects/${P}/issues/`, { waitUntil: "networkidle" });
  await p
    .getByText("Atlas item 01", { exact: true })
    .first()
    .waitFor({ timeout: 15000 })
    .catch(() => {});
  await p
    .getByText("Atlas item 01", { exact: true })
    .first()
    .click({ timeout: 10000 })
    .catch(() => {});
  await editorReady(p);
};
const peekGone = async (p) => (await p.locator(".ProseMirror").count()) === 0;
for (const [name, leave] of [
  ["peekesc", (p) => p.keyboard.press("Escape")],
  [
    "peekclose",
    (p) =>
      p
        .getByRole("button", { name: "Close the peek view" })
        .click({ timeout: 5000 })
        .catch(() => {}),
  ],
]) {
  if (!cases.includes(name)) continue;
  // oxlint-disable-next-line no-await-in-loop -- one case at a time, like the rest of the walk.
  await leaveUnsaved(name, openPeek, leave, peekGone);
  R[name] = {
    unsavedShown: R[name].unsavedShown,
    stayedOnCancel: R[name].stayedOnCancel,
    closedOnLeave: R[name].leftOnLeave,
    savedAfterLeave: R[name].savedAfterLeave,
  };
}
if (cases.includes("back"))
  await leaveUnsaved(
    "back",
    async (p) => {
      await openPeek(p);
      await p
        .getByRole("link", { name: "Open work item in full screen" })
        .click({ timeout: 10000 })
        .catch(() => {});
      await p.waitForURL((u) => u.pathname.includes("/browse/"), { timeout: 10000 }).catch(() => {});
      await editorReady(p);
    },
    (p) => p.evaluate(() => history.back()),
    async (p) => !new URL(p.url()).pathname.includes("/browse/")
  );
// Ruling 202 (1): signing out in this tab with an unsent comment asks; Cancel keeps the session and the text.
if (cases.includes("signoutunsaved")) {
  const M = "SIGNOUTUNSAVED" + stamp,
    c = await ctx(OWNER, { width: 1440, height: 900 }),
    p = await openIssue(c);
  let prompted = false;
  p.on("dialog", (d) => {
    prompted = true;
    return d.dismiss();
  });
  await typeComment(p, M);
  await p.getByRole("button", { name: "Open user menu" }).click();
  await p.getByText("Sign out", { exact: true }).click();
  await until(() => prompted, 5000);
  R.signoutunsaved = {
    prompted,
    stillSignedIn: (await c.request.get(base + "/api/users/me/")).status() === 200,
    textKept: (
      await comment(p)
        .innerText()
        .catch(() => "")
    ).includes(M),
  };
  await c.close();
}
const chunks = (u) => /\/assets\/.*\.js$/.test(u.pathname);
// Ruling 202 (2): a new version removed the chunks this tab needs; opening Settings (a lazy screen) fails with a 404.
// The reload waits for the Unsaved description, which is stored once the server is back.
if (cases.includes("stalechunk")) {
  const M = "STALECHUNK" + stamp,
    c = await ctx(OWNER, { width: 1440, height: 900 }),
    p = await c.newPage(),
    mode = { on: true };
  let loads = 0;
  p.on("load", () => loads++);
  await p.goto(`${base}/${WS}/browse/ATL-1/`, { waitUntil: "networkidle" });
  await editorReady(p);
  loads = 0;
  await failPatch(p, mode);
  await typeDesc(p, M);
  await waitUnsaved(p);
  let missing = 0;
  await p.route(chunks, (r) => {
    missing++;
    return r.fulfill({ status: 404, body: "" });
  });
  await p.evaluate(() => sessionStorage.removeItem("__plane_chunk_reload"));
  await p.getByRole("button", { name: "Open user menu" }).click({ timeout: 10000 });
  await p
    .getByText("Settings", { exact: true })
    .first()
    .waitFor({ timeout: 5000 })
    .catch(() => {});
  await p
    .getByText("Settings", { exact: true })
    .first()
    .click({ timeout: 5000 })
    .catch(() => {});
  await until(
    async () => missing > 0 && (await statusHas(p, "An update will load once your changes are saved.")),
    3000
  );
  const textKept = (await descText(p)).includes(M);
  const reloadedWhileUnsaved = loads > 0;
  await p.unroute(chunks);
  mode.on = false;
  await p.evaluate(() => window.dispatchEvent(new Event("online")));
  await until(async () => (await count(issuePath, M)) > 0 && loads > 0, 15000);
  R.stalechunk = {
    missingChunks: missing > 0,
    textKept,
    reloadedWhileUnsaved,
    saved: (await count(issuePath, M)) > 0,
    reloadedAfterSave: loads > 0,
  };
  await c.close();
}
// Ruling 203 ui-states (1): Tab and Shift+Tab, pressed faster than a frame, never reach the page behind a modal dialog
// (it is inert), and focus is back inside the dialog once the presses settle. Between presses focus can sit on the
// dialog's own focus guard or on the document for one frame.
const staysInside = async (p) => {
  for (const key of ["Tab", "Shift+Tab"]) {
    for (let i = 0; i < 25; i++) {
      // oxlint-disable-next-line no-await-in-loop -- key presses in order, with no wait between them.
      await p.keyboard.press(key);
      // oxlint-disable-next-line no-await-in-loop -- read where each press left focus.
      if (await p.evaluate(() => !!document.activeElement?.closest("[data-app-shell]"))) return false;
    }
    const inDialog = () => p.evaluate(() => !!document.activeElement?.closest('[role="dialog"],[role="alertdialog"]'));
    // oxlint-disable-next-line no-await-in-loop -- focus is back in the dialog once the last press settles.
    if (!(await until(inDialog, 2000))) return false;
  }
  return true;
};
if (cases.includes("dialogtrap")) {
  const c = await ctx(OWNER, { width: 1440, height: 900 }),
    p = await c.newPage();
  await p.goto(`${base}/${WS}/`, { waitUntil: "networkidle" });
  await p
    .getByRole("button", { name: "Help" })
    .first()
    .waitFor({ timeout: 15000 })
    .catch(() => {});
  const help = p.getByRole("button", { name: "Help" }).first();
  await help.click();
  await p.getByRole("menuitem", { name: "Keyboard shortcuts" }).click();
  await p
    .getByRole("dialog")
    .waitFor({ timeout: 5000 })
    .catch(() => {});
  R.dialogtrap = { shortcuts: await staysInside(p) };
  await p.keyboard.press("Escape");
  await p
    .getByRole("dialog")
    .waitFor({ state: "hidden", timeout: 5000 })
    .catch(() => {});
  await help.click();
  await p.getByRole("menuitem", { name: "How to install" }).click();
  await p
    .getByRole("dialog")
    .waitFor({ timeout: 5000 })
    .catch(() => {});
  R.dialogtrap.install = await staysInside(p);
  await p.keyboard.press("Escape");
  await until(() => help.evaluate((el) => el === document.activeElement), 5000);
  R.dialogtrap.installFocusReturned = await help.evaluate((el) => el === document.activeElement);
  const q = await openIssue(c);
  await c.clearCookies({ name: "session-id" });
  await typeDesc(q, "DIALOGTRAP" + stamp);
  await q
    .getByRole("dialog")
    .waitFor({ timeout: 15000 })
    .catch(() => {});
  await until(() => q.evaluate(() => !!document.activeElement?.closest('[role="dialog"]')), 5000);
  R.dialogtrap.session = await staysInside(q);
  await c.close();
}
const openAtlasList = async (p) => {
  await p.goto(`${base}/${WS}/projects/${P}/issues/`, { waitUntil: "networkidle" });
  const row = p.getByText("Atlas item 01", { exact: true }).first();
  await row.waitFor({ timeout: 15000 });
  return row;
};
const editorChunk = (url) => /\/assets\/document-collaborative-events-[^/]+\.js$/.test(url.pathname);
if (cases.includes("peekoffline")) {
  const c = await ctx(OWNER, { width: 1440, height: 900 });
  const p = await c.newPage();
  const row = await openAtlasList(p);
  let navigations = 0;
  p.on("framenavigated", (frame) => {
    if (frame === p.mainFrame()) navigations++;
  });
  await c.setOffline(true);
  await row.click();
  const loading = p.getByRole("status", { name: "Loading" });
  const loadingOffline =
    (await until(async () => (await loading.count()) === 2, 10000)) && (await p.locator(".ProseMirror").count()) === 0;
  await c.setOffline(false);
  const editorsOnline = await until(async () => (await p.locator(".ProseMirror:visible").count()) === 2, 15000);
  R.peekoffline = { loadingOffline, editorsOnline, navigations };
  await c.close();
}
// Every page start asks /api/instances/ anonymously, within the walk's shared budget (30 a minute); a start refused
// with 429 waits as long as the server says and loads once more.
async function load(p, url, waitUntil = "domcontentloaded", navigate = (start) => start()) {
  const goto = () => p.goto(url, { waitUntil });
  const start = p
    .waitForResponse((r) => new URL(r.url()).pathname === "/api/instances/", { timeout: 15000 })
    .catch(() => null);
  await navigate(goto);
  const answer = await start;
  if (answer?.status() !== 429) return;
  await waitForAuthBudget(answer);
  await navigate(goto);
}
// A chunk that fails to load: its error and Retry show in its own box and the rest of the screen stays. A Retry that
// fails again with nothing unsaved reloads once; after that reload the failure stays in the box.
async function chunkFailure(p, chunk, open, kept) {
  let appReloads = 0;
  let missing = 0;
  let walkDocument = false;
  p.on("domcontentloaded", () => {
    walkDocument = false;
  });
  p.on("load", () => {
    if (!walkDocument) appReloads++;
  });
  // Tag the document at DOMContentLoaded. A throttled document can be replaced before it emits load.
  const navigate = async (start) => {
    const markWalkDocument = () => {
      walkDocument = true;
    };
    p.once("domcontentloaded", markWalkDocument);
    try {
      await start();
    } finally {
      p.off("domcontentloaded", markWalkDocument);
    }
  };
  await p.route(chunk, (route) => {
    missing++;
    return route.fulfill({ status: 404, body: "" });
  });
  await open(navigate);
  const box = p.getByRole("alert").filter({ has: p.getByRole("button", { name: "Retry", exact: true }) });
  const inBox = await until(() => box.first().isVisible(), 15000);
  const pageKept = await kept();
  const reloadsBeforeRetry = appReloads;
  const restart = p
    .waitForResponse((r) => new URL(r.url()).pathname === "/api/instances/", { timeout: 15000 })
    .catch(() => null);
  if (inBox) await box.first().getByRole("button", { name: "Retry", exact: true }).click();
  await until(() => appReloads > reloadsBeforeRetry, 10000);
  const restarted = await restart;
  // The reload's start shares the walk's anonymous budget too (see load()).
  if (restarted?.status() === 429) {
    await waitForAuthBudget(restarted);
    await navigate(() => p.reload({ waitUntil: "domcontentloaded" }));
  }
  const inBoxAfterReload =
    appReloads > reloadsBeforeRetry &&
    (await until(() => box.first().isVisible(), 15000)) &&
    !(await p.getByRole("button", { name: "Reload", exact: true }).isVisible());
  return {
    lazyRequest: missing > 0,
    inBox,
    pageKept,
    reloadsBeforeRetry,
    reloadsAfterRetry: appReloads,
    inBoxAfterReload,
  };
}
if (cases.includes("editorchunk")) {
  const c = await ctx(OWNER, { width: 1440, height: 900 });
  const p = await c.newPage();
  const failure = await chunkFailure(
    p,
    editorChunk,
    async (navigate) => {
      await load(p, `${base}/${WS}/projects/${P}/issues/${ISSUE}/`, "domcontentloaded", navigate);
      await p
        .getByText("Atlas item 01", { exact: true })
        .first()
        .waitFor({ timeout: 15000 })
        .catch(() => {});
    },
    async () =>
      (await p
        .getByRole("button", { name: /last edited by/i })
        .first()
        .isVisible()) && (await p.getByText("Atlas item 01", { exact: true }).first().isVisible())
  );
  await p.close();

  const draft = await openIssue(c);
  // Once the shared module is loaded, an editor uses it from memory. Ask for an obsolete
  // editor asset to exercise a real 404 while the current editor still holds a draft.
  const stale = base + "/assets/document-collaborative-events-obsolete.js";
  const M = "EDITORSAVE" + stamp;
  const mode = { on: true };
  await failPatch(draft, mode);
  await typeDesc(draft, M);
  await waitUnsaved(draft);
  let draftReloaded = false;
  let saved = false;
  let savedAtNavigation = false;
  draft.on("response", (response) => {
    const request = response.request();
    if (response.ok() && request.method() === "PATCH" && request.postData()?.includes(M)) saved = true;
  });
  draft.on("request", (request) => {
    if (!draftReloaded && request.isNavigationRequest() && request.frame() === draft.mainFrame()) {
      draftReloaded = true;
      savedAtNavigation = saved;
    }
  });
  const [obsolete] = await Promise.all([
    draft.waitForResponse(stale, { timeout: 10000 }),
    draft.evaluate((url) => {
      void import(url);
    }, stale),
  ]);
  const notice = await until(() => statusHas(draft, "An update will load once your changes are saved."), 10000);
  const waitedForSave = obsolete.status() === 404 && notice && !draftReloaded && (await descText(draft)).includes(M);
  mode.on = false;
  await draft.evaluate(() => window.dispatchEvent(new Event("online")));
  await until(() => draftReloaded, 15000);
  const storedBeforeReload = savedAtNavigation && (await count(issuePath, M)) > 0;
  R.editorchunk = { ...failure, waitedForSave, storedBeforeReload };
  await c.close();
}
const CYCLE = "8001d329-7b3b-4472-8397-c1ca8a972793";
const chartChunk = (url) => /\/assets\/(area-chart|generateCategoricalChart)-[^/]+\.js$/.test(url.pathname);
// Holds matching chunk requests until release(); then they load, or answer 404 when `missing` is set.
async function holdChunks(p, chunk) {
  let open;
  const opened = new Promise((resolve) => (open = resolve));
  const gate = { requests: 0, missing: false, release: () => open() };
  await p.route(chunk, async (route) => {
    gate.requests++;
    await opened;
    return gate.missing ? route.fulfill({ status: 404, body: "" }) : route.continue().catch(() => {});
  });
  return gate;
}
// The list's first row: earlier cases add work items, so a named row may be beyond the rendered part at 390.
const openList = async (p) => {
  await load(p, `${base}/${WS}/projects/${P}/issues/`, "networkidle");
  const row = p.locator('[id^="issue-"]').first();
  await row.waitFor({ timeout: 15000 });
  return row;
};
const createDialog = (p) => p.getByRole("dialog").filter({ has: p.locator("input[name=name]") });
async function openCreate(p) {
  await p.keyboard.press("n");
  await p.keyboard.press("i");
  const dialog = createDialog(p);
  await dialog.waitFor({ timeout: 10000 });
  return dialog;
}
// An editor's or chart's loading box (the app's own start screen is also a «Loading» status).
const loadingBox = (scope) =>
  scope.locator('[data-slot="skeleton"]').and(scope.getByRole("status", { name: "Loading" }));
const PROCESSING = "Editor is still processing changes";
const issuesNamed = async (name) =>
  JSON.parse(sql(`select count(*) from issues where name = '${name}' and deleted_at is null`));
if (cases.includes("chartchunk")) {
  const c = await ctx(OWNER, { width: 1440, height: 900 });
  // Ruling 229 (3): while the chart loads, its 370 px box is a named status.
  const held = await c.newPage();
  const gate = await holdChunks(held, chartChunk);
  await load(held, `${base}/${WS}/projects/${P}/cycles/${CYCLE}/`, "domcontentloaded");
  const loadingStatus = await until(
    async () =>
      (await loadingBox(held)
        .filter({ has: held.locator('[style*="370px"]') })
        .count()) > 0,
    15000
  );
  gate.release();
  await held.close();
  const p = await c.newPage();
  R.chartchunk = await chunkFailure(
    p,
    chartChunk,
    async (navigate) => {
      await load(p, `${base}/${WS}/projects/${P}/cycles/${CYCLE}/`, "domcontentloaded", navigate);
      await p
        .getByText("Sprint 1", { exact: true })
        .first()
        .waitFor({ timeout: 15000 })
        .catch(() => {});
    },
    async () =>
      (await p.getByText("Sprint 1", { exact: true }).first().isVisible()) &&
      !(await p.getByRole("button", { name: "Reload", exact: true }).isVisible())
  );
  R.chartchunk.loadingStatus = loadingStatus;
  await c.close();
}
if (cases.includes("modalpremount")) {
  // Ruling 226 (1): before the editor loads it holds nothing, so the modal discards and submits. Each step
  // starts on a fresh page, so the editor has never loaded there.
  const c = await ctx(OWNER, { width: 1440, height: 900 });
  let toast = false;
  const freshModal = async (offline) => {
    const p = await c.newPage();
    await openList(p);
    const gate = await holdChunks(p, editorChunk);
    if (offline) await c.setOffline(true);
    const dialog = await openCreate(p);
    return { p, gate, dialog };
  };
  const closeAll = async ({ p, gate }) => {
    toast ||= await p
      .getByText(PROCESSING)
      .first()
      .isVisible()
      .catch(() => false);
    gate.release();
    await c.setOffline(false);
    await p.close();
  };
  let step = await freshModal(true);
  await step.dialog.locator("input[name=name]").fill("Unsent title " + stamp);
  await step.dialog.getByRole("button", { name: "Discard", exact: true }).click();
  // The unsent title still asks whether to keep it as a draft (DraftIssueLayout).
  const discardConfirms = await until(
    () => step.p.getByRole("button", { name: "Save to Drafts", exact: true }).isVisible(),
    5000
  );
  await closeAll(step);
  step = await freshModal(false);
  const name = "Premount " + stamp;
  await step.dialog.locator("input[name=name]").fill(name);
  await step.dialog.locator("input[name=name]").press("Enter");
  const created = await until(async () => (await issuesNamed(name)) === 1, 10000);
  await closeAll(step);
  // Later cases find their rows in the first screen of the list.
  const id = sql(`select id from issues where name = '${name}' and deleted_at is null`);
  if (id) await send(observer, base, "DELETE", `${issuesPath}${id}/`);
  R.modalpremount = { discardConfirms, created, processingToast: toast };
  await c.close();
}
if (cases.includes("modaledit")) {
  // Ruling 228 (5): an edit submitted before its editor loads keeps the fetched description.
  const c = await ctx(OWNER, { width: 1440, height: 900 });
  const p = await c.newPage();
  const row = await openList(p);
  const ITEM = (await row.getAttribute("id")).replace("issue-", "");
  const itemPath = `/api/workspaces/${WS}/projects/${P}/issues/${ITEM}/`;
  const before = JSON.parse((await send(observer, base, "GET", itemPath)).body);
  const gate = await holdChunks(p, editorChunk);
  await row.hover();
  await row.getByRole("button", { name: "More actions" }).click();
  await p.getByRole("menuitem", { name: /^edit/i }).first().click();
  const dialog = createDialog(p);
  await dialog.waitFor({ timeout: 10000 });
  await until(() => loadingBox(dialog).first().isVisible(), 10000);
  const name = `${before.name} edited ${stamp}`;
  await dialog.locator("input[name=name]").fill(name);
  await dialog.locator("input[name=name]").press("Enter");
  const submitted = await until(async () => (await createDialog(p).count()) === 0, 10000);
  const after = JSON.parse((await send(observer, base, "GET", itemPath)).body);
  gate.release();
  R.modaledit = {
    submitted,
    nameSaved: after.name === name,
    descriptionKept: after.description_html === before.description_html,
  };
  await send(observer, base, "PATCH", itemPath, { name: before.name });
  await c.close();
}
if (cases.includes("chunkunsaved")) {
  // Ruling 228 (1): an editor chunk failure while a form holds input keeps the form; Retry never reloads it away.
  const c = await ctx(OWNER, { width: 1440, height: 900 });
  const p = await c.newPage();
  await openList(p);
  let reloads = 0;
  p.on("load", () => reloads++);
  const gate = await holdChunks(p, editorChunk);
  gate.missing = true;
  const dialog = await openCreate(p);
  const title = "Unsent title " + stamp;
  await dialog.locator("input[name=name]").fill(title);
  gate.release();
  const alert = dialog.getByRole("alert").filter({ has: p.getByRole("button", { name: "Retry", exact: true }) });
  const inBox = await until(() => alert.isVisible(), 10000);
  const kept = async () =>
    reloads === 0 &&
    (await dialog
      .locator("input[name=name]")
      .inputValue()
      .catch(() => "")) === title;
  const titleKept = await kept();
  if (inBox) await alert.getByRole("button", { name: "Retry", exact: true }).click();
  await until(async () => gate.requests > 1 && (await alert.isVisible()), 10000);
  // kept: window: no reload may follow the failed Retry, and a reload that does not happen has no event
  await sleep(2000);
  R.chunkunsaved = { reloads, titleKept, inBox, retryKeptTitle: await kept() };
  await c.close();
}
if (cases.includes("peekreconnect")) {
  // Ruling 228 (2): a connection lost during the first editor load waits and loads again, never the error page.
  const c = await ctx(OWNER, { width: 1440, height: 900 });
  const p = await c.newPage();
  const row = await openList(p);
  let navigations = 0;
  p.on("framenavigated", (frame) => {
    if (frame === p.mainFrame()) navigations++;
  });
  const gate = await holdChunks(p, editorChunk);
  await row.click();
  await until(() => gate.requests > 0, 10000);
  await c.setOffline(true);
  const failed = p.waitForEvent("requestfailed", { predicate: (r) => editorChunk(new URL(r.url())), timeout: 5000 });
  gate.release();
  const offlineDuringLoad = await failed.then(
    () => true,
    () => false
  );
  await c.setOffline(false);
  const editorsOnline = await until(async () => (await p.locator(".ProseMirror:visible").count()) >= 2, 15000);
  R.peekreconnect = {
    offlineDuringLoad,
    errorPage: await p.getByRole("button", { name: "Reload", exact: true }).isVisible(),
    editorsOnline,
    navigations,
  };
  await c.close();
}
if (cases.includes("historyearly")) {
  // Ruling 228 (3), (4): history Copy and Restore wait for the editor; Restore never closes without applying.
  const c = await ctx(OWNER, { width: 1440, height: 900 });
  const p = await c.newPage();
  const gate = await holdChunks(p, editorChunk);
  await load(p, `${base}/${WS}/projects/${P}/issues/${ISSUE}/`, "domcontentloaded");
  await p
    .getByRole("button", { name: /last edited by/i })
    .first()
    .click({ timeout: 15000 });
  await Promise.all([
    p.waitForResponse((r) => /description-versions\/[^/]+\/$/.test(new URL(r.url()).pathname), { timeout: 10000 }),
    p.getByRole("menuitem").filter({ visible: true }).first().click(),
  ]);
  const dialog = p.getByRole("dialog").filter({ has: p.getByRole("button", { name: /copy markdown/i }) });
  const copy = dialog.getByRole("button", { name: /copy markdown/i });
  const restore = dialog.getByRole("button", { name: "Restore", exact: true });
  await restore.waitFor({ timeout: 10000 });
  const pendingCopyDisabled = await copy.isDisabled();
  const pendingRestoreDisabled = await restore.isDisabled();
  let closedWithoutApplying = false;
  if (!pendingRestoreDisabled) {
    await restore.click();
    closedWithoutApplying = await until(async () => (await dialog.count()) === 0, 3000);
  }
  gate.release();
  let restored = false;
  if (!closedWithoutApplying) {
    await until(() => restore.isEnabled(), 15000);
    const version = await dialog.locator(".ProseMirror").first().innerText();
    await restore.click();
    restored =
      (await until(async () => (await dialog.count()) === 0, 5000)) &&
      (await until(async () => (await descText(p)) === version, 5000));
  }
  R.historyearly = { pendingCopyDisabled, pendingRestoreDisabled, closedWithoutApplying, restored };
  await c.close();
}
// Ruling 229 (1) to (3): the loading box uses the list loaders' fill, the editors take its place without moving the
// page (CLS 0 after release on the detail page, the peek and the comment box).
const clsObserver = () => {
  window.__cls = 0;
  new PerformanceObserver((list) => {
    for (const entry of list.getEntries()) if (!entry.hadRecentInput) window.__cls += entry.value;
  }).observe({ type: "layout-shift", buffered: false });
};
// One width after another, never in parallel: each opens its own pages.
const eachWidth = (widths, run) =>
  widths.reduce(async (done, width) => ({ ...(await done), [width]: await run(width) }), Promise.resolve({}));
async function clickBox(box) {
  await box.scrollIntoViewIfNeeded().catch(() => {});
  await box.click({ timeout: 5000 }).catch(() => {});
  return box
    .evaluate((node) => node.parentElement === document.activeElement || node === document.activeElement)
    .catch(() => false);
}
if (cases.includes("loadingbox")) {
  // A work item of its own whose description is one line: the box is sized to the editor's first line.
  const created = await send(observer, base, "POST", issuesPath, {
    name: "One line " + stamp,
    description_html: "<p>one line</p>",
  });
  const ONE_LINE = JSON.parse(created.body).id;
  // The first editor to open a seeded description stores it in the editor's own HTML («Saving…» moves the header),
  // so open it once first: what is measured is the box giving way to the editor.
  const warm = await ctx(OWNER, { width: 1440, height: 900 });
  const page = await warm.newPage();
  await load(page, `${base}/${WS}/projects/${P}/issues/${ONE_LINE}/`, "domcontentloaded");
  await editorReady(page);
  await until(async () => (await bodyHas(page, "Saved")) && !(await bodyHas(page, "Saving")), 15000);
  await warm.close();
  R.loadingbox = await eachWidth([1440, 768, 390], async (width) => {
    const c = await ctx(OWNER, { width, height: 900 });
    let p = await c.newPage();
    let gate = await holdChunks(p, editorChunk);
    await load(p, `${base}/${WS}/projects/${P}/issues/${ONE_LINE}/`, "domcontentloaded");
    const box = loadingBox(p).first();
    await box.waitFor({ timeout: 15000 });
    const listFill = await box.evaluate((node) => {
      const probe = document.createElement("div");
      probe.style.backgroundColor = "var(--illustration-fill-tertiary)";
      document.body.append(probe);
      const fill = getComputedStyle(probe).backgroundColor;
      probe.remove();
      const item = node.querySelector("[data-slot=skeleton-item]");
      return !!item && getComputedStyle(item).backgroundColor === fill;
    });
    // Measure the release alone: the history row and reactions settle from their own requests first.
    await p
      .getByRole("button", { name: /last edited by/i })
      .first()
      .waitFor({ timeout: 15000 });
    // kept: no marker: the reactions row takes its width from a request whose end the page does not mark
    await sleep(1500);
    await p.evaluate(clsObserver);
    gate.release();
    await until(
      async () => (await loadingBox(p).count()) === 0 && (await p.locator(".ProseMirror").count()) >= 2,
      15000
    );
    // kept: window: a layout shift is reported after the frame that moved, with no end event
    await sleep(1000);
    let cls = await p.evaluate(() => window.__cls);
    await p.close();
    // The same work item's peek over the list, on a fresh page so the editor loads again.
    p = await c.newPage();
    gate = await holdChunks(p, editorChunk);
    await load(p, `${base}/${WS}/projects/${P}/issues/?peekId=${ONE_LINE}`, "domcontentloaded");
    await until(() => loadingBox(p).first().isVisible(), 10000);
    await p.locator('[id^="issue-"]').first().waitFor({ timeout: 15000 });
    // kept: no marker: the list and the peek's properties settle from requests whose end the page does not mark
    await sleep(1500);
    await p.evaluate(clsObserver);
    gate.release();
    await until(
      async () => (await loadingBox(p).count()) === 0 && (await p.locator(".ProseMirror:visible").count()) >= 2,
      15000
    );
    // kept: window: a layout shift is reported after the frame that moved, with no end event
    await sleep(1000);
    cls += await p.evaluate(() => window.__cls);
    await c.close();
    return { listFill, cls: Math.round(cls * 10000) / 10000 };
  });
  await send(observer, base, "DELETE", `${issuesPath}${ONE_LINE}/`);
}
if (cases.includes("focusforward")) {
  // Ruling 229 (A3, A4): the loading box takes focus and hands it to the editor once it mounts; nothing typed is lost.
  R.focusforward = await eachWidth([1440, 390], async (width) => {
    const c = await ctx(OWNER, { width, height: 900 });
    let p = await c.newPage();
    let gate = await holdChunks(p, editorChunk);
    await load(p, `${base}/${WS}/projects/${P}/issues/${ISSUE}/`, "domcontentloaded");
    // The comment box is the group that holds the composer; its editor id exists only once it mounts.
    const composerBox = loadingBox(p.locator('[data-keyboard-anchor][role="group"]')).first();
    const composer = p.locator(`#add_comment_${ISSUE}`).first();
    await composerBox.waitFor({ timeout: 15000 });
    const composerBoxFocused = await clickBox(composerBox);
    gate.release();
    const composerEditorFocused = await until(
      () => p.evaluate((id) => !!document.activeElement?.closest(`#add_comment_${id} .ProseMirror`), ISSUE),
      15000
    );
    const M = "FOCUS" + stamp;
    await p.keyboard.insertText(M);
    const composerTyped = (await composer.innerText().catch(() => "")).includes(M);
    await p.close();
    p = await c.newPage();
    await openList(p);
    gate = await holdChunks(p, editorChunk);
    const dialog = await openCreate(p);
    const modalBoxFocused = await clickBox(loadingBox(dialog).first());
    gate.release();
    const modalEditorFocused = await until(
      () => p.evaluate(() => !!document.activeElement?.closest('[role="dialog"] .ProseMirror')),
      15000
    );
    await c.close();
    return { composerBoxFocused, composerEditorFocused, composerTyped, modalBoxFocused, modalEditorFocused };
  });
}
console.log(JSON.stringify(R, null, 2));
await browser.close();
assert.deepEqual(blocked, []);
for (const name of selected) assert.deepEqual(R[name], expected[name], name);
console.log(`FAULTS PASS (${selected.length} cases)`);

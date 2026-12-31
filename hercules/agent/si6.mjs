// Copyright (c) 2026 the Hercules contributors
// SPDX-License-Identifier: AGPL-3.0-only
/* oxlint-disable no-await-in-loop -- IndexedDB reads must finish before opening the next database. */

// SI-6 across two users, two origins and a persistent browser profile.
import { execFileSync } from "node:child_process";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { chromium } from "playwright-core";

const input = process.argv[2];
if (!/^http:\/\/(?:localhost|127\.0\.0\.1):[0-9]+$/.test(input ?? "") || !process.env.EXIT_PASSWORD) {
  throw new Error("Usage: EXIT_PASSWORD=… node si6.mjs http://localhost:PORT (loopback fixture copy only)");
}
const url = new URL(input);
const A = `http://localhost:${url.port}`;
const B = `http://127.0.0.1:${url.port}`;
const password = process.env.EXIT_PASSWORD;
const WS = "w2-north";
const blocked = new Set();
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
// W7.4a: wait for the event a check asserts, never a fixed delay (see faults.mjs for «// kept:» and its two reasons);
// «// poll:» marks the interval or ceiling of a bounded wait. A page that navigates during sign-out makes evaluate
// throw; until() observes again.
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
const args = [
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1",
  "--proxy-server=http://127.0.0.1:1",
  "--proxy-bypass-list=localhost;127.0.0.1",
  "--disable-background-networking",
  "--disable-component-update",
  "--disable-sync",
  "--no-first-run",
];
const stamp = Date.now(),
  PRIVATE = "SI6PRIVATE" + stamp,
  OFFLINE = "SI6OFFLINE" + stamp,
  PLANT = "SI6PLANT" + stamp;
const profile = await mkdtemp(join(tmpdir(), "si6-"));
let failures = 0;
const check = (name, ok, detail = "") => {
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${detail ? " (" + detail + ")" : ""}`);
  if (!ok) failures++;
};
const loopback = (u) => {
  const { protocol, hostname } = new URL(u);
  return !["http:", "https:", "ws:", "wss:"].includes(protocol) || ["localhost", "127.0.0.1"].includes(hostname);
};
// Chromium's offline emulation keeps an open WebSocket alive, so the live connection is routed and dropped by hand.
let offline = false;
const sockets = new Set();
async function setOffline(c, value) {
  offline = value;
  await c.setOffline(value);
  if (value) {
    await Promise.all([...sockets].map((ws) => ws.close()));
    sockets.clear();
  }
}
async function open() {
  // one persistent profile, as on a shared phone
  const c = await chromium.launchPersistentContext(profile, {
    executablePath: process.env.CHROMIUM_EXE,
    args,
    serviceWorkers: "block",
    viewport: { width: 390, height: 844 },
    isMobile: true,
    hasTouch: true,
  });
  await c.route(
    (u) => !loopback(u.href),
    (r) => {
      blocked.add(r.request().url());
      return r.abort("blockedbyclient");
    }
  );
  await c.routeWebSocket("**/*", (ws) => {
    if (!loopback(ws.url())) {
      blocked.add(ws.url());
      return ws.close();
    }
    if (!new URL(ws.url()).pathname.startsWith("/live/")) {
      ws.connectToServer();
      return;
    }
    if (offline) return ws.close();
    const server = ws.connectToServer();
    sockets.add(ws);
    ws.onClose((code, reason) => {
      sockets.delete(ws);
      void server.close({ code, reason });
    });
    server.onClose((code, reason) => {
      sockets.delete(ws);
      void ws.close({ code, reason });
    });
  });
  return c;
}
async function signIn(c, base, email) {
  if (base !== A && base !== B) throw new Error("Sign-in requires a fixture origin");
  const token = (await (await c.request.get(base + "/auth/get-csrf-token/", { maxRedirects: 0 })).json()).csrf_token;
  const r = await c.request.post(base + "/auth/sign-in/", {
    form: { email, password, csrfmiddlewaretoken: token, next_path: "" },
    headers: { Referer: base + "/", Origin: base },
    maxRedirects: 0,
  });
  if (r.status() !== 302 || (r.headers().location || "").includes("error_code"))
    throw new Error("sign-in " + email + " " + r.status());
}
function checkedURL(base, path) {
  const target = new URL(path, base);
  if (target.origin !== A && target.origin !== B) throw new Error("API request requires a fixture origin");
  return target.href;
}
async function api(c, base, method, path, data) {
  const csrf = (await c.cookies(base)).find((k) => k.name === "csrftoken")?.value || "";
  const r = await c.request.fetch(checkedURL(base, path), {
    method,
    data,
    headers: { Origin: base, Referer: base + "/", "X-CSRFToken": csrf },
    maxRedirects: 0,
  });
  return { status: r.status(), body: await r.text() };
}
// Every IndexedDB database the origin holds and whether any byte of it contains a marker.
const idb = (page, expectedMarkers) =>
  page.evaluate(async (markers) => {
    const out = { names: [], hits: [] };
    for (const { name } of await indexedDB.databases()) {
      out.names.push(name);
      const db = await new Promise((res, rej) => {
        const q = indexedDB.open(name);
        q.onsuccess = () => res(q.result);
        q.addEventListener("error", () => rej(q.error), { once: true });
      });
      for (const store of db.objectStoreNames) {
        const vals = await new Promise((res) => {
          const q = db.transaction(store).objectStore(store).getAll();
          q.onsuccess = () => res(q.result);
        });
        const text = vals
          .map((v) =>
            v instanceof Uint8Array || v instanceof ArrayBuffer ? new TextDecoder().decode(v) : JSON.stringify(v)
          )
          .join("");
        for (const m of markers) if (text.includes(m)) out.hits.push(m);
      }
      db.close();
    }
    return out;
  }, expectedMarkers);
// The app's own sign-out: AuthService.signOut posts this form (apps/web/services/auth.service.ts).
async function signOut(page) {
  const seen = page.waitForResponse((r) => r.url().endsWith("/auth/sign-out/"));
  await page.evaluate(async () => {
    const t = await (await fetch("/auth/get-csrf-token/", { credentials: "include" })).json();
    const f = document.createElement("form");
    f.method = "POST";
    f.action = "/auth/sign-out/";
    const i = document.createElement("input");
    i.type = "hidden";
    i.name = "csrfmiddlewaretoken";
    i.value = t.csrf_token;
    f.appendChild(i);
    document.body.appendChild(f);
    f.submit();
  });
  const r = await seen;
  await page.waitForLoadState("networkidle");
  // Clear-Site-Data is applied once the response commits: the origin's databases are gone.
  await until(() => page.evaluate(async () => !(await indexedDB.databases()).length), 5000);
  return (await r.allHeaders())["clear-site-data"] || "-";
}
let projectId;
const pageUrl = (base, id) => `${base}/${WS}/projects/${projectId}/pages/${id}/`;
async function typeInPage(page, text) {
  const editor = page.locator('.document-editor .ProseMirror[contenteditable="true"]').first();
  await editor.click();
  await page.keyboard.press("Control+End");
  await page.keyboard.insertText(" " + text);
  await editor.getByText(text, { exact: false }).waitFor();
}

const failSave = (route) =>
  route.request().method() === "PATCH" ? route.fulfill({ status: 503, json: {} }) : route.continue();
const visibility = (value) => {
  Object.defineProperty(document, "visibilityState", { value, configurable: true });
  document.dispatchEvent(new Event("visibilitychange"));
};

let c;
try {
  c = await open();
  // 1. A database an earlier version left behind is deleted on the next start.
  let a = c.pages()[0] || (await c.newPage());
  await a.goto(A + "/", { waitUntil: "networkidle" });
  await a.evaluate(async (plant) => {
    const q = indexedDB.open("00000000-0000-4000-8000-0000000051a6");
    await new Promise((r) => {
      q.onupgradeneeded = () => q.result.createObjectStore("updates", { autoIncrement: true });
      q.onsuccess = r;
    });
    const db = q.result;
    await new Promise((r) => {
      const t = db.transaction("updates", "readwrite");
      t.objectStore("updates").add(new TextEncoder().encode(plant));
      t.oncomplete = r;
    });
    db.close();
  }, PLANT);
  await a.reload({ waitUntil: "networkidle" });
  await until(async () => !(await idb(a, [PLANT])).hits.length, 5000);
  check("a planted leftover page database is deleted on start", !(await idb(a, [PLANT])).hits.length);

  // 2. Owner on both origins: a private page with a marker, and offline text on a shared page whose tab is closed.
  await signIn(c, A, "owner.w2@hercules.test");
  await signIn(c, B, "owner.w2@hercules.test");
  const projects = await api(c, A, "GET", `/api/workspaces/${WS}/projects/`);
  projectId = JSON.parse(projects.body).find((project) => project.identifier === "ATL")?.id;
  if (!projectId) throw new Error("Fixture project ATL was not found");
  const pages = await api(c, A, "GET", `/api/workspaces/${WS}/projects/${projectId}/pages/`);
  const sharedId = JSON.parse(pages.body).find((page) => page.name === "Handbook")?.id;
  if (!sharedId) throw new Error("Fixture Handbook was not found");
  const created = await api(c, A, "POST", `/api/workspaces/${WS}/projects/${projectId}/pages/`, {
    name: "SI-6 private synthetic " + stamp,
    access: 1,
  });
  const privateId = JSON.parse(created.body).id;
  if (created.status !== 201 || !privateId) throw new Error(`Private page creation returned ${created.status}`);
  await a.goto(pageUrl(A, privateId), { waitUntil: "networkidle" });
  await typeInPage(a, PRIVATE);
  // Live saves are debounced. Prove the first edit reached the server before opening it on the other origin.
  const privatePath = `/api/workspaces/${WS}/projects/${projectId}/pages/${privateId}/`;
  const saveDeadline = Date.now() + 30_000;
  let saved;
  do {
    saved = await api(c, A, "GET", privatePath);
    if (saved.status !== 200) throw new Error(`Owner could not read the private page on origin A: ${saved.status}`);
    if (saved.body.includes(PRIVATE)) break;
    await sleep(750); // poll: the interval of this 30 s bounded wait
  } while (Date.now() < saveDeadline);
  if (!saved.body.includes(PRIVATE)) throw new Error("Origin A did not save the private marker within 30 seconds");
  const otherOrigin = await api(c, B, "GET", privatePath);
  if (otherOrigin.status !== 200 || !otherOrigin.body.includes(PRIVATE)) {
    throw new Error(`Origin B could not read the saved private marker (HTTP ${otherOrigin.status})`);
  }
  const b = await c.newPage();
  await b.goto(pageUrl(B, privateId), { waitUntil: "networkidle" });
  await b.locator(".document-editor .ProseMirror").first().getByText(PRIVATE, { exact: false }).waitFor();
  const shared = await c.newPage();
  await shared.goto(pageUrl(A, sharedId), { waitUntil: "networkidle" });
  await until(async () => sockets.size > 0 && !(await shared.locator("body").innerText()).includes("Syncing…"), 15000);
  if (!sockets.size) throw new Error("No live socket to cut");
  await setOffline(c, true);
  await typeInPage(shared, OFFLINE);
  await sleep(2000); // kept: window: offline text must stay off the server through this window
  await shared.close();
  await setOffline(c, false);
  const whileSignedIn = { A: await idb(a, [PRIVATE, OFFLINE]), B: await idb(b, [PRIVATE]) };
  check(
    "no page content in IndexedDB while signed in, on either origin",
    !whileSignedIn.A.hits.length && !whileSignedIn.B.hits.length,
    JSON.stringify(whileSignedIn)
  );

  check(
    "the owner's offline text never reached the server",
    !(await api(c, A, "GET", `/api/workspaces/${WS}/projects/${projectId}/pages/${sharedId}/`)).body.includes(OFFLINE)
  );

  // 3. Sign-out on A clears A's storage; the start cleanup never touches localStorage, so a planted key shows the header worked.
  await a.evaluate(() => localStorage.setItem("si6-plant", "1"));
  const header = await signOut(a);
  check('sign-out answers Clear-Site-Data "storage"', header === '"storage"', header);
  const afterSignOut = await idb(a, [PRIVATE, OFFLINE]);
  check("origin A holds no database after sign-out", !afterSignOut.names.length, JSON.stringify(afterSignOut));
  check(
    "the browser applied Clear-Site-Data (planted localStorage key gone)",
    !(await a.evaluate(() => localStorage.getItem("si6-plant")))
  );

  // 4. Restart the browser with the same profile.
  await c.close();
  c = await open();
  a = c.pages()[0] || (await c.newPage());
  await a.goto(A + "/", { waitUntil: "networkidle" });
  await sleep(1000); // kept: window: nothing may be written to storage after a restart
  const bAfter = await c.newPage();
  await bAfter.goto(B + "/", { waitUntil: "networkidle" });
  await sleep(1000); // kept: window: as above, for origin B
  const afterRestart = { A: await idb(a, [PRIVATE, OFFLINE]), B: await idb(bAfter, [PRIVATE]) };
  check(
    "after a restart neither origin holds the owner's page content",
    !afterRestart.A.hits.length && !afterRestart.B.hits.length,
    JSON.stringify(afterRestart)
  );

  // 5. The next person on origin A: no private marker, and the owner's offline text is not written under their session.
  await signIn(c, A, "member.w2@hercules.test");
  await a.goto(pageUrl(A, sharedId), { waitUntil: "networkidle" });
  await sleep(8000); // kept: window: the next person's editor must not show the owner's text at any point in it
  const editorText = await a.locator(".document-editor .ProseMirror").first().innerText();
  await sleep(12000); // kept: window: nor may their session save it (live debounce 10 s)
  const serverPage = await api(c, A, "GET", `/api/workspaces/${WS}/projects/${projectId}/pages/${sharedId}/`);
  check(
    "the owner's offline text is neither shown to nor saved by the next person",
    !editorText.includes(OFFLINE) && !serverPage.body.includes(OFFLINE),
    `editor=${editorText.includes(OFFLINE)} server=${serverPage.body.includes(OFFLINE)}`
  );
  const memberRead = await api(c, A, "GET", `/api/workspaces/${WS}/projects/${projectId}/pages/${privateId}/`);
  await a.goto(pageUrl(A, privateId), { waitUntil: "networkidle" });
  await sleep(3000); // kept: window: the private marker must not render for the next person; no end event marks a refusal
  const memberSees = {
    status: memberRead.status,
    dom: (await a.locator("body").innerText()).includes(PRIVATE),
    idb: (await idb(a, [PRIVATE])).hits.length,
  };
  check(
    "the next person cannot read the private page from the server, the screen or IndexedDB",
    memberSees.status === 403 && !memberSees.dom && !memberSees.idb,
    JSON.stringify(memberSees)
  );

  // 6. Origin B: the owner signs out there too, then a guest signs in.
  // HERC-COMPAT-005: network idle may never come while the app polls; wait for the app to route away from «/»
  await bAfter.goto(B + `/${WS}/`, { waitUntil: "domcontentloaded" });
  await until(() => bAfter.evaluate(() => location.pathname !== "/"), 15000); // poll: ceiling for the app's route
  await signOut(bAfter);
  await signIn(c, B, "guest.w2@hercules.test");
  await bAfter.goto(B + "/", { waitUntil: "domcontentloaded" });
  await until(() => bAfter.evaluate(() => location.pathname !== "/"), 15000); // poll: ceiling for the guest's redirect
  await sleep(1500); // kept: window: nothing of the owner's may appear in origin B's storage
  check("origin B holds nothing of the owner's for the guest", !(await idb(bAfter, [PRIVATE])).hits.length);
  // 7. Resume a background tab with a description that still cannot be saved.
  await signIn(c, A, "owner.w2@hercules.test");
  const issueId = "25ad202a-c1cd-451d-b77e-489dd45c0f57";
  const issuePath = `/api/workspaces/${WS}/projects/${projectId}/issues/${issueId}/`;
  const resumed = `SI6RESUMED${stamp}`;
  await a.goto(`${A}/${WS}/projects/${projectId}/issues/${issueId}/`, { waitUntil: "networkidle" });
  const editor = a.locator(".ProseMirror").first();
  await a.route(A + issuePath, failSave);
  await editor.click();
  await a.keyboard.press("Control+End");
  await a.keyboard.insertText(" " + resumed);
  await a.getByText("Unsaved", { exact: true }).waitFor();
  await a.evaluate(visibility, "hidden");
  await a.evaluate(visibility, "visible");
  await a.getByText("Unsaved", { exact: true }).waitFor();
  const keptInMemory =
    (await editor.innerText()).includes(resumed) &&
    !(await api(c, A, "GET", issuePath)).body.includes(resumed) &&
    !(await idb(a, [resumed])).hits.length &&
    (await a.evaluate(async (marker) => {
      const text = JSON.stringify([Object.entries(localStorage), Object.entries(sessionStorage)]);
      const cachesEmpty = (await caches.keys()).length === 0;
      const workersEmpty = (await navigator.serviceWorker.getRegistrations()).length === 0;
      return !text.includes(marker) && cachesEmpty && workersEmpty;
    }, resumed));
  check("background resume keeps unsaved text in the editor and out of browser storage", keptInMemory);
  await a.unroute(A + issuePath, failSave);
  await a.evaluate(visibility, "visible");
  await a.getByText("Saved", { exact: true }).waitFor();
  check(
    "resumed description saves under the owner's session",
    (await api(c, A, "GET", issuePath)).body.includes(resumed)
  );

  // 8. Another same-origin tab stores its live changes and leaves when this tab signs out.
  const sibling = await c.newPage();
  let opened = false;
  let afterClick;
  let browserClosedAt;
  let socketClosed;
  const closing = new Promise((resolve) => {
    socketClosed = resolve;
  });
  sibling.on("websocket", (socket) => {
    if (!socket.url().includes("/live/")) return;
    opened = true;
    socket.on("close", () => {
      // A close before the sign-out click is an editor reconnect, not the close the check times.
      if (afterClick === undefined) return;
      browserClosedAt ??= Date.now();
      socketClosed();
    });
  });
  await sibling.goto(pageUrl(A, sharedId), { waitUntil: "networkidle" });
  await a.getByRole("button", { name: "Open user menu" }).click();
  const siblingMarker = `SI6SIBLING${stamp}`;
  await typeInPage(sibling, siblingMarker);
  await a.bringToFront();
  const documentStart = await sibling.evaluate(() => performance.timeOrigin);
  afterClick = Date.now();
  const beforeSignOut = new Date(afterClick).toISOString();
  await a.getByText("Sign out", { exact: true }).click();
  await sibling.waitForURL(A + "/?signed_out=other_tab", { timeout: 5000 });
  const elapsed = Date.now() - afterClick;
  const replaced = (await sibling.evaluate(() => performance.timeOrigin)) !== documentStart;
  // The old document's socket-close event can reach Playwright after the new document commits: wait for it within
  // what is left of the 3 seconds. poll: bounded by the 3 s the check allows.
  await Promise.race([closing, sleep(Math.max(0, 3000 - (Date.now() - afterClick)))]);
  const closedIn = browserClosedAt === undefined ? undefined : browserClosedAt - afterClick;
  // Under load Playwright can deliver the old document's close event after 3 s although the socket closed in time
  // (HERC-COMPAT-003). On the compat copy the live server's own log line, timestamped by Docker on this host, is the
  // direct record of when the socket closed; either observation within 3 s satisfies the check.
  let serverClosedIn;
  if (process.env.MCP_PROJECT) {
    const closeLine = async () => {
      const line = execFileSync(
        "docker",
        ["logs", "--timestamps", "--since", beforeSignOut, `${process.env.MCP_PROJECT}-live-1`],
        { encoding: "utf8" }
      )
        .split("\n")
        .find((text) => text.includes(sharedId) && text.includes("Connection to") && text.includes("closed."));
      return line && { ms: Date.parse(line.split(" ")[0]) - afterClick };
    };
    serverClosedIn = (await until(closeLine, 5000))?.ms;
    check("the live server logged the other tab's socket closing", serverClosedIn !== undefined);
  }
  const closedInTime = [closedIn, serverClosedIn].some((ms) => ms !== undefined && ms >= 0 && ms <= 3000);
  check(
    "another tab replaces its document and closes the live socket within 3 seconds",
    elapsed <= 3000 && opened && closedInTime && replaced,
    `${elapsed}ms, socket closed by ${closedIn ?? "-"}ms (browser) ${serverClosedIn ?? "-"}ms (live server log)`
  );
  const cleared = await sibling.evaluate(
    async (marker) =>
      !JSON.stringify([Object.entries(localStorage), Object.entries(sessionStorage)]).includes(marker) &&
      (await caches.keys()).length === 0 &&
      (await navigator.serviceWorker.getRegistrations()).length === 0,
    siblingMarker
  );
  check(
    "the other tab retains no draft in browser storage",
    cleared && !(await idb(sibling, [siblingMarker])).hits.length
  );
  await signIn(c, A, "owner.w2@hercules.test");
  const savedSibling = await api(c, A, "GET", `/api/workspaces/${WS}/projects/${projectId}/pages/${sharedId}/`);
  check("the other tab's page was saved while the owner was signed in", savedSibling.body.includes(siblingMarker));
  check("no outside request", blocked.size === 0, [...blocked].slice(0, 3).join(" "));
} finally {
  await c?.close();
  await rm(profile, { recursive: true, force: true });
}
console.log(failures ? `SI-6 FAIL: ${failures} case(s)` : "SI-6 PASS");
process.exitCode = failures ? 1 : 0;

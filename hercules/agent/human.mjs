// Copyright (c) 2026 the Hercules contributors
// SPDX-License-Identifier: AGPL-3.0-only
/* oxlint-disable no-await-in-loop -- Browser actions and their observations must stay in order. */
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
    .map((line) => line.split(" # ")[0].trim())
);
const outside = new Set();
const loopback = (url) => {
  const { protocol, hostname } = new URL(url);
  return (
    !["http:", "https:", "ws:", "wss:"].includes(protocol) || ["localhost", "127.0.0.1", "[::1]"].includes(hostname)
  );
};
const note = (url) => {
  if (!loopback(url) && !stored.has(url)) outside.add(url);
  return loopback(url);
};
const browser = await chromium.launch({ args: ["--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost"] });
let context;
async function guardedContext(options = {}) {
  const guarded = await browser.newContext({ ...options, serviceWorkers: "block" });
  guarded.setDefaultTimeout(30000);
  guarded.on("request", (request) => note(request.url()));
  guarded.on("page", (page) => page.on("websocket", (socket) => note(socket.url())));
  await guarded.route(
    (url) => !loopback(url.href),
    (route) => route.abort("blockedbyclient")
  );
  return guarded;
}

const propertiesOpen = () => {
  const overlay = document.querySelector("#work-item-properties");
  const box = overlay.getBoundingClientRect();
  return !overlay.inert && box.left >= 0 && box.right <= innerWidth + 1;
};
const sidebarCollapsed = () => {
  const sidebar = document.querySelector("#main-sidebar");
  return sidebar?.inert && sidebar.getBoundingClientRect().width <= 1;
};

async function checkBrand(page) {
  const { title, text } = await page.evaluate(() => ({
    title: document.title,
    text: document.body.innerText,
  }));
  if (!title.includes("Hercules") || /\bPlane\b/.test(text)) {
    throw new Error(`EXIT FAIL product: unexpected brand on ${page.url()} (title: ${title})`);
  }
}

// The two custom themes from rulings 148 and 151: a light brand in light mode and a blue brand in dark mode.
const CUSTOM_THEMES = {
  "custom-light": { theme: "custom", primary: "#fde047", background: "#ffffff", darkPalette: false },
  "custom-dark": { theme: "custom", primary: "#3f76ff", background: "#1a1a1a", darkPalette: true },
};

function measureContrast(theme) {
  // A custom theme is applied by the app from the profile, so its data-theme stays "custom".
  const custom = theme.startsWith("custom");
  if (!custom) document.documentElement.dataset.theme = theme;
  const canvas = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
  const sample = document.createElement("div");
  document.body.appendChild(sample);

  const rgb = (css) => {
    canvas.clearRect(0, 0, 1, 1);
    canvas.fillStyle = css;
    canvas.fillRect(0, 0, 1, 1);
    const [red, green, blue, alpha] = canvas.getImageData(0, 0, 1, 1).data;
    return [red, green, blue, alpha / 255];
  };
  // oxlint-disable-next-line unicorn/consistent-function-scoping -- Playwright serializes this function into the page.
  const linear = (channel) => {
    const value = channel / 255;
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  };
  const luminance = ([r, g, b]) => 0.2126 * linear(r) + 0.7152 * linear(g) + 0.0722 * linear(b);
  const color = (token) => {
    if (!token.startsWith("--")) {
      sample.style.color = token;
      return rgb(getComputedStyle(sample).color);
    }
    if (!getComputedStyle(sample).getPropertyValue(token).trim()) {
      throw new Error(`EXIT FAIL product: missing contrast token ${theme} ${token}`);
    }
    sample.style.color = `var(${token})`;
    return rgb(getComputedStyle(sample).color);
  };
  const on = (foreground, background) => {
    const bg = color(background);
    const fg = color(foreground);
    const composed = bg.slice(0, 3).map((channel, index) => fg[index] * fg[3] + channel * (1 - fg[3]));
    const [lighter, darker] = [luminance(composed), luminance(bg)].toSorted((a, b) => b - a);
    return (lighter + 0.05) / (darker + 0.05);
  };
  const surfaces = ["--bg-canvas", "--bg-surface-1", "--bg-surface-2", "--bg-layer-1", "--bg-layer-2"];
  const minOver = (foreground) => Math.min(...surfaces.map((background) => on(foreground, background)));
  const res = {};
  if (custom) {
    // The user picks the brand and background, so only the pairs Hercules derives from them are judged.
    res["accent text: --txt-on-color on --bg-accent-primary"] = on("--txt-on-color", "--bg-accent-primary");
    for (const token of [
      "--txt-tertiary",
      "--txt-placeholder",
      "--txt-link-primary",
      "--txt-danger-primary",
      "--txt-danger-secondary",
    ]) {
      res[token] = minOver(token);
    }
    res["inline code on --bg-layer-3"] = on("var(--txt-code-inline, var(--extended-color-orange-800))", "--bg-layer-3");
    res["avatar initials: #fff on --label-orange-bg-strong"] = on("#fff", "--label-orange-bg-strong");
    sample.remove();
    return res;
  }
  for (const token of [
    "--txt-primary",
    "--txt-secondary",
    "--txt-tertiary",
    "--txt-placeholder",
    "--txt-accent-primary",
    "--txt-link-primary",
    "--txt-danger-primary",
    "--txt-success-primary",
    "--txt-warning-primary",
  ]) {
    res[token] = minOver(token);
  }
  res["primary button: --txt-inverse on --bg-accent-primary"] = on("--txt-inverse", "--bg-accent-primary");
  res["primary hover: --txt-inverse on --bg-accent-primary-hover"] = on("--txt-inverse", "--bg-accent-primary-hover");
  res["primary active: --txt-inverse on --bg-accent-primary-active"] = on(
    "--txt-inverse",
    "--bg-accent-primary-active"
  );
  res["--txt-accent-primary on --bg-accent-subtle"] = on("--txt-accent-primary", "--bg-accent-subtle");
  res["--txt-accent-primary on --bg-accent-subtle-hover"] = on("--txt-accent-primary", "--bg-accent-subtle-hover");
  res["--txt-accent-primary on --bg-accent-subtle-active"] = on("--txt-accent-primary", "--bg-accent-subtle-active");
  res["danger hover: --txt-on-color on --bg-danger-primary-hover"] = on("--txt-on-color", "--bg-danger-primary-hover");
  res["--txt-on-color on --bg-danger-primary"] = on("--txt-on-color", "--bg-danger-primary");
  const boundaries = ["--border-subtle-1", "--border-strong", "--border-accent-strong", "--txt-icon-accent-primary"];
  if (theme.endsWith("-contrast")) boundaries.push("--border-subtle");
  for (const token of boundaries) res[token + " (non-text)"] = minOver(token);
  sample.remove();
  return res;
}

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
// The live editor debounces saves by 10 seconds: wait until the page's stored description holds the edit (bounded),
// instead of a fixed delay (W7.4a). The work-item edit saves first; its own debounce is shorter.
async function pageStored(text) {
  const url = `${base}/api/workspaces${new URL(pageURL).pathname}`;
  const end = Date.now() + 30000;
  for (;;) {
    const response = await get(url);
    if (response.status() !== 200) throw new Error(`EXIT FAIL product: page read returned HTTP ${response.status()}`);
    if (((await response.json()).description_html || "").includes(text)) return;
    if (Date.now() >= end) throw new Error(`EXIT FAIL product: the page edit "${text}" was not stored within 30 s`);
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
}
async function editEmbeds() {
  const item = await context.newPage();
  const page = await context.newPage();
  for (const [tab, url] of [
    [item, itemURL],
    [page, pageURL],
  ]) {
    await tab.goto(url, { waitUntil: "domcontentloaded" });
    const editor = tab.locator(".ProseMirror").filter({ hasText: "agent text" }).first();
    await editor.locator("a.not-prose[href*='/browse/']").first().waitFor();
    const paragraph = editor.getByText("agent text", { exact: false }).first();
    await paragraph.click();
    await tab.keyboard.press("End");
    await tab.keyboard.type(" and a human edit");
    // A copied embed card pasted back arrives as a link to the work item, never as a new embed (ruling 170).
    await tab.keyboard.press("Enter");
    await editor.evaluate((element, html) => {
      const data = new DataTransfer();
      data.setData("text/html", html);
      data.setData("text/plain", "copied");
      element.dispatchEvent(new ClipboardEvent("paste", { clipboardData: data, bubbles: true, cancelable: true }));
    }, pdfPath);
    await editor.locator("a[href*='/issues/']").first().waitFor();
    if ((await editor.locator("a.not-prose[href*='/browse/']").count()) !== 1) {
      throw new Error("EXIT FAIL product: a pasted work-item embed was inserted as an embed");
    }
  }
  await pageStored("and a human edit");
}

async function runExitWalk() {
  const item = await context.newPage();
  await item.goto(itemURL, { waitUntil: "domcontentloaded" });
  await item.getByText(pdfName).first().waitFor();
  // The person opens the attachment through the signed-in web session (asset view, then the signed link).
  const download = await get(`${base}${pdfPath}`);
  if (download.status() !== 200) throw new Error(`PDF download returned HTTP ${download.status()}`);
  const digest = createHash("sha256")
    .update(await download.body())
    .digest("hex");
  if (digest !== pdfSha256) throw new Error(`PDF download sha256 ${digest} differs from ${pdfSha256}`);
  await item.getByText("W34 agent description").first().waitFor();

  const page = await context.newPage();
  await page.goto(pageURL, { waitUntil: "domcontentloaded" });
  const body = page.locator(".ProseMirror").filter({ hasText: "W34 agent paragraph" }).first();
  const paragraph = body.locator("p").filter({ hasText: "W34 agent paragraph" }).first();
  await paragraph.waitFor();
  const image = body.locator("img").first();
  await image.waitFor({ state: "visible" });
  await page.waitForFunction(
    (element) => element.complete && element.naturalWidth === 64 && element.naturalHeight === 64,
    await image.elementHandle()
  );
  await paragraph.click();
  await page.keyboard.press("End");
  await page.keyboard.type(" and human words");
  await pageStored("and human words");
  const admin = await context.newPage();
  await admin.goto(`${base}/god-mode/`, { waitUntil: "domcontentloaded" });
  await admin.getByText("Manage your Hercules instance", { exact: true }).waitFor();
  await checkBrand(admin);

  const signedOut = await guardedContext();
  const signIn = await signedOut.newPage();
  await signIn.goto(`${base}/`, { waitUntil: "domcontentloaded" });
  await signIn.getByText("Welcome back to Hercules.", { exact: true }).waitFor();
  await checkBrand(signIn);

  for (const theme of ["light", "dark", "light-contrast", "dark-contrast"]) {
    const pairs = await item.evaluate(measureContrast, theme);
    for (const [pair, ratio] of Object.entries(pairs)) {
      if (ratio < (pair.endsWith(" (non-text)") ? 3 : 4.5)) {
        throw new Error(`EXIT FAIL product: contrast ${theme} ${pair} ${ratio.toFixed(2)}`);
      }
    }
    console.error(`CONTRAST ${theme} ${JSON.stringify(pairs)}`);
  }
  for (const [theme, colors] of Object.entries(CUSTOM_THEMES)) {
    // Serve the custom theme in the profile response instead of storing it.
    await item.route("**/api/users/me/profile/", async (route) => {
      const response = await route.fetch();
      await route.fulfill({ response, json: { ...(await response.json()), theme: colors } });
    });
    await item.reload({ waitUntil: "domcontentloaded" });
    await item.waitForFunction((dark) => {
      const root = document.documentElement;
      // measureContrast reads computed tokens; --bg-accent-primary resolves only once the brand palette is set
      const applied =
        root.dataset.theme === "custom" &&
        root.style.getPropertyValue("--txt-on-color") &&
        getComputedStyle(root).getPropertyValue("--bg-accent-primary").trim();
      return applied && (!dark || root.style.getPropertyValue("--txt-tertiary"));
    }, colors.darkPalette);
    await item.unroute("**/api/users/me/profile/");
    const pairs = await item.evaluate(measureContrast, theme);
    for (const [pair, ratio] of Object.entries(pairs)) {
      if (ratio < 4.5) throw new Error(`EXIT FAIL product: contrast ${theme} ${pair} ${ratio.toFixed(2)}`);
    }
    console.error(`CONTRAST ${theme} ${JSON.stringify(pairs)}`);
  }
  await page.getByRole("button", { name: "More actions", exact: true }).click();
  await page.getByText("Version history", { exact: true }).click();
  const opener = page.locator('a[href*="version="]').first();
  await opener.waitFor({ timeout: 15000 }).catch(() => {
    throw new Error("EXIT FAIL harness: no page version to open");
  });
  await opener.focus();
  await page.keyboard.press("Enter");
  const panel = page.getByRole("region", { name: "Version history", includeHidden: true });
  await panel.and(page.locator(":focus")).waitFor();
  await panel.getByRole("button", { name: "Restore", exact: true }).and(page.locator(":enabled")).waitFor();
  await page.keyboard.press("Tab");
  if (!(await panel.getByRole("button", { name: "Restore", exact: true }).and(page.locator(":focus")).count())) {
    throw new Error("EXIT FAIL product: Restore is not the first Tab stop in the version panel");
  }
  for (let tab = 0; tab < 6; tab += 1) {
    await page.keyboard.press("Tab");
    if (await page.locator("[inert] :focus, [inert]:focus").count()) {
      throw new Error("EXIT FAIL product: focus entered inert content");
    }
    if (await page.locator("#drag-handle:focus").count()) {
      throw new Error("EXIT FAIL product: the editor's drag handle is a Tab stop");
    }
  }
  if (!(await page.locator("[inert] .ProseMirror").count())) {
    throw new Error("EXIT FAIL product: version history leaves the editor interactive");
  }
  const current = page.getByRole("link", { name: "Current version", exact: true });
  await current.press("Enter");
  await opener.and(page.locator(":focus")).waitFor();
  await panel.and(page.locator("[inert]")).waitFor({ state: "attached" });
  // From a bookmarked version URL, Escape closes the version and focus goes to its history row.
  const versionURL = new URL(await opener.getAttribute("href"), base);
  const row = page.locator(`a[href*="version=${versionURL.searchParams.get("version")}"]`);
  await page.goto(versionURL.href, { waitUntil: "domcontentloaded" });
  await panel.and(page.locator(":focus")).waitFor();
  await row.waitFor({ state: "attached" });
  await page.keyboard.press("Escape");
  await row
    .and(page.locator(":focus"))
    .waitFor()
    .catch(() => {
      throw new Error("EXIT FAIL product: closing a bookmarked version does not focus its history row");
    });
  // Closing the whole pane from an open version gives focus to the pane's open button.
  await page.keyboard.press("Enter");
  await panel.and(page.locator(":focus")).waitFor();
  await page.getByRole("button", { name: "Close navigation pane", exact: true }).focus();
  await page.keyboard.press("Enter");
  await page
    .getByRole("button", { name: "Open navigation pane", exact: true })
    .and(page.locator(":focus"))
    .waitFor()
    .catch(() => {
      throw new Error("EXIT FAIL product: closing the navigation pane does not focus its open button");
    });
  console.error("PASS version history keyboard walk");
  const mobile = await guardedContext({
    viewport: { width: 390, height: 844 },
    isMobile: true,
    hasTouch: true,
    storageState: { cookies: await context.cookies(), origins: [] },
  });
  await mobile.addInitScript(() => {
    const matchMedia = window.matchMedia.bind(window);
    window.matchMedia = (query) => matchMedia(query === "(display-mode: standalone)" ? "(min-width: 0px)" : query);
    const shareCalls = [];
    window.shareCalls = shareCalls;
    navigator.share = async (payload) => {
      shareCalls.push(payload);
    };
    const viewport = new EventTarget();
    let keyboardHeight = 0;
    Object.defineProperties(viewport, {
      height: { get: () => window.innerHeight - keyboardHeight },
      width: { get: () => window.innerWidth },
      scale: { value: 1 },
      offsetTop: { value: 0 },
      offsetLeft: { value: 0 },
    });
    Object.defineProperty(window, "visualViewport", { value: viewport });
    window.resizeForKeyboard = (height) => {
      keyboardHeight = height;
      viewport.dispatchEvent(new Event("resize"));
    };
    window.scrollViewport = () => viewport.dispatchEvent(new Event("scroll"));
  });
  const phone = await mobile.newPage();
  const cdp = await mobile.newCDPSession(phone);
  await cdp.send("Emulation.setSafeAreaInsetsOverride", { insets: { top: 47, right: 0, bottom: 34, left: 0 } });
  await phone.goto(itemURL, { waitUntil: "domcontentloaded" });

  const composer = phone.locator("[data-keyboard-anchor]");
  const comment = composer.getByRole("button", { name: "Comment", exact: true });
  await comment.waitFor();
  await composer.evaluate((element) => element.scrollIntoView({ block: "end" }));
  await phone.waitForFunction(() => {
    const shell = getComputedStyle(document.querySelector("[data-app-shell]"));
    const box = document.querySelector("[data-keyboard-anchor]").getBoundingClientRect();
    return shell.paddingTop === "47px" && shell.paddingBottom === "34px" && box.bottom <= 810;
  });
  await composer.locator(".ProseMirror").click();
  await phone.keyboard.insertText("Synthetic keyboard walk");
  await phone.evaluate(() => window.resizeForKeyboard(336));
  await phone.waitForFunction(
    (button) => {
      const selection = getSelection();
      const range = selection.rangeCount && selection.getRangeAt(0);
      const caret = range && (range.getClientRects()[0] || range.getBoundingClientRect());
      const box = button.getBoundingClientRect();
      return (
        document.documentElement.style.getPropertyValue("--app-height") === "508px" &&
        caret &&
        caret.top >= 0 &&
        caret.bottom <= 508 &&
        box.top >= 0 &&
        box.bottom <= 508
      );
    },
    await comment.elementHandle()
  );
  // Safari scrolls the visual viewport while the keyboard is open; once it closes nothing stays scrolled and the header
  // sits at the shell's top padding again (ruling 187 (3)).
  await phone.evaluate(() => window.scrollViewport());
  await composer.locator(".ProseMirror").press("ControlOrMeta+a");
  await phone.keyboard.press("Backspace");
  await phone.evaluate(() => window.resizeForKeyboard(0));
  await phone.waitForFunction(() => {
    const shell = document.querySelector("[data-app-shell]");
    const main = shell.querySelector("main");
    const hidden = [];
    for (let box = document.querySelector("[data-keyboard-anchor]").parentElement; box; box = box.parentElement)
      if (getComputedStyle(box).overflowY === "hidden") hidden.push(box.scrollTop);
    return (
      !document.documentElement.style.getPropertyValue("--app-height") &&
      window.scrollY === 0 &&
      shell.scrollTop === 0 &&
      main.scrollTop === 0 &&
      hidden.every((top) => top === 0) &&
      main.getBoundingClientRect().top === parseFloat(getComputedStyle(shell).paddingTop)
    );
  });
  console.error("PASS installed-app safe areas and keyboard walk");
  const sidebarToggle = phone.locator("[data-sidebar-toggle]:not([inert] *):visible").first();
  // Below md only the person's own toggle stores the desktop sidebar choice (rulings 167 and 170).
  const local = (key) => phone.evaluate((name) => localStorage.getItem(name), key);
  const sidebarLink = phone.locator("#main-sidebar a[href]").first();
  await sidebarToggle.waitFor();
  await phone.waitForFunction(sidebarCollapsed);
  if ((await local("app_sidebar_collapsed")) !== null) {
    throw new Error("EXIT FAIL product: closing the phone sidebar on load stored the desktop sidebar choice");
  }
  await sidebarToggle.tap();
  await sidebarLink.and(phone.locator(":focus")).waitFor();
  const chosen = await local("app_sidebar_collapsed");
  await phone.keyboard.press("Escape");
  await sidebarToggle.and(phone.locator(":focus")).waitFor();
  await phone.waitForFunction(sidebarCollapsed);
  if ((await local("app_sidebar_collapsed")) !== chosen) {
    throw new Error("EXIT FAIL product: Escape on the phone sidebar stored the desktop sidebar choice");
  }
  await sidebarToggle.tap();
  await sidebarLink.and(phone.locator(":focus")).waitFor();
  await sidebarLink.tap();
  await phone.waitForFunction(sidebarCollapsed);
  if ((await local("app_sidebar_collapsed")) !== chosen) {
    throw new Error("EXIT FAIL product: tapping a phone sidebar link stored the desktop sidebar choice");
  }

  const historyURL = new URL(versionURL);
  historyURL.searchParams.delete("version");
  await phone.goto(historyURL.href, { waitUntil: "domcontentloaded" });
  const phoneRow = phone.locator(`a[href*="version=${versionURL.searchParams.get("version")}"]`);
  await phoneRow.press("Enter");
  const phonePanel = phone.getByRole("region", { name: "Version history", includeHidden: true });
  await phonePanel.and(phone.locator(":focus")).waitFor();
  await phone.waitForFunction(
    (element) =>
      Math.abs(element.getBoundingClientRect().width - element.parentElement.getBoundingClientRect().width) <= 1,
    await phonePanel.elementHandle()
  );
  const restore = phonePanel.getByRole("button", { name: "Restore", exact: true });
  await restore.and(phone.locator(":enabled")).waitFor();
  await phone.keyboard.press("Tab");
  await restore.and(phone.locator(":focus")).waitFor();
  const paneToggle = phonePanel.getByRole("button", { name: "All versions", exact: true });
  await phone.keyboard.press("Tab");
  await paneToggle.and(phone.locator(":focus")).waitFor();
  await phone.keyboard.press("Enter");
  await phoneRow.and(phone.locator(":focus")).waitFor();
  await phone.getByRole("button", { name: "Close navigation pane", exact: true }).press("Enter");
  await phone.getByRole("button", { name: "Open navigation pane", exact: true }).and(phone.locator(":focus")).waitFor();
  // Closing the pane left the plain page URL: from there the phone Outline pane takes focus, leaves the covered
  // editor inert and returns focus on close (no reload, so the copy's web asset rate limit is not spent again).
  if (new URL(phone.url()).search) throw new Error(`EXIT FAIL product: closing the pane left ${phone.url()}`);
  const openPane = phone.getByRole("button", { name: "Open navigation pane", exact: true });
  await openPane.press("Enter");
  await phone
    .getByRole("tab", { name: "Outline" })
    .and(phone.locator(":focus"))
    .waitFor()
    .catch(() => {
      throw new Error("EXIT FAIL product: the phone Outline pane does not take focus");
    });
  if ((await phone.locator("[inert] .ProseMirror").count()) === 0)
    throw new Error("EXIT FAIL product: the editor under the phone Outline pane is not inert");
  await phone.getByRole("button", { name: "Close navigation pane", exact: true }).press("Enter");
  await openPane.and(phone.locator(":focus")).waitFor();
  // A phone visit to a module starts with Details closed without storing that choice for the desktop.
  const [, slug, , projectId] = new URL(pageURL).pathname.split("/");
  const modules = await (await get(`${base}/api/workspaces/${slug}/projects/${projectId}/modules/`)).json();
  const moduleId = (Array.isArray(modules) ? modules : (modules.results ?? []))[0]?.id;
  if (!moduleId) throw new Error("EXIT FAIL harness: no module to open");
  // in-app navigation, so the copy's web asset rate limit is not spent on a reload
  await phone.evaluate((path) => {
    history.pushState({}, "", path);
    dispatchEvent(new PopStateEvent("popstate"));
  }, `/${slug}/projects/${projectId}/modules/${moduleId}/`);
  await phone.getByRole("button", { name: "Details", exact: true }).filter({ visible: true }).first().waitFor();
  if ((await local("module_sidebar_collapsed")) !== null) {
    throw new Error("EXIT FAIL product: a phone visit to a module stored the Details choice");
  }
  console.error("PASS phone sidebar and version pane keyboard walk");

  const pagesList = new URL("./", pageURL.replace(/\/$/, ""));
  const back = phone.getByRole("button", { name: "Go back", exact: true });
  await phone.goto(pagesList.href, { waitUntil: "domcontentloaded" });
  const pageLink = phone.getByText("Handbook", { exact: true }).first();
  await pageLink.waitFor();
  if (await back.count()) throw new Error("EXIT FAIL product: Back appeared on the first installed-app screen");
  await pageLink.tap();
  await back.waitFor();
  const sharedURL = phone.url();
  await phone.getByRole("button", { name: "Share", exact: true }).first().tap();
  const calls = await phone.evaluate(() => window.shareCalls);
  if (
    calls.length !== 1 ||
    calls[0].title !== "Handbook" ||
    calls[0].url.replace(/\/$/, "") !== sharedURL.replace(/\/$/, "")
  ) {
    throw new Error("EXIT FAIL product: the share sheet did not receive the page title and URL");
  }
  await back.tap();
  await phone.waitForURL(pagesList.href);
  await pageLink.waitFor();
  await back.waitFor({ state: "hidden" });
  await mobile.close();
  console.error("PASS installed-app Back and Share walk");

  const archivedResponse = await get(`${base}/api/workspaces/${slug}/projects/${projectId}/archived-issues/`);
  if (archivedResponse.status() !== 200) {
    throw new Error(`EXIT FAIL product: listing archived work items returned HTTP ${archivedResponse.status()}`);
  }
  const archivedId = (await archivedResponse.json()).results[0]?.id;
  if (!archivedId) throw new Error("EXIT FAIL harness: no archived work item to open");
  const archivedURL = new URL(`/${slug}/projects/${projectId}/archives/issues/${archivedId}`, base).href;

  // From 768 to 1023 px the work item's Properties panel is an overlay: the header toggle opens it by keyboard, focus
  // moves into it, the work item behind it is inert, and Escape closes it with focus back on the toggle (ruling 204).
  const tablet = await guardedContext({
    viewport: { width: 768, height: 1024 },
    storageState: { cookies: await context.cookies(), origins: [] },
  });
  const pad = await tablet.newPage();
  for (const [kind, url] of [
    ["live", itemURL],
    ["archived", archivedURL],
  ]) {
    await pad.goto(url, { waitUntil: "domcontentloaded" });
    const propertiesToggle = pad.getByRole("button", { name: "Properties", exact: true });
    // the header toggle renders before the work item's panel, and the editor loads after the page (W7.2)
    await pad.locator("#work-item-properties").waitFor({ state: "attached" });
    await pad.locator(".ProseMirror").first().waitFor();
    if (await pad.evaluate(propertiesOpen))
      throw new Error(`EXIT FAIL product: ${kind} Properties is open on load at 768`);
    await propertiesToggle.waitFor();
    await propertiesToggle.focus();
    await pad.keyboard.press("Enter");
    await pad.waitForFunction(propertiesOpen);
    await pad
      .locator("#work-item-properties :focus")
      .waitFor()
      .catch(() => {
        throw new Error("EXIT FAIL product: opening Properties at 768 does not move focus into it");
      });
    if ((await pad.locator("[inert] .ProseMirror").count()) === 0)
      throw new Error("EXIT FAIL product: the work item under the Properties overlay is not inert");
    await pad.keyboard.press("Escape");
    await propertiesToggle
      .and(pad.locator(":focus"))
      .waitFor()
      .catch(() => {
        throw new Error("EXIT FAIL product: Escape on Properties at 768 does not return focus to its toggle");
      });
    await pad.waitForFunction(() => document.querySelector("#work-item-properties").inert);
    // A press on the covered work item only closes the overlay, and focus is back on the toggle.
    await pad.keyboard.press("Enter");
    await pad.waitForFunction(propertiesOpen);
    const covered = await pad.locator(".ProseMirror").first().boundingBox();
    await pad.mouse.click(covered.x + 10, covered.y + 10);
    await propertiesToggle
      .and(pad.locator(":focus"))
      .waitFor()
      .catch(() => {
        throw new Error("EXIT FAIL product: a press outside Properties at 768 does not return focus to its toggle");
      });
    await pad.waitForFunction(() => document.querySelector("#work-item-properties").inert);
    if ((await pad.evaluate((key) => localStorage.getItem(key), "issue_detail_sidebar_collapsed")) !== null) {
      throw new Error(`EXIT FAIL product: the ${kind} work item stored the Properties choice`);
    }
    console.error(`PASS ${kind} work-item Properties overlay keyboard walk`);
  }
  await tablet.close();
  if (outside.size) throw new Error("the browser requested a non-loopback URL");
  console.log("EDITED");
  const input = createInterface({ input: process.stdin });
  for await (const line of input) {
    if (line.trim() === "close") break;
  }
  input.close();
}

try {
  context = await guardedContext();
  const csrf = await get(`${base}/auth/get-csrf-token/`);
  const { csrf_token } = await csrf.json();
  if (!note(`${base}/auth/sign-in/`)) throw new Error(`refused non-loopback request ${base}/auth/sign-in/`);
  const login = await context.request.post(`${base}/auth/sign-in/`, {
    form: {
      email: "member.w2@hercules.test",
      password: process.env.EXIT_PASSWORD,
      csrfmiddlewaretoken: csrf_token,
      next_path: "",
    },
    headers: { Referer: `${base}/`, Origin: base },
    maxRedirects: 0,
  });
  if (login.status() !== 302) throw new Error(`Sign-in returned HTTP ${login.status()}`);

  if (pdfName === "--edit-embeds") await editEmbeds();
  else await runExitWalk();
  if (outside.size) throw new Error("the browser requested a non-loopback URL");
} finally {
  await browser.close();
  for (const url of outside) {
    console.error(
      `EXIT FAIL product: the browser requested ${url} (not loopback, not in hercules/agent/stored-urls.txt); remove the request or list it with a reason`
    );
  }
  if (outside.size) process.exitCode = 1;
}

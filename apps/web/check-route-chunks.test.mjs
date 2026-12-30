// Copyright (c) 2026 the Hercules contributors
// SPDX-License-Identifier: AGPL-3.0-only
/* global expect, test */
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { LIBRARIES, checkRouteChunks } from "./check-route-chunks.mjs";

// A build with a list route under a layout, a page route and a profile route; the arguments decide what the list
// route and its layout preload.
function build(listImports, layoutImports = []) {
  const dir = mkdtempSync(path.join(tmpdir(), "route-chunks-"));
  mkdirSync(path.join(dir, "assets"));
  const files = {
    "entry.js": "",
    "list.js": "",
    "layout.js": "",
    "page.js": "",
    "profile.js": "",
    "editor.js": LIBRARIES.editor.marker,
    "chart.js": `"${LIBRARIES.recharts.marker}"`,
  };
  for (const [name, body] of Object.entries(files)) writeFileSync(path.join(dir, "assets", name), body);
  const routes = {
    root: { id: "root", module: "/assets/entry.js", imports: [] },
    "(all)/[workspaceSlug]/(projects)/projects/(detail)/[projectId]/issues/(list)/layout": {
      parentId: "root",
      module: "/assets/layout.js",
      imports: layoutImports,
    },
    "(all)/[workspaceSlug]/(projects)/projects/(detail)/[projectId]/issues/(list)/page": {
      parentId: "(all)/[workspaceSlug]/(projects)/projects/(detail)/[projectId]/issues/(list)/layout",
      module: "/assets/list.js",
      imports: listImports,
    },
    "(all)/[workspaceSlug]/(projects)/projects/(detail)/[projectId]/pages/(detail)/[pageId]/page": {
      parentId: "root",
      module: "/assets/page.js",
      imports: ["/assets/editor.js"],
    },
    "(all)/[workspaceSlug]/(projects)/profile/[userId]/page": {
      parentId: "root",
      module: "/assets/profile.js",
      imports: ["/assets/chart.js"],
    },
  };
  writeFileSync(
    path.join(dir, "assets", "manifest-0a1b2c3d.js"),
    `window.__reactRouterManifest=${JSON.stringify({ entry: { module: "/assets/entry.js", imports: [] }, routes })};`
  );
  return dir;
}

test("the editor and recharts preloaded only on their allowed routes pass", () => {
  expect(checkRouteChunks(build([]))).toEqual([]);
});

test("a list route that preloads the editor or recharts fails, naming the route and the file", () => {
  const problems = checkRouteChunks(build(["/assets/editor.js", "/assets/chart.js"]));
  expect(problems).toHaveLength(2);
  expect(problems[0]).toMatch(/issues\/\(list\)\/page preloads editor \(\/assets\/editor\.js\)/);
  expect(problems[1]).toMatch(/issues\/\(list\)\/page preloads recharts \(\/assets\/chart\.js\)/);
});

test("a layout that preloads the editor fails for the list route under it", () => {
  const problems = checkRouteChunks(build([], ["/assets/editor.js"]));
  expect(problems).toContainEqual(
    expect.stringMatching(/issues\/\(list\)\/page preloads editor \(\/assets\/editor\.js\)/)
  );
});

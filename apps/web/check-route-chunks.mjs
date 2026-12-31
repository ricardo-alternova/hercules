// Copyright (c) 2026 the Hercules contributors
// SPDX-License-Identifier: AGPL-3.0-only
// Usage: node check-route-chunks.mjs [BUILD_CLIENT_DIR]   (default build/client; runs after react-router build)
// Fails the build when a route preloads the editor or recharts outside the routes allowed to. Every other
// route loads them lazily, where an editor or chart renders (components/editor/lazy-editor.tsx, progress-chart.tsx).
import { readdirSync, readFileSync, realpathSync } from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

// A string only the library's own code contains; chunk names are hashed and may merge.
export const LIBRARIES = {
  editor: { marker: "There is no position before the top-level node", allowed: [/\/pages\/\((detail|list)\)\//] },
  recharts: { marker: "recharts-surface", allowed: [/\/profile\/\[userId\]\/page$/] },
};

export function checkRouteChunks(dir) {
  const assets = path.join(dir, "assets");
  const manifestFile = readdirSync(assets).find((f) => /^manifest-[\w-]+\.js$/.test(f));
  if (!manifestFile) throw new Error(`no React Router manifest in ${assets}`);
  const source = readFileSync(path.join(assets, manifestFile), "utf8");
  const manifest = JSON.parse(source.slice(source.indexOf("=") + 1).replace(/;\s*$/, ""));
  const holds = new Map();
  const has = (file, lib) => {
    const key = `${lib}:${file}`;
    if (!holds.has(key)) holds.set(key, readFileSync(path.join(dir, file), "utf8").includes(LIBRARIES[lib].marker));
    return holds.get(key);
  };
  const problems = [];
  for (const [id, route] of Object.entries(manifest.routes)) {
    if (!route.module) continue;
    const files = new Set([manifest.entry.module, ...manifest.entry.imports]);
    for (let r = route; r; r = manifest.routes[r.parentId])
      for (const f of [r.module, ...(r.imports ?? [])]) files.add(f);
    for (const lib of Object.keys(LIBRARIES)) {
      if (LIBRARIES[lib].allowed.some((re) => re.test(id))) continue;
      const hit = [...files].find((f) => has(f, lib));
      if (hit) problems.push(`${id} preloads ${lib} (${hit})`);
    }
  }
  return problems;
}

// Run as a script (also from a symlinked checkout or a path with spaces), not when the test imports it.
if (process.argv[1] && import.meta.url === pathToFileURL(realpathSync(process.argv[1])).href) {
  const problems = checkRouteChunks(process.argv[2] ?? "build/client");
  for (const p of problems) console.error(p);
  if (problems.length) process.exit(1);
  console.log("route chunks: editor and recharts load only where they render");
}

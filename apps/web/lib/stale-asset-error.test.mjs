// Copyright (c) 2026 the Hercules contributors
// SPDX-License-Identifier: AGPL-3.0-only
/* global expect, test, vi */

test("a new version waits for text the server does not have, and says so meanwhile", async () => {
  const stored = new Map();
  const reload = vi.fn();
  vi.stubGlobal("sessionStorage", { getItem: (k) => stored.get(k) ?? null, setItem: (k, v) => stored.set(k, v) });
  vi.stubGlobal("window", { location: { reload } });
  const unsaved = await import("./unsaved-work.ts");
  const { recoverFromStaleAsset } = await import("./stale-asset-error.ts");
  unsaved.setUnsaved("description", async () => undefined);
  expect(recoverFromStaleAsset()).toBe(true);
  expect(unsaved.isUpdatePending()).toBe(true);
  await new Promise((resolve) => setTimeout(resolve, 10));
  expect(reload).not.toHaveBeenCalled();
  unsaved.clearUnsaved("description");
  await vi.waitFor(() => expect(reload).toHaveBeenCalledTimes(1));
});

test("once a boxed load settles, a new version reloads again", async () => {
  vi.resetModules();
  const stored = new Map();
  const reload = vi.fn();
  vi.stubGlobal("sessionStorage", { getItem: (k) => stored.get(k) ?? null, setItem: (k, v) => stored.set(k, v) });
  vi.stubGlobal("window", { location: { reload } });
  const { loadWithoutReload, recoverFromStaleAsset } = await import("./stale-asset-error.ts");
  let settle;
  const boxed = loadWithoutReload(() => new Promise((resolve) => (settle = resolve)));
  expect(recoverFromStaleAsset()).toBe(false);
  settle();
  await boxed;
  expect(recoverFromStaleAsset()).toBe(true);
  await vi.waitFor(() => expect(reload).toHaveBeenCalledTimes(1));
});

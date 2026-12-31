// Copyright (c) 2026 the Hercules contributors
// SPDX-License-Identifier: AGPL-3.0-only
/* global expect, test, vi */

test("a chunk asked for offline loads once the browser is back online, not before", async () => {
  const target = new EventTarget();
  const nav = { onLine: false };
  vi.stubGlobal("navigator", nav);
  vi.stubGlobal("window", target);
  const { loadWhenOnline } = await import("./load-when-online.ts");
  const load = vi.fn(async () => "editor");
  const pending = loadWhenOnline(load);
  await new Promise((resolve) => setTimeout(resolve, 10));
  expect(load).not.toHaveBeenCalled();
  nav.onLine = true;
  target.dispatchEvent(new Event("online"));
  await expect(pending).resolves.toBe("editor");
  expect(load).toHaveBeenCalledTimes(1);
});

test("a chunk asked for online loads at once", async () => {
  vi.stubGlobal("navigator", { onLine: true });
  const { loadWhenOnline } = await import("./load-when-online.ts");
  const load = vi.fn(async () => "chart");
  await expect(loadWhenOnline(load)).resolves.toBe("chart");
  expect(load).toHaveBeenCalledTimes(1);
});

test("a chunk lost when the connection drops mid-load is asked for again once back online", async () => {
  const target = new EventTarget();
  const nav = { onLine: true };
  vi.stubGlobal("navigator", nav);
  vi.stubGlobal("window", target);
  const { loadWhenOnline } = await import("./load-when-online.ts");
  const load = vi.fn(async () => {
    if (load.mock.calls.length === 1) {
      nav.onLine = false;
      throw new TypeError("Failed to fetch dynamically imported module");
    }
    return "editor";
  });
  const pending = loadWhenOnline(load);
  await vi.waitFor(() => expect(load).toHaveBeenCalledTimes(1));
  await new Promise((resolve) => setTimeout(resolve, 10));
  expect(load).toHaveBeenCalledTimes(1);
  nav.onLine = true;
  target.dispatchEvent(new Event("online"));
  await expect(pending).resolves.toBe("editor");
  expect(load).toHaveBeenCalledTimes(2);
});

test("a chunk that fails while online rejects for its box to show Retry, and starts no reload meanwhile", async () => {
  const stored = new Map();
  const reload = vi.fn();
  vi.stubGlobal("navigator", { onLine: true });
  vi.stubGlobal("sessionStorage", { getItem: (k) => stored.get(k) ?? null, setItem: (k, v) => stored.set(k, v) });
  vi.stubGlobal("window", { location: { reload } });
  const { loadWhenOnline } = await import("./load-when-online.ts");
  const { recoverFromStaleAsset } = await import("./stale-asset-error.ts");
  let startedReload;
  const failure = new TypeError("Failed to fetch dynamically imported module");
  const load = async () => {
    // Vite's preload error event fires while the import is still pending.
    startedReload = recoverFromStaleAsset();
    throw failure;
  };
  await expect(loadWhenOnline(load)).rejects.toBe(failure);
  expect(startedReload).toBe(false);
  expect(stored.size).toBe(0);
  expect(reload).not.toHaveBeenCalled();
});

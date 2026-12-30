// Copyright (c) 2026 the Hercules contributors
// SPDX-License-Identifier: AGPL-3.0-only
/* global expect, test, vi */

test("a chunk asked for offline loads once the browser is back online, not before", async () => {
  const target = new EventTarget();
  vi.stubGlobal("navigator", { onLine: false });
  vi.stubGlobal("window", target);
  const { loadWhenOnline } = await import("./load-when-online.ts");
  const load = vi.fn(async () => "editor");
  const pending = loadWhenOnline(load);
  await new Promise((resolve) => setTimeout(resolve, 10));
  expect(load).not.toHaveBeenCalled();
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

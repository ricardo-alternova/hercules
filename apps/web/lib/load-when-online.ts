/**
 * Copyright (c) 2026 the Hercules contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 */

// A lazy chunk asked for offline waits for the connection instead of failing into the stale-asset
// reload, which would leave the tab on the browser's offline page. Its loading state shows meanwhile.
export const loadWhenOnline = <T>(load: () => Promise<T>): Promise<T> =>
  navigator.onLine
    ? load()
    : new Promise<void>((resolve) => window.addEventListener("online", () => resolve(), { once: true })).then(load);

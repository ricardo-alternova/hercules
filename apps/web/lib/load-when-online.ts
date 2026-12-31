/**
 * Copyright (c) 2026 the Hercules contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 */

import { loadWithoutReload } from "./stale-asset-error";

const online = () => new Promise<void>((resolve) => window.addEventListener("online", () => resolve(), { once: true }));

// A lazy chunk asked for offline, or lost when the connection drops mid-load, waits for the connection and asks
// again; its loading state shows meanwhile. A failure while online goes to the chunk's own box, never the reload.
export const loadWhenOnline = <T>(load: () => Promise<T>): Promise<T> =>
  navigator.onLine
    ? loadWithoutReload(load).catch((error: unknown) => {
        if (navigator.onLine) throw error;
        return loadWhenOnline(load);
      })
    : online().then(() => loadWhenOnline(load));

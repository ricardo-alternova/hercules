// Copyright (c) 2026 the Hercules contributors
// SPDX-License-Identifier: AGPL-3.0-only
// Hercules registers no service worker. Plane builds from August 2024 (next-pwa) registered one here that cached pages.
// A browser that still has that registration fetches this file on its next update check: it installs, deletes
// every cache this origin holds and unregisters itself. It has no fetch handler, so it never serves a request.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.map((key) => caches.delete(key))))
      .then(() => self.registration.unregister())
  );
});

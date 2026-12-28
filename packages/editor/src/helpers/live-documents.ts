/**
 * Copyright (c) 2026 the Hercules contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 */

import type { HocuspocusProvider } from "@hocuspocus/provider";

// Stateless messages between an open page and the live server.
export const LIVE_STORE_NOW = "hercules:store-now";
export const LIVE_STORED = "hercules:stored";
export const LIVE_STORE_FAILED = "hercules:store-failed";

const providers = new Set<HocuspocusProvider>();

export const trackLiveDocument = (provider: HocuspocusProvider) => {
  providers.add(provider);
  return () => {
    providers.delete(provider);
  };
};

/**
 * Asks the live server to store every open page now, while the session is still valid.
 * Resolves true when something may not be stored: a page that has changes the server
 * has not acknowledged, failed to store or did not answer in time.
 */
export const storeLiveDocuments = (timeoutMs: number): Promise<boolean> =>
  Promise.all(
    [...providers].map((provider) => {
      if (!provider.isSynced) return provider.hasUnsyncedChanges;
      return new Promise<boolean>((resolve) => {
        const finish = (unsaved: boolean) => {
          clearTimeout(timer);
          provider.off("stateless", onStateless);
          // oxlint-disable-next-line promise/no-multiple-resolved -- finish clears the timer and removes the acknowledgement listener.
          resolve(unsaved || provider.hasUnsyncedChanges);
        };
        const onStateless = ({ payload }: { payload: string }) => {
          if (payload === LIVE_STORED || payload === LIVE_STORE_FAILED) finish(payload === LIVE_STORE_FAILED);
        };
        const timer = setTimeout(() => finish(true), timeoutMs);
        provider.on("stateless", onStateless);
        provider.sendStateless(LIVE_STORE_NOW);
      });
    })
  ).then((results) => results.some(Boolean));

export const hasUnsyncedLiveChanges = () => [...providers].some((provider) => provider.hasUnsyncedChanges);

/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { onStatelessPayload } from "@hocuspocus/server";
import { DocumentCollaborativeEvents, LIVE_STORE_FAILED, LIVE_STORE_NOW, LIVE_STORED } from "@plane/editor/lib";
import type { TDocumentEventsServer } from "@plane/editor/lib";
import { titleStores } from "@/extensions/title-sync";
import { HocusPocusServerManager } from "@/hocuspocus";

// A sign-out waits about 3 s for every tab; store-now answers within that.
export const STORE_NOW_DEADLINE_MS = 2500;

const withinDeadline = async <T>(work: Promise<T>): Promise<T> => {
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    return await Promise.race([
      work,
      new Promise<never>((_, reject) => {
        timer = setTimeout(() => reject(new Error("store-now deadline")), STORE_NOW_DEADLINE_MS);
      }),
    ]);
  } finally {
    clearTimeout(timer);
  }
};

/**
 * Broadcast the client event to all the clients so that they can update their state
 * @param param0
 */
export const onStateless = async (data: onStatelessPayload) => {
  const { payload, document, connection } = data;
  // Before a sign-out: store now, with the session that made the changes, and say whether it worked.
  if (payload === LIVE_STORE_NOW) {
    // A read-only connection has nothing of its own to store and may not hurry the writer's store.
    if (connection.readOnly) {
      connection.sendStateless(LIVE_STORED);
      return;
    }
    const debouncer = HocusPocusServerManager.getInstance().getServer()?.debouncer;
    if (!debouncer) {
      connection.sendStateless(LIVE_STORE_FAILED);
      return;
    }
    const id = `onStoreDocument-${document.name}`;
    try {
      const titleStored = await withinDeadline(
        (async () => {
          // The title first: the API writes the page row for each, so concurrent writes lose one of them.
          const title = await (titleStores.get(data) ?? true);
          // Runs a pending store now; a store whose timer already fired holds the document's save lock.
          await debouncer.executeNow(id);
          await document.saveMutex.waitForUnlock();
          // Let the debouncer settle its bookkeeping for the store that just finished.
          await new Promise((resolve) => setTimeout(resolve, 0));
          return title;
        })()
      );
      // hocuspocus 3.4.4 keeps a rejected store marked as running, so one still running after the lock is free failed.
      const stored = titleStored && !debouncer.isCurrentlyExecuting(id);
      connection.sendStateless(stored ? LIVE_STORED : LIVE_STORE_FAILED);
    } catch {
      connection.sendStateless(LIVE_STORE_FAILED);
    }
    return;
  }
  const response = DocumentCollaborativeEvents[payload as TDocumentEventsServer]?.client;
  // A read-only connection may not announce page events to the other clients.
  if (response && !connection.readOnly) {
    document.broadcastStateless(response);
  }
};

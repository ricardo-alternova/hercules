/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { onStatelessPayload } from "@hocuspocus/server";
import { DocumentCollaborativeEvents, LIVE_STORE_FAILED, LIVE_STORE_NOW, LIVE_STORED } from "@plane/editor/lib";
import type { TDocumentEventsServer } from "@plane/editor/lib";
import { HocusPocusServerManager } from "@/hocuspocus";

/**
 * Broadcast the client event to all the clients so that they can update their state
 * @param param0
 */
export const onStateless = async ({ payload, document, connection }: onStatelessPayload) => {
  // Before a sign-out: store now, with the session that made the changes, and say whether it worked.
  if (payload === LIVE_STORE_NOW) {
    const debouncer = HocusPocusServerManager.getInstance().getServer()?.debouncer;
    if (!debouncer) {
      connection.sendStateless(LIVE_STORE_FAILED);
      return;
    }
    const id = `onStoreDocument-${document.name}`;
    try {
      await debouncer.executeNow(id);
      // executeNow has no promise for a save whose timer already fired.
      while (debouncer.isCurrentlyExecuting(id)) {
        // oxlint-disable-next-line no-await-in-loop -- polling until the running save finishes
        await new Promise((resolve) => setTimeout(resolve, 10));
      }
      connection.sendStateless(LIVE_STORED);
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

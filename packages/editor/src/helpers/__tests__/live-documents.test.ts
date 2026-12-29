/**
 * Copyright (c) 2026 the Hercules contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 */

import type { HocuspocusProvider } from "@hocuspocus/provider";
import { afterEach, describe, expect, test, vi } from "vitest";
import {
  LIVE_STORE_FAILED,
  LIVE_STORE_NOW,
  LIVE_STORED,
  storeLiveDocuments,
  trackLiveDocument,
} from "../live-documents";

const cleanups: (() => void)[] = [];
afterEach(() => {
  for (const cleanup of cleanups.splice(0)) cleanup();
  vi.useRealTimers();
});

function openDocument(hasUnsyncedChanges = false) {
  const listeners = new Set<(message: { payload: string }) => void>();
  const provider = {
    hasUnsyncedChanges,
    isSynced: true,
    sendStateless: vi.fn(),
    on: (_event: string, listener: (message: { payload: string }) => void) => listeners.add(listener),
    off: (_event: string, listener: (message: { payload: string }) => void) => listeners.delete(listener),
  };
  cleanups.push(trackLiveDocument(provider as unknown as HocuspocusProvider));
  return { provider, reply: (payload: string) => listeners.forEach((listener) => listener({ payload })), listeners };
}

describe("storing open pages before sign-out", () => {
  test.each([
    [LIVE_STORED, false],
    [LIVE_STORE_FAILED, true],
  ])("uses the server acknowledgement %s", async (message, unsaved) => {
    const { provider, reply, listeners } = openDocument();
    const result = storeLiveDocuments(20);
    expect(provider.sendStateless).toHaveBeenCalledWith(LIVE_STORE_NOW);
    reply(message);
    await expect(result).resolves.toBe(unsaved);
    expect(listeners.size).toBe(0);
  });

  test("reports a response timeout", async () => {
    vi.useFakeTimers();
    const { listeners } = openDocument();
    const result = storeLiveDocuments(20);
    await vi.advanceTimersByTimeAsync(20);
    await expect(result).resolves.toBe(true);
    expect(listeners.size).toBe(0);
  });

  test("reports changes still waiting to reach the server", async () => {
    const { reply } = openDocument(true);
    const result = storeLiveDocuments(20);
    reply(LIVE_STORED);
    await expect(result).resolves.toBe(true);
  });

  test("a page not yet synced with changes counts as not stored", async () => {
    const { provider } = openDocument(true);
    provider.isSynced = false;
    await expect(storeLiveDocuments(20)).resolves.toBe(true);
    expect(provider.sendStateless).not.toHaveBeenCalled();
  });

  test("with several pages open, one that failed to store is reported", async () => {
    const stored = openDocument();
    const failed = openDocument();
    const result = storeLiveDocuments(20);
    stored.reply(LIVE_STORED);
    failed.reply(LIVE_STORE_FAILED);
    await expect(result).resolves.toBe(true);
  });
});

/**
 * Copyright (c) 2026 the Hercules contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 */

import { Document, useDebounce } from "@hocuspocus/server";
import type { onStatelessPayload } from "@hocuspocus/server";
import { afterEach, describe, expect, it, vi } from "vitest";

const server = vi.hoisted(() => ({ debouncer: undefined as unknown }));
vi.mock("@/hocuspocus", () => ({
  HocusPocusServerManager: { getInstance: () => ({ getServer: () => server }) },
}));
vi.mock("@plane/editor/lib", () => ({
  DocumentCollaborativeEvents: {},
  LIVE_STORE_NOW: "hercules:store-now",
  LIVE_STORED: "hercules:stored",
  LIVE_STORE_FAILED: "hercules:store-failed",
}));
vi.mock("@/extensions/title-sync", () => ({ titleStores: new WeakMap() }));

import { titleStores } from "@/extensions/title-sync";
import { STORE_NOW_DEADLINE_MS, onStateless } from "@/lib/stateless";

const setup = (readOnly = false) => {
  // The debouncer hocuspocus 3.4.4 stores documents with, unchanged.
  const debouncer = useDebounce();
  server.debouncer = debouncer;
  const document = new Document("page-1");
  const sendStateless = vi.fn();
  const data = {
    payload: "hercules:store-now",
    document,
    connection: { readOnly, sendStateless },
  } as unknown as onStatelessPayload;
  const id = `onStoreDocument-${document.name}`;
  // The way hocuspocus schedules a store: inside the document's save lock.
  const store = (save: () => Promise<void>, wait: number) =>
    debouncer.debounce(id, () => document.saveMutex.runExclusive(save), wait, 10_000) as Promise<void> | undefined;
  return { data, debouncer, id, sendStateless, store };
};

afterEach(() => vi.useRealTimers());

describe("store-now", () => {
  it("answers failed at once and stops when the document's last store failed", async () => {
    const { data, debouncer, id, sendStateless, store } = setup();
    // A store that already ran and was rejected (an API error or an expired cookie).
    await store(() => Promise.reject(new Error("401")), 0)?.catch(() => undefined);
    expect(debouncer.isCurrentlyExecuting(id)).toBe(true);

    const checks = vi.spyOn(debouncer, "isCurrentlyExecuting");
    const started = Date.now();
    await onStateless(data);
    expect(sendStateless).toHaveBeenCalledExactlyOnceWith("hercules:store-failed");
    expect(Date.now() - started).toBeLessThan(500);

    // Nothing keeps polling after the answer.
    const after = checks.mock.calls.length;
    await new Promise((resolve) => setTimeout(resolve, 100));
    expect(checks.mock.calls.length).toBe(after);
  });

  it("answers failed when the pending store it runs fails", async () => {
    const { data, sendStateless, store } = setup();
    void store(() => Promise.reject(new Error("503")), 10_000)?.catch(() => undefined);
    await onStateless(data);
    expect(sendStateless).toHaveBeenCalledExactlyOnceWith("hercules:store-failed");
  });

  it("answers stored when the pending store succeeds", async () => {
    const { data, debouncer, id, sendStateless, store } = setup();
    const save = vi.fn(() => Promise.resolve());
    void store(save, 10_000);
    await onStateless(data);
    expect(save).toHaveBeenCalledTimes(1);
    expect(debouncer.isDebounced(id)).toBe(false);
    expect(sendStateless).toHaveBeenCalledExactlyOnceWith("hercules:stored");
  });

  it("waits for a store already running and answers with its outcome", async () => {
    const { data, sendStateless, store } = setup();
    const running: { finish?: () => void } = {};
    void store(() => new Promise<void>((resolve) => (running.finish = resolve)), 0);
    const answered = onStateless(data);
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(sendStateless).not.toHaveBeenCalled();
    running.finish?.();
    await answered;
    expect(sendStateless).toHaveBeenCalledExactlyOnceWith("hercules:stored");
  });

  it("answers failed at the deadline when a store never finishes", async () => {
    vi.useFakeTimers();
    const { data, sendStateless, store } = setup();
    void store(() => new Promise<void>(() => undefined), 0);
    const answered = onStateless(data);
    await vi.advanceTimersByTimeAsync(STORE_NOW_DEADLINE_MS);
    await answered;
    expect(sendStateless).toHaveBeenCalledExactlyOnceWith("hercules:store-failed");
  });

  it("answers failed when the body stored but the title did not", async () => {
    const { data, sendStateless, store } = setup();
    void store(() => Promise.resolve(), 10_000);
    titleStores.set(data, Promise.resolve(false));
    await onStateless(data);
    expect(sendStateless).toHaveBeenCalledExactlyOnceWith("hercules:store-failed");
  });

  it("stores the body only after the title is stored", async () => {
    const { data, debouncer, sendStateless, store } = setup();
    const save = vi.fn(() => Promise.resolve());
    void store(save, 10_000);
    const title: { finish?: (stored: boolean) => void } = {};
    titleStores.set(data, new Promise<boolean>((resolve) => (title.finish = resolve)));
    const executeNow = vi.spyOn(debouncer, "executeNow");
    const answered = onStateless(data);
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(executeNow).not.toHaveBeenCalled();
    title.finish?.(true);
    await answered;
    expect(save).toHaveBeenCalledTimes(1);
    expect(sendStateless).toHaveBeenCalledExactlyOnceWith("hercules:stored");
  });

  it("answers a read-only connection without storing or hurrying the writer's store", async () => {
    const { data, debouncer, id, sendStateless, store } = setup(true);
    const save = vi.fn(() => Promise.resolve());
    void store(save, 10_000);
    const executeNow = vi.spyOn(debouncer, "executeNow");
    await onStateless(data);
    expect(sendStateless).toHaveBeenCalledExactlyOnceWith("hercules:stored");
    expect(executeNow).not.toHaveBeenCalled();
    expect(save).not.toHaveBeenCalled();
    expect(debouncer.isDebounced(id)).toBe(true);
  });
});

// Copyright (c) 2026 the Hercules contributors
// SPDX-License-Identifier: AGPL-3.0-only
/* global expect, test */
import {
  clearUnsaved,
  confirmLeave,
  detachUnsaved,
  discardUnsaved,
  hasUnsaved,
  isUpdatePending,
  markUpdatePending,
  onlyDraftsUnsaved,
  saveUnsaved,
  setLeaveConfirmation,
  setUnsaved,
  subscribeUnsaved,
  whenSaved,
} from "./unsaved-work.ts";

test("a reload waits until all pending text is cleared", async () => {
  setUnsaved("description");
  setUnsaved("comment");
  let ready = false;
  const reload = whenSaved().then(() => {
    ready = true;
    return ready;
  });
  clearUnsaved("description");
  await Promise.resolve();
  expect(ready).toBe(false);
  clearUnsaved("comment");
  await reload;
  expect(ready).toBe(true);
});

test("saving retries descriptions and counts unsent comments", async () => {
  setUnsaved("description", async () => {
    clearUnsaved("description");
  });
  setUnsaved("comment");
  expect(await saveUnsaved()).toBe(true);
  clearUnsaved("comment");
  expect(await saveUnsaved()).toBe(false);
});

test("a waiting update is announced, and unsent comments are told apart from failed saves", () => {
  let calls = 0;
  const unsubscribe = subscribeUnsaved(() => calls++);
  setUnsaved("comment");
  expect(onlyDraftsUnsaved()).toBe(true);
  setUnsaved("description", async () => undefined);
  expect(onlyDraftsUnsaved()).toBe(false);
  expect(isUpdatePending()).toBe(false);
  markUpdatePending();
  expect(isUpdatePending()).toBe(true);
  expect(calls).toBe(3);
  unsubscribe();
  clearUnsaved("comment");
  clearUnsaved("description");
  expect(calls).toBe(3);
});

test("leaving asks only while text is not stored, and signing out drops what is left", () => {
  const asked = [];
  setLeaveConfirmation((signOut) => {
    asked.push(signOut);
    return false;
  });
  expect(confirmLeave()).toBe(true);
  setUnsaved("description", async () => undefined);
  expect(confirmLeave()).toBe(false);
  expect(confirmLeave(true)).toBe(false);
  expect(asked).toEqual([false, true]);
  // The editor went away and its text keeps retrying: leaving another screen does not ask; signing out does.
  detachUnsaved("description");
  expect(confirmLeave()).toBe(true);
  expect(confirmLeave(true)).toBe(false);
  expect(asked).toEqual([false, true, true]);
  discardUnsaved();
  expect(hasUnsaved()).toBe(false);
  setLeaveConfirmation(undefined);
});

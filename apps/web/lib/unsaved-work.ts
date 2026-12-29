/**
 * Copyright (c) 2026 the Hercules contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 */

// Text on screen that the server does not have yet, by owner (a description, a comment box).
// Reloads wait for it; sign-out stores what it can and reports the rest. Memory only.

type TSave = (() => Promise<void>) | undefined;

const unsaved = new Map<string, TSave>();
const listeners = new Set<() => void>();
// A new version is waiting for this text to be stored before it reloads.
let updatePending = false;

const notify = () => listeners.forEach((listener) => listener());

/** Marks text as not stored yet. `save` tries to store it now; omit it for drafts nobody sent. */
export const setUnsaved = (owner: string, save?: TSave) => {
  unsaved.set(owner, save);
  notify();
};

export const clearUnsaved = (owner: string) => {
  if (unsaved.delete(owner)) notify();
};

export const hasUnsaved = () => unsaved.size > 0;

/** Only drafts nobody sent (an unsent comment) are holding things up. */
export const onlyDraftsUnsaved = () => [...unsaved.values()].every((save) => !save);

export const subscribeUnsaved = (listener: () => void) => {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
};

export const isUpdatePending = () => updatePending;

/** A reload for a new version waits until nothing is unsaved. */
export const markUpdatePending = () => {
  updatePending = true;
  notify();
};

/** Tries every pending save once. Resolves true when something is still not stored. */
export const saveUnsaved = async () => {
  await Promise.allSettled([...unsaved.values()].map((save) => save?.()));
  return hasUnsaved();
};

/** Resolves once nothing is left unsaved. */
export const whenSaved = () =>
  new Promise<void>((resolve) => {
    const check = () => {
      if (hasUnsaved()) return;
      listeners.delete(check);
      resolve();
    };
    listeners.add(check);
    check();
  });

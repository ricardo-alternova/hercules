/**
 * Copyright (c) 2026 the Hercules contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 */

// Text on screen that the server does not have yet, by owner (a description, a comment box).
// Reloads wait for it; sign-out stores what it can and reports the rest. Memory only.

type TSave = (() => Promise<void>) | undefined;

const unsaved = new Map<string, TSave>();
// Owners whose editor went away while their text keeps trying to store: no longer on the screen.
const detached = new Set<string>();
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
  detached.delete(owner);
  if (unsaved.delete(owner)) notify();
};

/** The editor is gone; its text stays registered and keeps trying, but leaving this screen does not lose it. */
export const detachUnsaved = (owner: string) => {
  if (unsaved.has(owner)) detached.add(owner);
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

/** Drops every pending text: this tab signed out, the text cannot be stored any more. */
export const discardUnsaved = () => {
  unsaved.clear();
  detached.clear();
  notify();
};

export const isUnsaved = (owner: string) => unsaved.has(owner);

// Asks before the screen goes away, in the user's language; set while a private screen is mounted.
let askToLeave: (signOut: boolean) => boolean = () => true;
export const setLeaveConfirmation = (ask: ((signOut: boolean) => boolean) | undefined) => {
  askToLeave = ask ?? (() => true);
};

/** Text on this screen that the server does not have yet. */
export const hasUnsavedOnScreen = () => [...unsaved.keys()].some((owner) => !detached.has(owner));

/** Before the screen goes away (peek close, Back) or the tab signs out: asks while that would lose text. */
export const confirmLeave = (signOut = false) =>
  !(signOut ? hasUnsaved() : hasUnsavedOnScreen()) || askToLeave(signOut);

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

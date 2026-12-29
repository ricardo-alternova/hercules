/**
 * Copyright (c) 2026 the Hercules contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 */

/* oxlint-disable unicorn/require-post-message-target-origin -- BroadcastChannel already scopes replies to this origin. */

// The session as this tab sees it: expiry (a 401 on a private screen) and sign-out in this origin's
// other tabs. Memory and BroadcastChannel only; nothing is written to storage.
import { flushSync } from "react-dom";
import { API_BASE_URL } from "@plane/constants";
import { hasUnsaved, saveUnsaved } from "./unsaved-work";

type TMessage =
  | { type: "sign-out-prepare"; id: string }
  | { type: "sign-out-busy" | "sign-out-ready"; id: string; tab: string }
  | { type: "signed-out" }
  | { type: "signed-in" };

// How long a sign-out waits for this origin's tabs to store pages and pending text.
const STORE_TIMEOUT_MS = 3000;
// How long a sign-out waits for the other tabs to say they are storing.
const ANSWER_MS = 250;
// How long a retry waits to learn who is signed in; well inside a sign-out's wait.
const ACCOUNT_CHECK_MS = 1000;
// After a reload as a different account: text from the previous account was discarded.
export const OTHER_ACCOUNT_PARAM = "signed_in";

const randomId = () => Math.random().toString(36).slice(2);
const tab = randomId();
const channel =
  typeof window === "undefined" || typeof BroadcastChannel === "undefined"
    ? null
    : new BroadcastChannel("hercules-session");

let expired = false;
let leaving = false;
let pendingLiveStore = false;
// The account this screen was loaded for: text on it belongs to that account.
let account: string | undefined;
// What had focus when the session ended, for a same-account sign-in to return to.
let focusAtExpiry: HTMLElement | null = null;
// Set while a private screen is mounted (the session dialog subscribes); public screens ignore all of this.
const listeners = new Set<(expired: boolean) => void>();
const otherTabListeners = new Set<() => void>();

// On demand, so the API client does not pull in the editor; its chunk is in memory whenever a page is open.
const liveDocuments = () => import("@plane/editor").catch(() => null);

export const isSessionExpired = () => expired;
export const isSessionLeaving = () => leaving;
export const setSessionAccount = (id: string | undefined) => {
  account = id;
};
export const focusBeforeExpiry = (): HTMLElement | null => {
  if (!focusAtExpiry?.isConnected) return null;
  return focusAtExpiry;
};

/** Unmount the private screen and its leave prompts before discarding the session's drafts. */
export const discardSession = (next: string) => {
  leaving = true;
  expired = true;
  flushSync(() => listeners.forEach((listener) => listener(true)));
  window.location.replace(next);
};

export const subscribeSession = (listener: (expired: boolean) => void) => {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
};

/** Another tab of this origin signed in again; a dialog checks which account it is. */
export const subscribeOtherTabSignIn = (listener: () => void) => {
  otherTabListeners.add(listener);
  return () => {
    otherTabListeners.delete(listener);
  };
};

const setExpired = (value: boolean) => {
  if (expired === value) return;
  expired = value;
  listeners.forEach((listener) => listener(value));
};

/** A private request answered 401. False when no private screen is mounted to ask the user to sign in. */
export const expireSession = (): boolean => {
  if (listeners.size === 0) return false;
  if (!expired && document.activeElement instanceof HTMLElement && document.activeElement !== document.body)
    focusAtExpiry = document.activeElement;
  setExpired(true);
  return true;
};

/** A different account is signed in: reload this screen as that account, saying when text was discarded. */
export const switchAccount = async () => {
  const editor = await liveDocuments();
  const next = new URL(window.location.href);
  if (hasUnsaved() || editor?.hasUnsyncedLiveChanges()) next.searchParams.set(OTHER_ACCOUNT_PARAM, "other_account");
  discardSession(next.toString());
};

/**
 * Who is signed in now, without the API client's 401 handling: null when nobody is, undefined when the server gave
 * no answer. Rejects when the request fails.
 */
export const currentUserId = async (signal?: AbortSignal): Promise<string | null | undefined> => {
  const response = await fetch(`${API_BASE_URL}/api/users/me/`, { credentials: "include", cache: "no-store", signal });
  if (response.status === 401) return null;
  if (!response.ok) return undefined;
  const { id } = (await response.json()) as { id?: string };
  return id;
};

/**
 * Before text on this screen is sent again: is the account that typed it still the one signed in?
 * Another account means the text is discarded (the screen reloads as that account); no answer means not now.
 */
export const isSameAccount = async (): Promise<boolean> => {
  if (!account) return true;
  try {
    const id = await currentUserId(AbortSignal.timeout(ACCOUNT_CHECK_MS));
    if (id === null) {
      expireSession();
      return false;
    }
    if (id === account) return true;
    if (id) void switchAccount();
    return false;
  } catch {
    return false;
  }
};

/** The same account signed in again: pending saves retry. */
export const restoreSession = (announce: boolean) => {
  setExpired(false);
  if (announce) channel?.postMessage({ type: "signed-in" } satisfies TMessage);
};

// Give the server time to store pages and pending descriptions while the current session is valid.
const storeBeforeSignOut = async () => {
  let timeout: ReturnType<typeof setTimeout> | undefined;
  try {
    return await Promise.race([
      Promise.all([
        liveDocuments()
          .then((editor) => editor?.storeLiveDocuments(STORE_TIMEOUT_MS) ?? false)
          .catch(() => true),
        saveUnsaved(),
      ]).then(([pages]) => pages),
      new Promise<boolean>((resolve) => {
        timeout = setTimeout(() => resolve(true), STORE_TIMEOUT_MS + ANSWER_MS);
      }),
    ]);
  } finally {
    clearTimeout(timeout);
  }
};

/**
 * Before this tab signs out: every tab of the origin stores open pages and pending text, so the live
 * server does not try to store them later with a session that no longer exists.
 */
/* oxlint-disable promise/no-multiple-resolved -- finish removes the listener and cancels both deadlines. */
export const prepareSignOut = async () => {
  if (!channel) {
    await storeBeforeSignOut();
    return;
  }
  const id = randomId();
  const busy = new Set<string>();
  const others = new Promise<void>((resolve) => {
    let answered = false;
    const finish = () => {
      clearTimeout(deadline);
      clearTimeout(answerWindow);
      channel.removeEventListener("message", onMessage);
      resolve();
    };
    const onMessage = ({ data }: MessageEvent<TMessage>) => {
      if (!("id" in data) || data.id !== id || !("tab" in data)) return;
      if (data.type === "sign-out-busy") busy.add(data.tab);
      else busy.delete(data.tab);
      if (answered && busy.size === 0) finish();
    };
    const deadline = setTimeout(finish, STORE_TIMEOUT_MS + ANSWER_MS);
    channel.addEventListener("message", onMessage);
    const answerWindow = setTimeout(() => {
      answered = true;
      if (busy.size === 0) finish();
    }, ANSWER_MS);
  });
  channel.postMessage({ type: "sign-out-prepare", id } satisfies TMessage);
  await Promise.all([storeBeforeSignOut(), others]);
};

/* oxlint-enable promise/no-multiple-resolved */

// The sign-out request is still on its way: wait until the server has ended the session, or the
// sign-in screen would send this tab straight back in.
const sessionEnded = async () => {
  for (let attempt = 0; attempt < 20; attempt++) {
    try {
      // oxlint-disable-next-line no-await-in-loop -- one check at a time
      if ((await currentUserId()) === null) return true;
    } catch {
      return true;
    }
    // oxlint-disable-next-line no-await-in-loop -- polling until the session is gone
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  return false;
};

// A full navigation closes the live sockets and drops every draft held in memory.
const leaveAfterSignOut = async () => {
  if (!(await sessionEnded())) return;
  const editor = await liveDocuments();
  const lost = pendingLiveStore || hasUnsaved() || !!editor?.hasUnsyncedLiveChanges();
  discardSession(`/?signed_out=${lost ? "other_tab_unsaved" : "other_tab"}`);
};

/** This tab is signing out now: the other tabs close their pages and leave. */
export const announceSignOut = () => channel?.postMessage({ type: "signed-out" } satisfies TMessage);

channel?.addEventListener("message", ({ data }: MessageEvent<TMessage>) => {
  if (listeners.size === 0) return;
  if (data.type === "sign-out-prepare") {
    channel.postMessage({ type: "sign-out-busy", id: data.id, tab } satisfies TMessage);
    void storeBeforeSignOut()
      .then((pending) => {
        pendingLiveStore = pending;
        return pending;
      })
      .finally(() => channel.postMessage({ type: "sign-out-ready", id: data.id, tab } satisfies TMessage));
  } else if (data.type === "signed-out") {
    void leaveAfterSignOut();
  } else if (data.type === "signed-in") {
    otherTabListeners.forEach((listener) => listener());
  }
});

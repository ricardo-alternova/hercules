// Copyright (c) 2026 the Hercules contributors
// SPDX-License-Identifier: AGPL-3.0-only

/** Hercules runs as an installed app: its own window, with no address bar and no browser back button. */
export const isInstalledApp = (): boolean => window.matchMedia("(display-mode: standalone)").matches;

/** Phones and tablets share a link through the system share sheet; computers keep copying it. */
export const canShareLink = (): boolean =>
  typeof navigator.share === "function" && window.matchMedia("(pointer: coarse)").matches;

/** Opens the share sheet where canShareLink(), else copies. A dismissed sheet does nothing; a failing one copies. */
export async function shareLink(title: string, path: string, copy: () => unknown): Promise<void> {
  if (canShareLink()) {
    try {
      await navigator.share({ title, url: new URL(path, window.location.origin).toString() });
      return;
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") return;
    }
  }
  await copy();
}

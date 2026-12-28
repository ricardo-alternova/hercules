// Copyright (c) 2026 the Hercules contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { setToast } from "@plane/blocks/toast";

/** Hercules runs as an installed app: its own window, with no address bar and no browser back button. */
export const isInstalledApp = (): boolean => window.matchMedia("(display-mode: standalone)").matches;

/** Phones and tablets share a link through the system share sheet; computers keep copying it. */
export const canShareLink = (): boolean =>
  typeof navigator.share === "function" && window.matchMedia("(pointer: coarse)").matches;

/**
 * Opens the share sheet where canShareLink(), else copies. A dismissed sheet does nothing. A failing sheet has used up
 * the tap that Safari's clipboard needs, so instead of copying at once a toast offers Copy link for a fresh tap.
 */
export async function shareLink(
  title: string,
  path: string,
  copy: () => unknown,
  t: (key: string) => string
): Promise<void> {
  if (!canShareLink()) return void (await copy());
  try {
    await navigator.share({ title, url: new URL(path, window.location.origin).toString() });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") return;
    setToast({
      type: "error",
      title: t("common.share.failed"),
      actionItems: [{ label: t("common.actions.copy_link"), onClick: () => void copy() }],
    });
  }
}

/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback, useEffect, useRef, useState } from "react";

// One confirmation per leave: a peek cleared by the in-place link that asked does not ask again.
let leftAt = Number.NEGATIVE_INFINITY;
/** Asks before the screen goes away (a link, Back, a peek close, sign-out). */
export const askToLeave = (message: string) => {
  if (performance.now() - leftAt < 1000) return true;
  if (!confirm(message)) return false;
  leftAt = performance.now();
  return true;
};

//TODO: remove temp flag isActive later and use showAlert as the source of truth
const useReloadConfirmations = (isActive = true, message?: string, defaultShowAlert = false, onLeave?: () => void) => {
  const [showAlert, setShowAlert] = useState(defaultShowAlert);

  const alertMessage = message ?? "Are you sure you want to leave? Changes you made may not be saved.";

  const handleBeforeUnload = useCallback(
    (event: BeforeUnloadEvent) => {
      if (!isActive || !showAlert) return;
      event.preventDefault();
      event.returnValue = "";
    },
    [isActive, showAlert]
  );

  // the element that had focus before the click, so «Stay» returns focus there (a clicked link takes it on mousedown)
  const focusBefore = useRef<Element | null>(null);
  const handleMouseDown = useCallback(() => {
    focusBefore.current = document.activeElement;
  }, []);

  const handleAnchorClick = useCallback(
    (event: MouseEvent) => {
      if (!isActive || !showAlert) return;
      // Skip if event target is not available or defaultPrevented
      if (!event.target || event.defaultPrevented) return;
      // Skip control/command/option/alt+click
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      // check if the event target is an anchor, or a control that leaves the page in place (data-leaves-page, the
      // installed app's Back), or a child of one
      const eventTarget = event.target as HTMLElement;
      if (!eventTarget.closest("a, [data-leaves-page]")) return; // This is intentionally not type safe
      // check if anchor target is _blank
      const anchorElement = eventTarget.closest("a, [data-leaves-page]") as HTMLAnchorElement;
      const isAnchorTargetBlank = anchorElement.getAttribute("target") === "_blank";
      if (isAnchorTargetBlank) return;
      // show confirm dialog
      const isLeaving = askToLeave(alertMessage);
      if (isLeaving) {
        onLeave?.();
      } else {
        event.preventDefault();
        event.stopPropagation();
        if (focusBefore.current instanceof HTMLElement && focusBefore.current !== anchorElement)
          focusBefore.current.focus();
      }
    },
    [isActive, showAlert, alertMessage, onLeave]
  );

  useEffect(() => {
    // handle browser refresh
    window.addEventListener("beforeunload", handleBeforeUnload, true);
    // handle anchor tag click
    window.addEventListener("mousedown", handleMouseDown, true);
    window.addEventListener("click", handleAnchorClick, true);
    // TODO: handle back / forward button click

    return () => {
      // cleanup
      window.removeEventListener("beforeunload", handleBeforeUnload, true);
      window.removeEventListener("mousedown", handleMouseDown, true);
      window.removeEventListener("click", handleAnchorClick, true);
    };
  }, [handleAnchorClick, handleBeforeUnload, handleMouseDown]);

  return { setShowAlert };
};

export default useReloadConfirmations;

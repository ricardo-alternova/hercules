/**
 * Copyright (c) 2026 the Hercules contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 */

import { useEffect } from "react";
import { useBlocker } from "react-router";
import { useTranslation } from "@plane/i18n";
import { askToLeave } from "@/hooks/use-reload-confirmation";
import {
  confirmLeave,
  hasUnsaved,
  hasUnsavedOnScreen,
  onlyDraftsUnsaved,
  setLeaveConfirmation,
} from "@/lib/unsaved-work";

/**
 * On a private screen: Back, a peek close and sign-out ask before they take away text the server does not have, and
 * closing or reloading the tab asks while any text, on this screen or still retrying from an earlier one, is unsaved.
 */
export function LeaveGuard() {
  const { t } = useTranslation();
  useEffect(() => {
    setLeaveConfirmation((signOut) =>
      askToLeave(
        t(
          signOut
            ? "common.confirm.unsaved-and-sign-out"
            : onlyDraftsUnsaved()
              ? "common.confirm.discard-comment-and-leave"
              : "common.confirm.unsaved-and-leave"
        )
      )
    );
    return () => setLeaveConfirmation(undefined);
  }, [t]);
  useEffect(() => {
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      if (!hasUnsaved()) return;
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, []);
  const blocker = useBlocker(({ historyAction }) => historyAction === "POP" && hasUnsavedOnScreen());
  useEffect(() => {
    if (blocker.state !== "blocked") return;
    if (confirmLeave()) blocker.proceed();
    else blocker.reset();
  }, [blocker]);
  return null;
}

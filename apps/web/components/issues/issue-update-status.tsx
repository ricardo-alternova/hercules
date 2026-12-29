/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import React, { useRef, useState, useSyncExternalStore } from "react";
import { observer } from "mobx-react";
import { useTranslation } from "@plane/i18n";
import { Badge } from "@makeplane/propel/components/badge";
import { Icon } from "@makeplane/propel/components/icon";
import { Tooltip } from "@makeplane/propel/components/tooltip";
import { CloudOffOutline, RefreshOutline } from "@makeplane/propel/icons";
// types
import type { TNameDescriptionLoader } from "@plane/types";
import { isUpdatePending, subscribeUnsaved } from "@/lib/unsaved-work";

type Props = {
  isSubmitting: TNameDescriptionLoader;
};

export const NameDescriptionUpdateStatus = observer(function NameDescriptionUpdateStatus(props: Props) {
  const { isSubmitting } = props;
  const { t } = useTranslation();
  const [explanationOpen, setExplanationOpen] = useState(false);
  // A tap is followed by emulated mouse events whose leave would close the explanation at once.
  const tapped = useRef(false);
  const updatePending = useSyncExternalStore(subscribeUnsaved, isUpdatePending, () => false);

  // Text the server does not have yet: stays until a save succeeds.
  if (isSubmitting === "unsaved") {
    const explanation = updatePending
      ? `${t("issue.description-status.unsaved-tooltip")} ${t("issue.description-status.update-pending")}`
      : t("issue.description-status.unsaved-tooltip");
    return (
      <span className="animate-quickFadeIn flex shrink-0" role="status">
        {/* Focus, hover or a tap shows the explanation; screen readers get it with the status. */}
        <Tooltip
          label={explanation}
          layout="stacked"
          open={explanationOpen}
          onOpenChange={(open, { reason }) => {
            if (!open && tapped.current && reason === "trigger-hover") return;
            setExplanationOpen(open);
          }}
        >
          {/* After the press settles: the tooltip closes itself on a press of its trigger. */}
          <button
            type="button"
            className="flex rounded-sm"
            onPointerDown={(event) => {
              tapped.current = event.pointerType !== "mouse";
            }}
            onClick={() => setTimeout(() => setExplanationOpen(true))}
          >
            <Badge
              variant="warning"
              size="sm"
              startIcon={<Icon icon={CloudOffOutline} size="md" />}
              label={t("issue.description-status.unsaved")}
            />
          </button>
        </Tooltip>
        <span className="sr-only">{explanation}</span>
      </span>
    );
  }

  return (
    <>
      <div
        className={`flex items-center gap-x-2 transition-all duration-300 ${
          isSubmitting === "saved" ? "fade-out" : "fade-in"
        }`}
      >
        {isSubmitting !== "submitted" && isSubmitting !== "saved" && (
          <RefreshOutline className="size-3.5 animate-spin text-tertiary" />
        )}
        <span className="text-body-xs-regular text-tertiary">
          {isSubmitting === "submitting" ? t("issue.description-status.saving") : t("issue.description-status.saved")}
        </span>
      </div>
    </>
  );
});

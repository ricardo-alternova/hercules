/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import React from "react";
import { observer } from "mobx-react";
import { useTranslation } from "@plane/i18n";
import { Badge } from "@makeplane/propel/components/badge";
import { Icon } from "@makeplane/propel/components/icon";
import { Tooltip } from "@makeplane/propel/components/tooltip";
import { CloudOffOutline, RefreshOutline } from "@makeplane/propel/icons";
// types
import type { TNameDescriptionLoader } from "@plane/types";

type Props = {
  isSubmitting: TNameDescriptionLoader;
};

export const NameDescriptionUpdateStatus = observer(function NameDescriptionUpdateStatus(props: Props) {
  const { isSubmitting } = props;
  const { t } = useTranslation();

  // Text the server does not have yet: stays until a save succeeds.
  if (isSubmitting === "unsaved")
    return (
      <Tooltip label={t("issue.description-status.unsaved-tooltip")} layout="stacked">
        <span className="animate-quickFadeIn" role="status">
          <Badge
            variant="warning"
            size="sm"
            startIcon={<Icon icon={CloudOffOutline} size="md" />}
            label={t("issue.description-status.unsaved")}
          />
        </span>
      </Tooltip>
    );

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

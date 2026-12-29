/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState, useRef, useEffect, useCallback } from "react";
import { observer } from "mobx-react";

import { LinkOutline, ShareOutline, TickOutline } from "@makeplane/propel/icons";
import { useTranslation } from "@plane/i18n";
// plane imports
import { Tooltip } from "@makeplane/propel/components/tooltip";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { Icon } from "@makeplane/propel/components/icon";
// hooks
import { canShareLink, shareLink } from "@/helpers/device.helper";
import { usePageOperations } from "@/hooks/use-page-operations";
// store
import type { TPageInstance } from "@/store/pages/base-page";

type Props = {
  page: TPageInstance;
};

export const PageCopyLinkControl = observer(function PageCopyLinkControl({ page }: Props) {
  const [isCopied, setIsCopied] = useState(false);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // page operations
  const { pageOperations } = usePageOperations({
    page,
  });

  // Cleanup timer on unmount
  useEffect(
    () => () => {
      if (timerRef.current) {
        clearTimeout(timerRef.current);
      }
    },
    []
  );

  const handleCopy = useCallback(() => {
    pageOperations.copyLink();
    setIsCopied(true);

    // Clear previous timer if it exists
    if (timerRef.current) {
      clearTimeout(timerRef.current);
    }

    // Set new timer
    timerRef.current = setTimeout(() => {
      setIsCopied(false);
      timerRef.current = null;
    }, 1000);
  }, [pageOperations]);

  const { t } = useTranslation();
  if (canShareLink())
    return (
      <IconButton
        variant="ghost"
        size="md"
        icon={<Icon icon={ShareOutline} />}
        onClick={() => void shareLink(page.name ?? "", page.getRedirectionLink(), handleCopy, t)}
        aria-label={t("common.actions.share")}
      />
    );

  return (
    <Tooltip label={isCopied ? t("common.copy-link.copied") : t("common.actions.copy_link")} side="bottom">
      <IconButton
        variant="ghost"
        size="md"
        icon={isCopied ? <Icon icon={<TickOutline className="text-success-primary" />} /> : <Icon icon={LinkOutline} />}
        onClick={handleCopy}
        aria-label={isCopied ? t("common.copy-link.copied") : t("common.actions.copy_link")}
      />
    </Tooltip>
  );
});

/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useRef } from "react";
import { observer } from "mobx-react";
// ui
import { IconButton } from "@makeplane/propel/components/icon-button";
import { CloseOutline, RefreshOutline } from "@makeplane/propel/icons";
import { CircularProgress } from "@makeplane/propel/components/circular-progress";
import { useTranslation } from "@plane/i18n";
import { Tooltip } from "@makeplane/propel/components/tooltip";
// components
import { getFileExtension } from "@plane/utils";
import { getFileIcon } from "@/components/icons";
// helpers
// hooks
import { usePlatformOS } from "@/hooks/use-platform-os";
// types
import type { TAttachmentUploadStatus } from "@/store/issue/issue-details/attachment.store";

type Props = {
  uploadStatus: TAttachmentUploadStatus;
};

// After a failed upload's row goes away: the next control in the list, else the Attachments add button.
const focusAfterRemoval = (row: HTMLElement) => {
  const following = [
    ...(row.parentElement?.querySelectorAll<HTMLElement>("button:not(:disabled), a[href]") ?? []),
  ].find(
    (control) => !row.contains(control) && row.compareDocumentPosition(control) & Node.DOCUMENT_POSITION_FOLLOWING
  );
  return () => {
    if (row.isConnected) return;
    (following?.isConnected ? following : document.querySelector<HTMLElement>("[data-attachments-add]"))?.focus();
  };
};

export const IssueAttachmentsUploadItem = observer(function IssueAttachmentsUploadItem(props: Props) {
  // props
  const { uploadStatus } = props;
  // derived values
  const fileName = uploadStatus.name;
  const fileExtension = getFileExtension(uploadStatus.name ?? "");
  const fileIcon = getFileIcon(fileExtension, 18);
  // hooks
  const { isMobile } = usePlatformOS();
  const { t } = useTranslation();
  const rowRef = useRef<HTMLDivElement>(null);

  const remove = async (row: HTMLElement | null) => {
    const restoreFocus = row ? focusAfterRemoval(row) : undefined;
    await uploadStatus.dismiss?.();
    // React removes the row on its next render.
    requestAnimationFrame(() => restoreFocus?.());
  };

  return (
    <div
      ref={rowRef}
      className={`${uploadStatus.failed ? "" : "pointer-events-none "}flex min-h-11 flex-wrap items-center justify-between gap-x-3 bg-surface-2 py-1 pr-2 pl-9`}
    >
      {/* The name keeps at least this width; a narrow row puts the status on its own line. */}
      <div className="flex min-w-0 flex-1 basis-32 items-center gap-3 text-body-xs-regular">
        <div className="flex-shrink-0">{fileIcon}</div>
        <Tooltip label={fileName} layout="stacked" disabled={isMobile}>
          <p className="truncate font-medium text-secondary">{fileName}</p>
        </Tooltip>
      </div>
      {uploadStatus.failed ? (
        <div className="ml-auto flex min-w-0 flex-wrap items-center justify-end gap-1" role="status">
          <span className="min-w-0 text-body-xs-medium text-danger-primary">
            {uploadStatus.removeFailed
              ? t("issue.attachment-upload.remove-failed")
              : t("issue.attachment-upload.failed")}
          </span>
          {/* Icon buttons leave the file name room on a phone. */}
          {!uploadStatus.removeFailed && (
            <IconButton
              variant="ghost"
              size="sm"
              aria-label={t("issue.attachment-upload.retry")}
              icon={<RefreshOutline className="size-4" />}
              onClick={() => void uploadStatus.retry?.()}
            />
          )}
          <IconButton
            variant="ghost"
            size="sm"
            aria-label={uploadStatus.removeFailed ? t("common.actions.dismiss") : t("issue.attachment-upload.remove")}
            icon={<CloseOutline className="size-4" />}
            onClick={() => void remove(rowRef.current)}
          />
        </div>
      ) : (
        <div className="flex flex-shrink-0 items-center gap-2">
          <span className="flex-shrink-0">
            <CircularProgress
              value={uploadStatus.progress}
              size="md"
              variant="brand"
              aria-label={t("issue.attachment-upload.progress-label")}
            />
          </span>
          <div className="flex-shrink-0 text-body-xs-medium">
            {t("issue.attachment-upload.progress", { progress: uploadStatus.progress })}
          </div>
        </div>
      )}
    </div>
  );
});

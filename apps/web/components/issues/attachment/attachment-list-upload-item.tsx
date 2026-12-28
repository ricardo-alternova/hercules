/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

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

  return (
    <div
      className={`${uploadStatus.failed ? "" : "pointer-events-none "}flex h-11 items-center justify-between gap-3 bg-surface-2 pr-2 pl-9`}
    >
      <div className="flex items-center gap-3 truncate text-body-xs-regular">
        <div className="flex-shrink-0">{fileIcon}</div>
        <Tooltip label={fileName} layout="stacked" disabled={isMobile}>
          <p className="truncate font-medium text-secondary">{fileName}</p>
        </Tooltip>
      </div>
      {uploadStatus.failed ? (
        <div className="flex flex-shrink-0 items-center gap-1" role="status">
          <span className="text-body-xs-medium text-danger-primary">{t("issue.attachment-upload.failed")}</span>
          {/* Icon buttons leave the file name room on a phone. */}
          <IconButton
            variant="ghost"
            size="sm"
            aria-label={t("issue.attachment-upload.retry")}
            icon={<RefreshOutline className="size-4" />}
            onClick={() => void uploadStatus.retry?.()}
          />
          <IconButton
            variant="ghost"
            size="sm"
            aria-label={t("issue.attachment-upload.remove")}
            icon={<CloseOutline className="size-4" />}
            onClick={() => void uploadStatus.dismiss?.()}
          />
        </div>
      ) : (
        <div className="flex flex-shrink-0 items-center gap-2">
          <span className="flex-shrink-0">
            <CircularProgress value={uploadStatus.progress} size="md" variant="brand" aria-label="Upload progress" />
          </span>
          <div className="flex-shrink-0 text-body-xs-medium">{uploadStatus.progress}% done</div>
        </div>
      )}
    </div>
  );
});

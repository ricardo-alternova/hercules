/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { observer } from "mobx-react";

import { useTranslation } from "@plane/i18n";
import { DeleteOutline, MoreHorizontalOutline } from "@makeplane/propel/icons";
import { Tooltip } from "@makeplane/propel/components/tooltip";
import type { TIssueServiceType } from "@plane/types";
import { EIssueServiceType } from "@plane/types";
// ui
import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { Menu, MenuContent, MenuItem, MenuTrigger } from "@makeplane/propel/components/menu";
import { convertBytesToSize, getFileExtension, getFileURL, renderFormattedDate } from "@plane/utils";
// components
//
import { ButtonAvatars } from "@/components/dropdowns/member/avatar";
import { getFileIcon } from "@/components/icons";
// helpers
// hooks
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
import { useMember } from "@/hooks/store/use-member";
import { usePlatformOS } from "@/hooks/use-platform-os";
// local imports
import { IssueAttachmentPreviewDialog } from "./attachment-preview-dialog";

type TIssueAttachmentsListItem = {
  attachmentId: string;
  disabled?: boolean;
  issueServiceType?: TIssueServiceType;
};

export const IssueAttachmentsListItem = observer(function IssueAttachmentsListItem(props: TIssueAttachmentsListItem) {
  const { t } = useTranslation();
  // props
  const { attachmentId, disabled, issueServiceType = EIssueServiceType.ISSUES } = props;
  // store hooks
  const { getUserDetails } = useMember();
  const {
    attachment: { getAttachmentById },
    toggleDeleteAttachmentModal,
  } = useIssueDetail(issueServiceType);
  // derived values
  const attachment = attachmentId ? getAttachmentById(attachmentId) : undefined;
  const fileName = attachment?.attributes.name ?? "";
  const fileExtension = getFileExtension(fileName);
  const fileIcon = getFileIcon(fileExtension, 18);
  const fileURL = getFileURL(attachment?.asset_url ?? "");
  // hooks
  const { isMobile } = usePlatformOS();
  const [isPreviewOpen, setIsPreviewOpen] = useState(false);

  if (!attachment) return <></>;

  return (
    <>
      <div className="group flex h-11 items-center justify-between gap-3 pr-2 pl-3 hover:bg-surface-2">
        {/* the name opens the preview; the uploader and the menu sit beside it, not inside it */}
        <button
          type="button"
          onClick={() => setIsPreviewOpen(true)}
          className="flex h-full min-w-0 flex-1 items-center gap-3 truncate rounded-sm text-left text-body-xs-regular outline-none focus-visible:ring-2 focus-visible:ring-accent-strong focus-visible:ring-inset"
        >
          <div className="flex items-center gap-3">{fileIcon}</div>
          <Tooltip label={fileName} layout="stacked" disabled={isMobile}>
            <p className="truncate font-medium text-secondary">{fileName}</p>
          </Tooltip>
          <span className="flex size-1.5 rounded-full bg-layer-1" />
          <span className="shrink-0 text-placeholder">{convertBytesToSize(attachment.attributes.size)}</span>
        </button>

        <div className="flex items-center gap-3">
          {attachment?.created_by && (
            <>
              <Tooltip
                label={`${
                  getUserDetails(attachment?.created_by)?.display_name ?? ""
                } uploaded on ${renderFormattedDate(attachment.updated_at)}`}
                layout="stacked"
                disabled={isMobile}
              >
                <div className="flex items-center justify-center">
                  <ButtonAvatars showTooltip userIds={attachment?.created_by} />
                </div>
              </Tooltip>
            </>
          )}

          <Menu>
            {/* Icon-only trigger, so it needs an explicit accessible name. */}
            <MenuTrigger
              render={
                <IconButton
                  variant="ghost"
                  size="sm"
                  disabled={disabled}
                  aria-label={t("aria_labels.common.more_actions")}
                  icon={<Icon icon={MoreHorizontalOutline} />}
                />
              }
            />
            <MenuContent side="bottom" align="end">
              <MenuItem
                icon={<Icon icon={DeleteOutline} />}
                label={t("common.actions.delete")}
                onClick={() => {
                  toggleDeleteAttachmentModal(attachmentId);
                }}
              />
            </MenuContent>
          </Menu>
        </div>
      </div>
      <IssueAttachmentPreviewDialog
        fileName={fileName}
        fileExtension={fileExtension ?? ""}
        fileSize={attachment.attributes.size}
        fileURL={fileURL ?? ""}
        isOpen={isPreviewOpen}
        onClose={() => setIsPreviewOpen(false)}
      />
    </>
  );
});

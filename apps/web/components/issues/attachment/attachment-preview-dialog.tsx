/**
 * Copyright (c) 2026 the Hercules contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useRef } from "react";
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import {
  Dialog,
  DialogActions,
  DialogBody,
  DialogContent,
  DialogHeader,
  DialogHeading,
  DialogMain,
  DialogTitle,
} from "@makeplane/propel/components/dialog";
import { convertBytesToSize } from "@plane/utils";

// the image types the server treats as inline-safe (INLINE_SAFE_MIME_TYPES); everything else is download-only
const PREVIEWABLE = new Set(["jpeg", "jpg", "png", "gif", "webp"]);

type Props = {
  fileName: string;
  fileExtension: string;
  fileSize: number;
  fileURL: string;
  isOpen: boolean;
  onClose: () => void;
};

/** Opens an attachment inside the app: images are shown, other files offer Download. Replaces the blank new tab. */
export function IssueAttachmentPreviewDialog(props: Props) {
  const { fileName, fileExtension, fileSize, fileURL, isOpen, onClose } = props;
  const { t } = useTranslation();
  const closeLabel = t("close"); // nosemgrep: typescript.react.portability.i18next.i18next-key-format
  const canPreview = PREVIEWABLE.has(fileExtension.toLowerCase());
  // the second click of a double click lands on the new backdrop: an outside press right after opening does not close
  const openedAt = useRef(0);
  useEffect(() => {
    if (isOpen) openedAt.current = Date.now();
  }, [isOpen]);

  return (
    <Dialog
      open={isOpen}
      onOpenChange={(open, details) => {
        if (open || (details?.reason === "outside-press" && Date.now() - openedAt.current < 400)) return;
        onClose();
      }}
    >
      <DialogContent size="lg">
        <DialogMain>
          <DialogHeader>
            <DialogHeading>
              <DialogTitle>{fileName}</DialogTitle>
            </DialogHeading>
          </DialogHeader>
          <DialogBody>
            {canPreview ? (
              <img
                src={fileURL}
                alt={t("attachment.preview.title", { name: fileName })}
                className="mx-auto max-h-[50dvh] w-auto max-w-full rounded-md object-contain"
              />
            ) : (
              <p className="text-body-sm-regular text-secondary">{t("attachment.preview.unavailable")}</p>
            )}
            <p className="mt-3 text-caption-sm-regular text-tertiary">{convertBytesToSize(fileSize)}</p>
          </DialogBody>
        </DialogMain>
        <DialogActions>
          <Button variant="secondary" size="lg" stretch="auto" label={closeLabel} onClick={onClose} />
          <Button
            variant="primary"
            size="lg"
            stretch="auto"
            label={t("attachment.preview.download")}
            nativeButton={false}
            render={<a href={fileURL} download={fileName} aria-label={t("attachment.preview.download")} />}
          />
        </DialogActions>
      </DialogContent>
    </Dialog>
  );
}

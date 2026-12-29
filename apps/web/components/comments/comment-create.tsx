/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { observer } from "mobx-react";
import { useForm, Controller } from "react-hook-form";
import { v4 as uuidv4 } from "uuid";
// plane imports
import { CommentBox } from "@plane/blocks/comment-box";
import { setToast } from "@plane/blocks/toast";
import type { EditorRefApi } from "@plane/editor";
import { useTranslation } from "@plane/i18n";
import type { TIssueComment, TCommentsOperations } from "@plane/types";
import { isCommentEmpty } from "@plane/utils";
// components
import { LiteTextEditor } from "@/components/editor/lite-text";
import { IssueCommentToolbar } from "@/components/editor/lite-text/toolbar";
// hooks
import { useWorkspace } from "@/hooks/store/use-workspace";
import useReloadConfirmations from "@/hooks/use-reload-confirmation";
import { isSameAccount } from "@/lib/session";
import { clearUnsaved, isUpdatePending, onlyDraftsUnsaved, subscribeUnsaved, setUnsaved } from "@/lib/unsaved-work";
// services
import { FileService } from "@/services/file.service";

type TCommentCreate = {
  entityId: string;
  workspaceSlug: string;
  activityOperations: TCommentsOperations;
  projectId?: string;
  onSubmitCallback?: (elementId: string) => void;
};

// services
const fileService = new FileService();
// The update-pending notice is shown once per tab.
let updateAnnounced = false;

export const CommentCreate = observer(function CommentCreate(props: TCommentCreate) {
  const { workspaceSlug, entityId, activityOperations, projectId, onSubmitCallback } = props;
  // translation
  const { t } = useTranslation();
  // states
  const [uploadedAssetIds, setUploadedAssetIds] = useState<string[]>([]);
  const [isEditorReady, setIsEditorReady] = useState(false);
  // refs
  const editorRef = useRef<EditorRefApi>(null);
  // store hooks
  const workspaceStore = useWorkspace();
  // derived values
  const workspaceId = workspaceStore.getWorkspaceBySlug(workspaceSlug)?.id as string;
  // form info
  const {
    handleSubmit,
    control,
    watch,
    formState: { isSubmitting },
    reset,
  } = useForm<Partial<TIssueComment>>({
    defaultValues: {
      comment_html: "<p></p>",
    },
  });

  const idempotency = useRef<{ html: string | undefined; key: string }>(undefined);

  const onSubmit = async (formData: Partial<TIssueComment>) => {
    try {
      // A comment that failed to post is sent again only under the account that typed it.
      if (idempotency.current && !(await isSameAccount())) return;
      if (!idempotency.current || formData.comment_html !== idempotency.current.html) {
        idempotency.current = { html: formData.comment_html, key: uuidv4() };
      }
      const comment = await activityOperations.createComment({ ...formData, idempotency_key: idempotency.current.key });
      // Not posted (the operation showed why): the text stays in the box for another try.
      if (!comment?.id) return;
      onSubmitCallback?.(comment.id);
      if (uploadedAssetIds.length > 0) {
        if (projectId) {
          await fileService.updateBulkProjectAssetsUploadStatus(workspaceSlug, projectId.toString(), entityId, {
            asset_ids: uploadedAssetIds,
          });
        } else {
          await fileService.updateBulkWorkspaceAssetsUploadStatus(workspaceSlug, entityId, {
            asset_ids: uploadedAssetIds,
          });
        }
        setUploadedAssetIds([]);
      }
      idempotency.current = undefined;
      reset({
        comment_html: "<p></p>",
      });
      editorRef.current?.clearEditor();
    } catch (error) {
      console.error(error);
    }
  };

  const commentHTML = watch("comment_html");
  const isEmpty = isCommentEmpty(commentHTML ?? undefined);
  // An unsent comment asks before an in-place link, Back or a reload takes the page away.
  useReloadConfirmations(!isEmpty, t("common.confirm.discard-comment-and-leave"), true);
  // An unsent comment holds a reload for a new version back, and counts as lost text at sign-out.
  useEffect(() => {
    const owner = `comment:${entityId}`;
    if (isEmpty) clearUnsaved(owner);
    else setUnsaved(owner);
    return () => clearUnsaved(owner);
  }, [entityId, isEmpty]);
  // A new version waits for this comment: say so once, since no Unsaved badge carries it.
  const updatePending = useSyncExternalStore(subscribeUnsaved, isUpdatePending, () => false);
  useEffect(() => {
    if (!updatePending || isEmpty || !onlyDraftsUnsaved() || updateAnnounced) return;
    updateAnnounced = true;
    setToast({ type: "info", title: t("issue.description-status.update-pending") });
  }, [updatePending, isEmpty, t]);
  const canSubmit = !isEmpty && isEditorReady && !!editorRef.current?.isEditorReadyToDiscard();

  return (
    <div
      data-keyboard-anchor=""
      role="group"
      className="sticky bottom-0 z-[4] bg-surface-1 sm:static"
      onKeyDown={(e) => {
        if (
          e.key === "Enter" &&
          !e.shiftKey &&
          !e.ctrlKey &&
          !e.metaKey &&
          !isEmpty &&
          !isSubmitting &&
          editorRef.current?.isEditorReadyToDiscard()
        )
          handleSubmit(onSubmit)(e);
      }}
    >
      <Controller
        name="comment_html"
        control={control}
        render={({ field: { value, onChange } }) => (
          <CommentBox
            submitLabel={t("common.comment")}
            onSubmit={() => void handleSubmit(onSubmit)()}
            canSubmit={canSubmit}
            isSubmitting={isSubmitting}
            toolbar={
              <IssueCommentToolbar
                executeCommand={(item) => {
                  // TODO: update this while toolbar homogenization
                  // @ts-expect-error type mismatch here
                  editorRef.current?.executeMenuItemCommand({
                    itemKey: item.itemKey,
                    ...item.extraProps,
                  });
                }}
                handleSubmit={(e) => void handleSubmit(onSubmit)(e)}
                isCommentEmpty={isEmpty}
                isSubmitting={isSubmitting}
                showSubmitButton={false}
                editorRef={isEditorReady ? editorRef.current : null}
              />
            }
            editor={
              <LiteTextEditor
                editable
                workspaceId={workspaceId}
                id={"add_comment_" + entityId}
                value={"<p></p>"}
                workspaceSlug={workspaceSlug}
                projectId={projectId}
                onEnterKeyPress={(e) => {
                  if (!isEmpty && !isSubmitting) {
                    handleSubmit(onSubmit)(e);
                  }
                }}
                ref={editorRef}
                handleEditorReady={setIsEditorReady}
                initialValue={value ?? "<p></p>"}
                containerClassName="min-h-min max-h-[200px] overflow-y-auto overscroll-contain"
                onChange={(comment_json, comment_html) => onChange(comment_html)}
                isSubmitting={isSubmitting}
                uploadFile={async (blockId, file) => {
                  const { asset_id } = await activityOperations.uploadCommentAsset(blockId, file);
                  setUploadedAssetIds((prev) => [...prev, asset_id]);
                  return asset_id;
                }}
                duplicateFile={async (assetId: string) => {
                  const { asset_id } = await activityOperations.duplicateCommentAsset(assetId);
                  setUploadedAssetIds((prev) => [...prev, asset_id]);
                  return asset_id;
                }}
                variant="none"
                parentClassName="w-full rounded-none border-0 p-0"
                displayConfig={{
                  fontSize: "small-font",
                }}
              />
            }
          />
        )}
      />
    </div>
  );
});

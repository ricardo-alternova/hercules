/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback, useEffect, useId, useMemo, useState, useRef } from "react";
import { debounce } from "lodash-es";
import { observer } from "mobx-react";
import { Controller, useForm } from "react-hook-form";
// plane imports
import type { EditorRefApi, TExtensions } from "@plane/editor";
import { useTranslation } from "@plane/i18n";
import type { EFileAssetType, TNameDescriptionLoader } from "@plane/types";
import { getDescriptionPlaceholderI18n } from "@plane/utils";
// components
import { RichTextEditor } from "@/components/editor/rich-text";
// hooks
import { useEditorAsset } from "@/hooks/store/use-editor-asset";
import { useWorkspace } from "@/hooks/store/use-workspace";
import { isSameAccount, isSessionExpired, subscribeSession } from "@/lib/session";
import { clearUnsaved, detachUnsaved, isUnsaved, setUnsaved } from "@/lib/unsaved-work";
// plane web services
import { WorkspaceService } from "@/services/workspace.service";
// local imports
import { DescriptionInputLoader } from "./loader";
// services init
const workspaceService = new WorkspaceService();
// How often unsaved text is sent again while the tab is open and online.
const RETRY_MS = 30_000;

type TFormData = {
  id: string;
  description_html: string;
  description_json?: object;
  isMigrationUpdate: boolean;
};

type Props = {
  /**
   * @description Container class name, this will be used to add custom styles to the editor container
   */
  containerClassName?: string;
  /**
   * @description Disabled, this will be used to disable the editor
   */
  disabled?: boolean;
  /**
   * @description Disabled extensions, this will be used to disable the extensions in the editor
   */
  disabledExtensions?: TExtensions[];
  /**
   * @description Editor ref, this will be used to imperatively attach editor related helper functions
   */
  editorRef?: React.RefObject<EditorRefApi | null>;
  /**
   * @description Entity ID, this will be used for file uploads and as the unique identifier for the entity
   */
  entityId: string;
  /**
   * @description File asset type, this will be used to upload the file to the editor
   */
  fileAssetType: EFileAssetType;
  /**
   * @description Initial value, pass the actual description to initialize the editor
   */
  initialValue: string | undefined;
  /**
   * @description Key, to ensure the editor is re-rendered when the key changes
   */
  key: string;
  /**
   * @description Submit handler, the actual function which will be called when the form is submitted
   */
  onSubmit: (
    value: {
      description_html: string;
      description_json: object | undefined;
    },
    isMigrationUpdate?: boolean
  ) => Promise<void>;
  /**
   * @description Placeholder, if not provided, the placeholder will be the default placeholder
   */
  placeholder?: string | ((isFocused: boolean, value: string) => string);
  /**
   * @description projectId, if not provided, the entity will be considered as a workspace entity
   */
  projectId?: string;
  /**
   * @description Set is submitting, use it to set the loading state of the form
   */
  setIsSubmitting: (initialValue: TNameDescriptionLoader) => void;
  /**
   * @description SWR description, use it only if you want to sync changes in realtime(pseudo realtime)
   */
  swrDescription?: string | null | undefined;
  /**
   * @description Workspace slug, this will be used to get the workspace details
   */
  workspaceSlug: string;
  /**
   * @description Issue sequence id, this will be used to get the issue sequence id
   */
  issueSequenceId?: number;
};

/**
 * @description DescriptionInput component for rich text editor with autosave functionality using debounce
 * The component also makes an API call to save the description on unmount
 */
export const DescriptionInput = observer(function DescriptionInput(props: Props) {
  const {
    containerClassName,
    disabled,
    disabledExtensions,
    editorRef,
    entityId,
    fileAssetType,
    initialValue,
    issueSequenceId,
    onSubmit,
    placeholder,
    projectId,
    setIsSubmitting,
    swrDescription,
    workspaceSlug,
  } = props;
  // states
  const [localDescription, setLocalDescription] = useState<TFormData>({
    id: entityId,
    description_html: initialValue?.trim() ?? "",
    isMigrationUpdate: false,
  });
  // ref to track if there are unsaved changes
  const hasUnsavedChanges = useRef(false);
  const owner = useId();
  const revision = useRef(0);
  const saving = useRef<Promise<void> | undefined>(undefined);
  // Set after a failed save: the text is sent again only under the account that typed it.
  const failed = useRef(false);
  const retryTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const saveNowRef = useRef<() => Promise<void>>(() => Promise.resolve());
  const mounted = useRef(false);
  // The values when the editor went away with text the server does not have: it keeps trying to store them.
  const snapshot = useRef<TFormData | undefined>(undefined);
  // ref to track last saved content (to skip onChange when content hasn't actually changed)
  const lastSavedContent = useRef(initialValue?.trim() === "" ? "<p></p>" : (initialValue ?? "<p></p>"));
  // store hooks
  const { getWorkspaceBySlug } = useWorkspace();
  const { uploadEditorAsset, duplicateEditorAsset } = useEditorAsset();
  // derived values
  const workspaceDetails = getWorkspaceBySlug(workspaceSlug);
  // translation
  const { t } = useTranslation();
  // form info
  const { reset, control, setValue, getValues } = useForm<TFormData>({
    defaultValues: {
      id: entityId,
      description_html: initialValue?.trim() ?? "",
      isMigrationUpdate: false,
    },
  });

  // submit handler
  const handleDescriptionFormSubmit = useCallback(
    async (formData: TFormData) => {
      await onSubmit(
        {
          description_html: formData.description_html,
          description_json: formData.description_json,
        },
        formData.isMigrationUpdate
      );
      // Update lastSavedContent after successful save
      lastSavedContent.current = formData.description_html;
    },
    [onSubmit]
  );

  // reset form values
  useEffect(() => {
    if (!entityId) return;
    // Text the server does not have yet wins over a newer copy from the store (a failed save's rollback,
    // a revalidation on focus or reconnect); the next successful save replaces the server's copy.
    if (hasUnsavedChanges.current) return;
    const normalizedValue = initialValue?.trim() === "" ? "<p></p>" : (initialValue ?? "<p></p>");
    // Update last saved content when entity/initialValue changes
    lastSavedContent.current = normalizedValue;
    reset({
      id: entityId,
      description_html: normalizedValue,
      isMigrationUpdate: false,
    });
    setLocalDescription({
      id: entityId,
      description_html: normalizedValue,
      isMigrationUpdate: false,
    });
    // Reset unsaved changes flag when form is reset
    hasUnsavedChanges.current = false;
  }, [entityId, initialValue, reset]);

  // The latest handler without recreating the debounce on every render.
  const statusRef = useRef(setIsSubmitting);
  statusRef.current = setIsSubmitting;
  const submitRef = useRef(handleDescriptionFormSubmit);
  submitRef.current = handleDescriptionFormSubmit;

  const saveNow = useCallback(async () => {
    if (!hasUnsavedChanges.current || isSessionExpired()) return;
    saving.current ??= (async () => {
      if (failed.current && !(await isSameAccount())) return;
      statusRef.current("submitting");
      try {
        // Serialize saves so an older request cannot overwrite the latest edit.
        let savedRevision;
        do {
          savedRevision = revision.current;
          // The services can reject without an error value, which handleSubmit would drop.
          // oxlint-disable-next-line no-await-in-loop -- newer edits must follow the in-flight save.
          await submitRef.current(snapshot.current ?? getValues());
        } while (savedRevision !== revision.current && !isSessionExpired());
        if (savedRevision !== revision.current) {
          statusRef.current("unsaved");
          return;
        }
        hasUnsavedChanges.current = false;
        failed.current = false;
        clearTimeout(retryTimer.current);
        clearUnsaved(owner);
        statusRef.current("submitted");
      } catch {
        failed.current = true;
        statusRef.current("unsaved");
        // Keep trying while the tab is open; going online or coming back to the tab tries at once.
        clearTimeout(retryTimer.current);
        if (mounted.current)
          retryTimer.current = setTimeout(() => {
            if (navigator.onLine) void saveNowRef.current();
          }, RETRY_MS);
      }
    })().finally(() => {
      saving.current = undefined;
    });
    return saving.current;
  }, [owner, getValues]);
  saveNowRef.current = saveNow;
  const debouncedFormSave = useMemo(() => debounce(saveNow, 1500), [saveNow]);

  useEffect(() => {
    mounted.current = true;
    const retryWhenVisible = () => {
      if (document.visibilityState === "visible") void saveNow();
    };
    window.addEventListener("online", saveNow);
    document.addEventListener("visibilitychange", retryWhenVisible);
    const unsubscribe = subscribeSession((expired) => {
      if (!expired) void saveNow();
    });
    return () => {
      unsubscribe();
      window.removeEventListener("online", saveNow);
      document.removeEventListener("visibilitychange", retryWhenVisible);
      debouncedFormSave.cancel();
      mounted.current = false;
      clearTimeout(retryTimer.current);
      if (!hasUnsavedChanges.current) {
        clearUnsaved(owner);
        return;
      }
      // The screen went away (peek closed, Back, an update reload): the text stays registered and retrying until
      // it is stored or the tab signs out, without touching the next screen's status.
      snapshot.current = getValues();
      statusRef.current = () => {};
      detachUnsaved(owner);
      const retry = () => {
        if (isUnsaved(owner) && navigator.onLine) void saveNow();
      };
      const timer = setInterval(() => {
        if (isUnsaved(owner)) retry();
        else {
          clearInterval(timer);
          window.removeEventListener("online", retry);
        }
      }, RETRY_MS);
      window.addEventListener("online", retry);
      void saveNow();
    };
  }, [debouncedFormSave, getValues, owner, saveNow]);

  if (!workspaceDetails) return null;

  if (!localDescription.description_html) return <DescriptionInputLoader />;

  return (
    <Controller
      name="description_html"
      control={control}
      render={({ field: { onChange } }) => (
        <RichTextEditor
          key={entityId}
          editable={!disabled}
          ref={editorRef}
          id={entityId}
          issueSequenceId={issueSequenceId}
          disabledExtensions={disabledExtensions}
          initialValue={localDescription.description_html ?? "<p></p>"}
          value={hasUnsavedChanges.current ? null : (swrDescription ?? null)}
          workspaceSlug={workspaceSlug}
          workspaceId={workspaceDetails.id}
          projectId={projectId}
          dragDropEnabled
          onChange={(description_json, description_html, options) => {
            if (description_html === lastSavedContent.current && !hasUnsavedChanges.current) return;
            setIsSubmitting("submitting");
            onChange(description_html);
            setValue("isMigrationUpdate", !!options?.isMigrationUpdate);
            setValue("description_json", description_json);
            hasUnsavedChanges.current = true;
            revision.current += 1;
            setUnsaved(owner, saveNow);
            debouncedFormSave();
          }}
          placeholder={placeholder ?? ((isFocused, value) => t(getDescriptionPlaceholderI18n(isFocused, value)))}
          searchMentionCallback={async (payload) =>
            await workspaceService.searchEntity(workspaceSlug?.toString() ?? "", {
              ...payload,
              project_id: projectId,
            })
          }
          containerClassName={containerClassName}
          uploadFile={async (blockId, file) => {
            try {
              const { asset_id } = await uploadEditorAsset({
                blockId,
                data: {
                  entity_identifier: entityId,
                  entity_type: fileAssetType,
                },
                file,
                projectId,
                workspaceSlug,
              });
              return asset_id;
            } catch (error) {
              console.log("Error in uploading asset:", error);
              throw new Error("Asset upload failed. Please try again later.", { cause: error });
            }
          }}
          duplicateFile={async (assetId: string) => {
            try {
              const { asset_id } = await duplicateEditorAsset({
                assetId,
                entityType: fileAssetType,
                projectId,
                workspaceSlug,
              });
              return asset_id;
            } catch {
              throw new Error("Asset duplication failed. Please try again later.");
            }
          }}
        />
      )}
    />
  );
});

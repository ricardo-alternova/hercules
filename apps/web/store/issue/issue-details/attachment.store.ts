/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { uniq, pull, set, debounce, update, concat } from "lodash-es";
import { action, computed, makeObservable, observable, runInAction } from "mobx";
import { computedFn } from "mobx-utils";
import { v4 as uuidv4 } from "uuid";
// types
import type { TIssueAttachment, TIssueAttachmentMap, TIssueAttachmentIdMap, TIssueServiceType } from "@plane/types";
// services
import { IssueAttachmentService } from "@/services/issue";
import type { TIssueAttachmentUpload } from "@/services/issue/issue_attachment.service";
import { isSameAccount } from "@/lib/session";
import type { IIssueRootStore } from "../root.store";
import type { IIssueDetail } from "./root.store";

export type TAttachmentUploadStatus = {
  id: string;
  name: string;
  progress: number;
  size: number;
  type: string;
  // Set when an attempt failed.
  failed?: boolean;
  // Set when removing the failed upload failed; dismiss then clears only this row.
  removeFailed?: boolean;
  retry?: () => Promise<unknown>;
  dismiss?: () => Promise<void>;
};

export interface IIssueAttachmentStoreActions {
  // actions
  addAttachments: (issueId: string, attachments: TIssueAttachment[]) => void;
  fetchAttachments: (workspaceSlug: string, projectId: string, issueId: string) => Promise<TIssueAttachment[]>;
  createAttachment: (
    workspaceSlug: string,
    projectId: string,
    issueId: string,
    file: File
  ) => Promise<TIssueAttachment>;
  removeAttachment: (
    workspaceSlug: string,
    projectId: string,
    issueId: string,
    attachmentId: string
  ) => Promise<TIssueAttachment>;
}

export interface IIssueAttachmentStore extends IIssueAttachmentStoreActions {
  // observables
  attachments: TIssueAttachmentIdMap;
  attachmentMap: TIssueAttachmentMap;
  attachmentsUploadStatusMap: Record<string, Record<string, TAttachmentUploadStatus>>;
  // computed
  issueAttachments: string[] | undefined;
  // helper methods
  getAttachmentsUploadStatusByIssueId: (issueId: string) => TAttachmentUploadStatus[] | undefined;
  getAttachmentsByIssueId: (issueId: string) => string[] | undefined;
  getAttachmentById: (attachmentId: string) => TIssueAttachment | undefined;
  getAttachmentsCountByIssueId: (issueId: string) => number;
}

export class IssueAttachmentStore implements IIssueAttachmentStore {
  // observables
  attachments: TIssueAttachmentIdMap = {};
  attachmentMap: TIssueAttachmentMap = {};
  attachmentsUploadStatusMap: Record<string, Record<string, TAttachmentUploadStatus>> = {};
  // root store
  rootIssueStore: IIssueRootStore;
  rootIssueDetailStore: IIssueDetail;
  // services
  issueAttachmentService;

  constructor(rootStore: IIssueRootStore, serviceType: TIssueServiceType) {
    makeObservable(this, {
      // observables
      attachments: observable,
      attachmentMap: observable,
      attachmentsUploadStatusMap: observable,
      // computed
      issueAttachments: computed,
      // actions
      addAttachments: action.bound,
      fetchAttachments: action,
      createAttachment: action,
      removeAttachment: action,
    });
    // root store
    this.rootIssueStore = rootStore;
    this.rootIssueDetailStore = rootStore.issueDetail;
    // services
    this.issueAttachmentService = new IssueAttachmentService(serviceType);
  }

  // computed
  get issueAttachments() {
    const issueId = this.rootIssueDetailStore.peekIssue?.issueId;
    if (!issueId) return undefined;
    return this.attachments[issueId] ?? undefined;
  }

  // helper methods
  getAttachmentsUploadStatusByIssueId = computedFn((issueId: string) => {
    if (!issueId) return undefined;
    const attachmentsUploadStatus = Object.values(this.attachmentsUploadStatusMap[issueId] ?? {});
    return attachmentsUploadStatus ?? undefined;
  });

  getAttachmentsByIssueId = (issueId: string) => {
    if (!issueId) return undefined;
    return this.attachments[issueId] ?? undefined;
  };

  getAttachmentById = (attachmentId: string) => {
    if (!attachmentId) return undefined;
    return this.attachmentMap[attachmentId] ?? undefined;
  };

  getAttachmentsCountByIssueId = (issueId: string) => {
    const attachments = this.getAttachmentsByIssueId(issueId);
    return attachments?.length ?? 0;
  };

  // actions
  addAttachments = (issueId: string, attachments: TIssueAttachment[]) => {
    if (attachments && attachments.length > 0) {
      const newAttachmentIds = attachments.map((attachment) => attachment.id);
      runInAction(() => {
        update(this.attachments, [issueId], (attachmentIds = []) => uniq(concat(attachmentIds, newAttachmentIds)));
        attachments.forEach((attachment) => set(this.attachmentMap, attachment.id, attachment));
      });
    }
  };

  fetchAttachments = async (workspaceSlug: string, projectId: string, issueId: string) => {
    const response = await this.issueAttachmentService.getIssueAttachments(workspaceSlug, projectId, issueId);
    this.addAttachments(issueId, response);
    return response;
  };

  private debouncedUpdateProgress = debounce((issueId: string, tempId: string, progress: number) => {
    runInAction(() => {
      set(this.attachmentsUploadStatusMap, [issueId, tempId, "progress"], progress);
    });
  }, 16);

  createAttachment = async (workspaceSlug: string, projectId: string, issueId: string, file: File) => {
    const tempId = uuidv4();
    // Kept between attempts: a retry reuses the attachment record instead of creating a second one.
    let signedURLResponse: TIssueAttachmentUpload | undefined;
    // Storage refused the signed URL (expired or rejected): the next attempt signs the same record again.
    let resign = false;
    let removing = false;
    const dismiss = async () => {
      const row = this.attachmentsUploadStatusMap[issueId]?.[tempId];
      if (removing || !row?.failed) return;
      removing = true;
      try {
        // After a failed removal, Dismiss clears only what this screen holds.
        if (signedURLResponse && !row.removeFailed) {
          await this.issueAttachmentService.deleteIssueAttachment(
            workspaceSlug,
            projectId,
            issueId,
            signedURLResponse.asset_id
          );
        }
        runInAction(() => {
          delete this.attachmentsUploadStatusMap[issueId][tempId];
          // A list refresh may have loaded the record already (its confirmation was lost).
          if (signedURLResponse) this.forgetAttachment(issueId, signedURLResponse.asset_id);
        });
      } catch (error) {
        console.error("Error removing failed issue attachment:", error);
        runInAction(() => {
          set(this.attachmentsUploadStatusMap, [issueId, tempId, "removeFailed"], true);
        });
      } finally {
        removing = false;
      }
    };
    const attempt = async (): Promise<TIssueAttachment> => {
      runInAction(() => {
        set(this.attachmentsUploadStatusMap, [issueId, tempId], {
          id: tempId,
          name: file.name,
          progress: 0,
          size: file.size,
          type: file.type,
        });
      });
      let uploading = false;
      try {
        if (!signedURLResponse || resign) {
          signedURLResponse = await this.issueAttachmentService.createIssueAttachmentUpload(
            workspaceSlug,
            projectId,
            issueId,
            file,
            signedURLResponse?.asset_id
          );
          resign = false;
        }
        uploading = true;
        const response = await this.issueAttachmentService.finishIssueAttachmentUpload(
          workspaceSlug,
          projectId,
          issueId,
          signedURLResponse,
          file,
          (progressEvent) => {
            const progressPercentage = Math.round((progressEvent.progress ?? 0) * 100);
            this.debouncedUpdateProgress(issueId, tempId, progressPercentage);
          }
        );
        runInAction(() => {
          update(this.attachments, [issueId], (attachmentIds = []) => uniq(concat(attachmentIds, [response.id])));
          set(this.attachmentMap, response.id, response);
          this.rootIssueStore.issues.updateIssue(issueId, {
            attachment_count: this.getAttachmentsCountByIssueId(issueId),
          });
          delete this.attachmentsUploadStatusMap[issueId][tempId];
        });
        return response;
      } catch (error) {
        console.error("Error in uploading issue attachment:", error);
        // Storage answered (an expired or refused signature); an interrupted upload has no answer.
        resign ||= uploading && error !== undefined;
        // The row stays, marked failed, with Retry and Remove.
        this.debouncedUpdateProgress.cancel();
        runInAction(() => {
          set(this.attachmentsUploadStatusMap, [issueId, tempId], {
            ...this.attachmentsUploadStatusMap[issueId][tempId],
            failed: true,
            retry: async () => {
              const row = this.attachmentsUploadStatusMap[issueId]?.[tempId];
              if (removing || !row?.failed || row.removeFailed) return;
              // Never send this upload under an account other than the one that chose the file.
              if (!(await isSameAccount())) return;
              await attempt().catch(() => undefined);
            },
            dismiss,
          });
        });
        throw error;
      }
    };
    return attempt();
  };

  private forgetAttachment = (issueId: string, attachmentId: string) => {
    update(this.attachments, [issueId], (attachmentIds = []) => {
      if (attachmentIds.includes(attachmentId)) pull(attachmentIds, attachmentId);
      return attachmentIds;
    });
    delete this.attachmentMap[attachmentId];
    this.rootIssueStore.issues.updateIssue(issueId, {
      attachment_count: this.getAttachmentsCountByIssueId(issueId),
    });
  };

  removeAttachment = async (workspaceSlug: string, projectId: string, issueId: string, attachmentId: string) => {
    const response = await this.issueAttachmentService.deleteIssueAttachment(
      workspaceSlug,
      projectId,
      issueId,
      attachmentId
    );

    runInAction(() => this.forgetAttachment(issueId, attachmentId));

    return response;
  };
}

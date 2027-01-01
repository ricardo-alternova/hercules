/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useMemo } from "react";
import { observer } from "mobx-react";
import { useTranslation } from "@plane/i18n";
import { setToast } from "@plane/blocks/toast";
import type { TIssue, TIssueServiceType } from "@plane/types";
import { EIssueServiceType } from "@plane/types";
// components
import { LabelSelect } from "@/components/dropdowns/label/label-select";
// hooks
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
import { useLabel } from "@/hooks/store/use-label";

// stable fallback so children aren't re-rendered by a fresh [] identity each render
const EMPTY_LABEL_IDS: string[] = [];

export type TIssueLabel = {
  workspaceSlug: string;
  projectId: string;
  issueId: string;
  disabled: boolean;
  onLabelUpdate?: (labelIds: string[]) => void;
  issueServiceType?: TIssueServiceType;
};

type TLabelOperations = {
  updateIssue: (workspaceSlug: string, projectId: string, issueId: string, data: Partial<TIssue>) => Promise<void>;
};

export const IssueLabel = observer(function IssueLabel(props: TIssueLabel) {
  const {
    workspaceSlug,
    projectId,
    issueId,
    disabled = false,
    onLabelUpdate,
    issueServiceType = EIssueServiceType.ISSUES,
  } = props;
  const { t } = useTranslation();
  // hooks
  const {
    updateIssue,
    issue: { getIssueById },
  } = useIssueDetail(issueServiceType);
  const { fetchProjectLabels } = useLabel();

  const issue = getIssueById(issueId);

  // A disabled select never opens, so it never loads the labels it names (the archived work item)
  useEffect(() => {
    if (disabled && workspaceSlug && projectId) void fetchProjectLabels(workspaceSlug, projectId);
  }, [disabled, workspaceSlug, projectId, fetchProjectLabels]);

  /* oxlint-disable no-shadow -- operations receive their target independently of the open work item. */
  const labelOperations: TLabelOperations = useMemo(
    () => ({
      updateIssue: async (workspaceSlug: string, projectId: string, issueId: string, data: Partial<TIssue>) => {
        try {
          if (onLabelUpdate) onLabelUpdate(data.label_ids || []);
          else await updateIssue(workspaceSlug, projectId, issueId, data);
        } catch {
          setToast({
            title: t("toast.error"),
            type: "error",
            message: t("entity.update.failed", { entity: t("issue.label", { count: 1 }) }),
          });
        }
      },
    }),
    [updateIssue, onLabelUpdate, t]
  );
  /* oxlint-enable no-shadow */

  const labelIds = issue?.label_ids || EMPTY_LABEL_IDS;

  return (
    <div className="relative flex min-h-8 w-full flex-wrap items-center">
      {/* The binding lists the project's labels and lets project admins create one from an unmatched search. */}
      <LabelSelect
        projectId={projectId}
        value={labelIds}
        onChange={(nextLabelIds) =>
          void labelOperations.updateIssue(workspaceSlug, projectId, issueId, { label_ids: nextLabelIds })
        }
        disabled={disabled}
        variant="select-ghost-md"
        placeholder={t("label.select")}
        className="min-h-8"
        tooltip
        testId="work-item-label-select"
        // The sidebar row already names the property; selected labels show as soft label pills.
        showEmptyIcon={false}
      />
    </div>
  );
});

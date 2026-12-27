/**
 * Copyright (c) 2026 the Hercules contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import useSWR from "swr";
// plane imports
import type { TEmbedConfig } from "@plane/editor";
import type { TIssue } from "@plane/types";
import { useTranslation } from "@plane/i18n";
import { WorkItemsOutline } from "@makeplane/propel/icons";
// components
import { WorkItemPreviewCard } from "@/components/issues/preview-card";
// hooks
import { useProject } from "@/hooks/store/use-project";
import { useProjectState } from "@/hooks/store/use-project-state";
// services
import { IssueService } from "@/services/issue";

const issueService = new IssueService();

type Props = {
  issueId: string;
  projectId: string | undefined; // the stored project_identifier, e.g. "ATL"
  workspaceSlug: string | undefined;
};

const FRAME = "not-prose my-2 flex w-full items-center gap-2 rounded-md border border-subtle bg-surface-1 px-3 py-2.5";

/** Read-only card for an <issue-embed-component>: key, state, name, priority and dates, linking to the work item. */
export const EditorWorkItemEmbed = observer(function EditorWorkItemEmbed(props: Props) {
  const { issueId, projectId: projectIdentifier } = props;
  const { t } = useTranslation();
  const params = useParams();
  const workspaceSlug = props.workspaceSlug || params.workspaceSlug?.toString();
  const { getProjectByIdentifier } = useProject();
  const { getProjectStates, fetchProjectStates } = useProjectState();
  // only projects the viewer belongs to are in the store
  const project = projectIdentifier ? getProjectByIdentifier(projectIdentifier) : undefined;
  const canRead = !!(workspaceSlug && project?.id && project.member_role && issueId);

  const { data, error, isLoading } = useSWR(
    canRead ? `WORK_ITEM_EMBED_${workspaceSlug}_${issueId}` : null,
    // the raw request keeps the HTTP status, which tells a deleted item (404) from one the viewer cannot read (403)
    canRead
      ? () =>
          issueService
            .get(`/api/workspaces/${workspaceSlug}/projects/${project.id}/issues/${issueId}/`)
            .then((response) => response.data as TIssue)
            .catch((e: { response?: { status?: number } }) => {
              throw { status: e.response?.status };
            })
      : null,
    { revalidateOnFocus: false, shouldRetryOnError: false }
  );
  useSWR(
    canRead && data && !getProjectStates(project.id) ? `WORK_ITEM_EMBED_STATES_${project.id}` : null,
    canRead ? () => fetchProjectStates(workspaceSlug, project.id) : null,
    { revalidateOnFocus: false }
  );

  if (canRead && isLoading) {
    const loadingLabel = t("editor.work_item_embed.loading"); // nosemgrep: typescript.react.portability.i18next.i18next-key-format
    return (
      <div className={FRAME} aria-busy="true" aria-label={loadingLabel}>
        <div className="h-12 w-full animate-pulse rounded-sm bg-layer-1" />
      </div>
    );
  }

  if (!canRead || error || !data) {
    // a project the viewer is not in, or a 403, reads the same as no access; a 404 means deleted
    const notFound = canRead && error?.status === 404;
    const notice = notFound
      ? t("editor.work_item_embed.not_found") // nosemgrep: typescript.react.portability.i18next.i18next-key-format
      : t("editor.work_item_embed.no_access"); // nosemgrep: typescript.react.portability.i18next.i18next-key-format
    return (
      <div className={FRAME} role="note">
        <WorkItemsOutline className="size-4 shrink-0 text-tertiary" />
        <span className="text-body-xs-regular text-tertiary">{notice}</span>
      </div>
    );
  }

  return (
    <Link
      href={`/${workspaceSlug}/browse/${project.identifier}-${data.sequence_id}/`}
      className={`${FRAME} transition-colors hover:bg-layer-transparent-hover focus-visible:outline-2 focus-visible:outline-accent-strong`}
      contentEditable={false}
      draggable={false}
    >
      <WorkItemPreviewCard
        className="w-full min-w-0"
        projectId={project.id}
        stateDetails={{ id: data.state_id ?? undefined }}
        workItem={data}
      />
    </Link>
  );
});

export const WORK_ITEM_EMBED_HANDLER: TEmbedConfig = {
  issue: { widgetCallback: (props) => <EditorWorkItemEmbed {...props} /> },
};

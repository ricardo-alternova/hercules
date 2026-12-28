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

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Only a UUID item id and, when stored, the current workspace's slug make an embed resolvable; anything else gets the notice without a request. */
export const isResolvableEmbed = (
  issueId: string | null | undefined,
  embedSlug: string | null | undefined,
  routeSlug: string
) => !!issueId && UUID.test(issueId) && (!embedSlug || embedSlug === routeSlug);

/** The card's cache key; the exports read the loaded item from it. */
export const workItemEmbedKey = (workspaceSlug: string, issueId: string) =>
  `WORK_ITEM_EMBED_${workspaceSlug}_${issueId}`;

type Props = {
  issueId: string;
  projectId: string | undefined; // the stored project_identifier: the project key, a display value only
  workspaceSlug: string | undefined;
};

type TEmbedError = { status: "no_access" | "not_found" };

// the project each resolved item lives in, so a refetch asks that project first
const resolvedProjects = new Map<string, string>();

const FRAME = "not-prose my-2 flex w-full items-center gap-2 rounded-md border border-subtle bg-layer-1 px-3 py-2.5";

/** Read-only card for an <issue-embed-component>: key, state, name, priority and dates, linking to the work item. */
export const EditorWorkItemEmbed = observer(function EditorWorkItemEmbed(props: Props) {
  const { issueId, projectId: projectKey } = props;
  const { t } = useTranslation();
  const routeSlug = useParams().workspaceSlug?.toString() ?? "";
  const { getProjectById, getProjectByIdentifier, joinedProjectIds } = useProject();
  const { getProjectStates, fetchProjectStates } = useProjectState();
  const isValid = isResolvableEmbed(issueId, props.workspaceSlug, routeSlug);
  // the key only orders the search and picks the notice; a known project the reader has not joined reads as no access
  const keyProject = projectKey ? getProjectByIdentifier(projectKey) : undefined;
  const isNotJoined = !!keyProject && !keyProject.member_role;

  const { data, error, isLoading } = useSWR<TIssue, TEmbedError>(
    isValid && !isNotJoined && joinedProjectIds.length ? workItemEmbedKey(routeSlug, issueId) : null,
    // the item is found by its id in the reader's projects: a 403 means no access, a 404 in every project means unavailable
    async () => {
      const candidates = [resolvedProjects.get(issueId), keyProject?.id, ...joinedProjectIds].filter(
        (id, index, ids): id is string => !!id && ids.indexOf(id) === index && joinedProjectIds.includes(id)
      );
      for (const candidate of candidates) {
        // oxlint-disable-next-line no-await-in-loop -- one project at a time, stopping at the one that has the item
        const status = await issueService
          .get(`/api/workspaces/${routeSlug}/projects/${candidate}/issues/${issueId}/`)
          .then((response) => response.data as TIssue)
          .catch((e: { response?: { status?: number } }) => e.response?.status);
        if (typeof status === "object") {
          resolvedProjects.set(issueId, candidate);
          return status;
        }
        if (status === 403) throw { status: "no_access" };
        if (status !== 404) throw { status: "not_found" };
      }
      // not in any joined project: a key that names none of them points to a project the reader is not in
      throw { status: projectKey && !keyProject ? "no_access" : "not_found" };
    },
    { shouldRetryOnError: false }
  );
  const projectId = data?.project_id ?? undefined;
  const project = getProjectById(projectId);
  useSWR(
    projectId && data && !getProjectStates(projectId) ? `WORK_ITEM_EMBED_STATES_${projectId}` : null,
    projectId ? () => fetchProjectStates(routeSlug, projectId) : null,
    { revalidateOnFocus: false }
  );

  if (isLoading) {
    const loadingLabel = t("editor.work_item_embed.loading"); // nosemgrep: typescript.react.portability.i18next.i18next-key-format
    return (
      <div className={FRAME} aria-busy="true" aria-label={loadingLabel}>
        <div className="h-12 w-full animate-pulse rounded-sm bg-layer-1" />
      </div>
    );
  }

  if (!isValid || isNotJoined || error || !data || !project) {
    const notice =
      isNotJoined || error?.status === "no_access"
        ? t("editor.work_item_embed.no_access") // nosemgrep: typescript.react.portability.i18next.i18next-key-format
        : t("editor.work_item_embed.not_found"); // nosemgrep: typescript.react.portability.i18next.i18next-key-format
    return (
      <div className={FRAME} role="note">
        <WorkItemsOutline className="size-4 shrink-0 text-tertiary" />
        <span className="text-body-xs-regular text-tertiary">{notice}</span>
      </div>
    );
  }

  return (
    <Link
      href={`/${routeSlug}/browse/${project.identifier}-${data.sequence_id}/`}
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

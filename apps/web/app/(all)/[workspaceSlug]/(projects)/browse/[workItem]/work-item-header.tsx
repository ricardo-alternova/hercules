/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import React from "react";
import { observer } from "mobx-react";
import { useParams } from "next/navigation";
// plane ui
import { useTranslation } from "@plane/i18n";
import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { RightSidePaneOutline, WorkItemsOutline } from "@makeplane/propel/icons";
import { Breadcrumbs } from "@plane/blocks/breadcrumb";
import { Header } from "@plane/blocks/layout";
// components
import { BreadcrumbLink } from "@/components/common/breadcrumb-link";
import { IssueDetailQuickActions } from "@/components/issues/issue-detail/issue-detail-quick-actions";
// hooks
import { useAppTheme } from "@/hooks/store/use-app-theme";
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
import { useProject } from "@/hooks/store/use-project";
// plane web imports
import { CommonProjectBreadcrumbs } from "@/components/breadcrumbs/common";
import { useProjectCrumbProps } from "@/components/breadcrumbs/use-project-crumb-props";

// Below lg (1024 px) the Properties panel is an overlay; this opens it and moves focus into it. The panel's owner
// (IssueDetailRoot) closes it on Escape or a press outside and returns focus here.
const WorkItemPropertiesToggle = observer(function WorkItemPropertiesToggle() {
  const { t } = useTranslation();
  const { issueDetailSidebarCollapsed, toggleIssueDetailSidebar } = useAppTheme();
  const isOpen = issueDetailSidebarCollapsed === false;
  return (
    <div className="lg:hidden">
      <IconButton
        variant={isOpen ? "tertiary" : "ghost"}
        size="md"
        icon={<Icon icon={RightSidePaneOutline} />}
        aria-label={t("common.actions.properties")}
        aria-expanded={isOpen}
        aria-controls="work-item-properties"
        data-properties-toggle=""
        onClick={() => {
          toggleIssueDetailSidebar(isOpen);
          if (isOpen) return;
          requestAnimationFrame(() =>
            document
              .getElementById("work-item-properties")
              ?.querySelector<HTMLElement>("button:not([disabled]), a[href], input, [tabindex]:not([tabindex='-1'])")
              ?.focus({ preventScroll: true })
          );
        }}
      />
    </div>
  );
});

export const WorkItemDetailsHeader = observer(function WorkItemDetailsHeader() {
  // router
  const { workspaceSlug, workItem } = useParams();
  // store hooks
  const { getProjectById, loader } = useProject();
  const {
    issue: { getIssueById, getIssueIdByIdentifier },
  } = useIssueDetail();
  // derived values
  const issueId = getIssueIdByIdentifier(workItem?.toString());
  const issueDetails = issueId ? getIssueById(issueId.toString()) : undefined;
  const projectId = issueDetails ? issueDetails?.project_id : undefined;
  const projectCrumb = useProjectCrumbProps(workspaceSlug?.toString(), projectId?.toString());
  const projectDetails = projectId ? getProjectById(projectId?.toString()) : undefined;

  if (!workspaceSlug || !projectId || !issueId) return null;
  return (
    <Header>
      <Header.LeftItem>
        {/* On a phone the work item's ID keeps its full width; the other crumbs give way. */}
        <Breadcrumbs isLoading={loader === "init-loader"} className="max-sm:[&_li:last-child]:shrink-0">
          <CommonProjectBreadcrumbs
            workspaceSlug={workspaceSlug?.toString()}
            projectId={projectId?.toString()}
            {...projectCrumb}
          />
          <Breadcrumbs.Item
            component={
              <BreadcrumbLink
                label="Work Items"
                href={`/${workspaceSlug}/projects/${projectId}/issues/`}
                icon={<WorkItemsOutline className="h-4 w-4 text-tertiary" />}
              />
            }
          />
          <Breadcrumbs.Item
            component={
              <BreadcrumbLink
                label={projectDetails && issueDetails ? `${projectDetails.identifier}-${issueDetails.sequence_id}` : ""}
              />
            }
          />
        </Breadcrumbs>
      </Header.LeftItem>
      <Header.RightItem>
        <WorkItemPropertiesToggle />
        {projectId && issueId && (
          <IssueDetailQuickActions
            workspaceSlug={workspaceSlug?.toString()}
            projectId={projectId?.toString()}
            issueId={issueId?.toString()}
          />
        )}
      </Header.RightItem>
    </Header>
  );
});

/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import React from "react";
import { observer } from "mobx-react";
import Link from "next/link";
import { useParams, usePathname } from "next/navigation";
import { useTranslation } from "@plane/i18n";
// plane ui
import { ListItem, ListItemLabel } from "@makeplane/propel/components/list";
import { Tooltip } from "@makeplane/propel/components/tooltip";
import { ListItemLink } from "@makeplane/propel/elements/list";
// components
import type { TNavigationItem } from "@/components/navigation/tab-navigation-root";
import { useNavigationItems } from "@/components/navigation/use-navigation-items";
import { useKeySequenceHint } from "@/components/power-k/hooks/use-key-sequence-hint";
// hooks
import { useAppTheme } from "@/hooks/store/use-app-theme";
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
import { useProject } from "@/hooks/store/use-project";
import { useUserPermissions } from "@/hooks/store/user";

type TProjectItemsProps = {
  workspaceSlug: string;
  projectId: string;
};

type TProjectNavigationItemProps = {
  item: TNavigationItem;
  isActive: boolean;
  showKeyHint: boolean;
  onClick: () => void;
};

const ProjectNavigationItem = observer(function ProjectNavigationItem(props: TProjectNavigationItemProps) {
  const { item, isActive, showKeyHint, onClick } = props;
  const { t } = useTranslation();
  const keyHint = useKeySequenceHint(item.commandId);

  return (
    <ListItem density="compact">
      <Tooltip label={t(item.i18n_key)} shortcut={showKeyHint ? keyHint : undefined} side="right">
        <ListItemLink
          href={item.href}
          render={<Link href={item.href} />}
          onClick={onClick}
          aria-current={isActive ? "page" : undefined}
        >
          <item.icon className="size-4 flex-shrink-0 stroke-[1.5]" />
          <ListItemLabel>{t(item.i18n_key)}</ListItemLabel>
        </ListItemLink>
      </Tooltip>
    </ListItem>
  );
});

export const ProjectNavigation = observer(function ProjectNavigation(props: TProjectItemsProps) {
  const { workspaceSlug, projectId } = props;
  const { projectId: projectIdFromRoute, workItem: workItemIdentifierFromRoute } = useParams();
  // store hooks
  const { isExtendedProjectSidebarOpened, toggleExtendedProjectSidebar, toggleSidebar } = useAppTheme();
  const { getPartialProjectById } = useProject();
  const { allowPermissions } = useUserPermissions();
  const {
    issue: { getIssueIdByIdentifier, getIssueById },
  } = useIssueDetail();
  // pathname
  const pathname = usePathname();
  // derived values
  const workItemId = workItemIdentifierFromRoute
    ? getIssueIdByIdentifier(workItemIdentifierFromRoute?.toString())
    : undefined;
  const workItem = workItemId ? getIssueById(workItemId) : undefined;
  const project = getPartialProjectById(projectId);
  // The go-to keys act on the project Power K resolves (the URL's project, or the open work item's), so
  // only that project's rows carry the hint.
  const showKeyHints = (projectIdFromRoute?.toString() ?? workItem?.project_id) === projectId;
  const navigationItems = useNavigationItems({ workspaceSlug, projectId, project, allowPermissions });
  // handlers
  const handleProjectClick = () => {
    if (window.innerWidth < 768) {
      toggleSidebar(true, false);
    }
    // close the extended sidebar if it is open
    if (isExtendedProjectSidebarOpened) {
      toggleExtendedProjectSidebar(false);
    }
  };

  const isActive = (item: TNavigationItem) =>
    (item.key === "work_items" && !!workItem && workItem.project_id === projectId) || pathname.includes(item.href);

  if (!project) return null;

  return (
    <>
      {navigationItems.map((item) => (
        <ProjectNavigationItem
          key={item.key}
          item={item}
          isActive={isActive(item)}
          showKeyHint={showKeyHints}
          onClick={handleProjectClick}
        />
      ))}
    </>
  );
});

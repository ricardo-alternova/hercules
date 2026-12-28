/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback } from "react";
import { observer } from "mobx-react";
import { useParams } from "next/navigation";
import { WorkItemFiltersToggle } from "@/components/work-item-filters/filters-toggle";
// plane imports
import { EIssueFilterType, ISSUE_LAYOUTS, ISSUE_DISPLAY_FILTERS_BY_PAGE } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import {
  BoardOutline,
  CalendarOutline,
  ChevronDownOutline,
  ListOutline,
  RightSidePaneOutline,
} from "@makeplane/propel/icons";
import type { IIssueDisplayFilterOptions, IIssueDisplayProperties, EIssueLayoutTypes } from "@plane/types";
import { EIssuesStoreType } from "@plane/types";
import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { Menu, MenuContent, MenuItem, MenuTrigger } from "@makeplane/propel/components/menu";
// components
import { DisplayFiltersSelection, FiltersDropdown } from "@/components/issues/issue-layouts/filters";
import { IssueLayoutIcon } from "@/components/issues/issue-layouts/layout-icon";
// hooks
import useLocalStorage from "@/hooks/use-local-storage";
import { useIssues } from "@/hooks/store/use-issues";
import { useProject } from "@/hooks/store/use-project";

const SUPPORTED_LAYOUTS = [
  { key: "list", titleTranslationKey: "issue.layouts.list", icon: ListOutline },
  { key: "kanban", titleTranslationKey: "issue.layouts.kanban", icon: BoardOutline },
  { key: "calendar", titleTranslationKey: "issue.layouts.calendar", icon: CalendarOutline },
];

export const CycleIssuesMobileHeader = observer(function CycleIssuesMobileHeader() {
  // router
  const { workspaceSlug, projectId, cycleId } = useParams();
  // states
  // plane hooks
  const { t } = useTranslation();
  const detailsLabel = t("common.details"); // nosemgrep: typescript.react.portability.i18next.i18next-key-format
  const { storedValue, setValue } = useLocalStorage(
    "cycle_sidebar_collapsed",
    typeof window !== "undefined" && window.innerWidth < 768
  );
  // store hooks
  const { currentProjectDetails } = useProject();
  const {
    issuesFilter: { issueFilters, updateFilters },
  } = useIssues(EIssuesStoreType.CYCLE);
  // derived values
  const activeLayout = issueFilters?.displayFilters?.layout;

  const handleLayoutChange = useCallback(
    (layout: EIssueLayoutTypes) => {
      if (!workspaceSlug || !projectId || !cycleId) return;
      updateFilters(
        workspaceSlug.toString(),
        projectId.toString(),
        EIssueFilterType.DISPLAY_FILTERS,
        { layout: layout },
        cycleId.toString()
      );
    },
    [workspaceSlug, projectId, cycleId, updateFilters]
  );

  const handleDisplayFilters = useCallback(
    (updatedDisplayFilter: Partial<IIssueDisplayFilterOptions>) => {
      if (!workspaceSlug || !projectId || !cycleId) return;
      updateFilters(
        workspaceSlug.toString(),
        projectId.toString(),
        EIssueFilterType.DISPLAY_FILTERS,
        updatedDisplayFilter,
        cycleId.toString()
      );
    },
    [workspaceSlug, projectId, cycleId, updateFilters]
  );

  const handleDisplayProperties = useCallback(
    (property: Partial<IIssueDisplayProperties>) => {
      if (!workspaceSlug || !projectId || !cycleId) return;
      updateFilters(
        workspaceSlug.toString(),
        projectId.toString(),
        EIssueFilterType.DISPLAY_PROPERTIES,
        property,
        cycleId.toString()
      );
    },
    [workspaceSlug, projectId, cycleId, updateFilters]
  );

  return (
    <>
      <div className="flex justify-evenly border-b border-subtle bg-surface-1 py-2 md:hidden">
        <Menu>
          <MenuTrigger
            render={
              <button type="button" className="flex flex-grow justify-center text-body-xs-regular text-secondary" />
            }
          >
            {t("common.layout")}
          </MenuTrigger>
          <MenuContent side="bottom" align="start">
            {SUPPORTED_LAYOUTS.map((layout, index) => (
              <MenuItem
                key={layout.key}
                label={t(layout.titleTranslationKey)}
                icon={<Icon icon={<IssueLayoutIcon layout={ISSUE_LAYOUTS[index].key} className="size-3" />} />}
                onClick={() => {
                  handleLayoutChange(ISSUE_LAYOUTS[index].key);
                }}
              />
            ))}
          </MenuContent>
        </Menu>
        <div className="flex flex-grow items-center justify-center border-l border-subtle">
          {cycleId && (
            <WorkItemFiltersToggle entityType={EIssuesStoreType.CYCLE} entityId={cycleId.toString()} showLabel />
          )}
        </div>
        <div className="flex flex-grow items-center justify-center border-l border-subtle text-body-xs-regular text-secondary">
          <FiltersDropdown
            title={t("common.display")}
            placement="bottom-end"
            menuButton={
              <span className="flex items-center text-body-xs-regular text-secondary">
                {t("common.display")}
                <ChevronDownOutline className="ml-2 h-4 w-4 text-secondary" />
              </span>
            }
          >
            <DisplayFiltersSelection
              layoutDisplayFiltersOptions={
                activeLayout ? ISSUE_DISPLAY_FILTERS_BY_PAGE.issues.layoutOptions[activeLayout] : undefined
              }
              displayFilters={issueFilters?.displayFilters ?? {}}
              handleDisplayFiltersUpdate={handleDisplayFilters}
              displayProperties={issueFilters?.displayProperties ?? {}}
              handleDisplayPropertiesUpdate={handleDisplayProperties}
              ignoreGroupedFilters={["cycle"]}
              cycleViewDisabled={!currentProjectDetails?.cycle_view}
              moduleViewDisabled={!currentProjectDetails?.module_view}
            />
          </FiltersDropdown>
        </div>
        <div className="flex items-center border-l border-subtle px-2">
          <IconButton
            size="md"
            variant={storedValue === true ? "ghost" : "tertiary"}
            icon={<Icon icon={RightSidePaneOutline} />}
            aria-label={detailsLabel}
            aria-pressed={storedValue !== true}
            onClick={() => setValue(storedValue !== true)}
          />
        </div>
      </div>
    </>
  );
});

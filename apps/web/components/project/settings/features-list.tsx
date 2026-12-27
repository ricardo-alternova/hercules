/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
// plane imports
import { useTranslation } from "@plane/i18n";
import { setPromiseToast } from "@plane/blocks/toast";
import type { IProject } from "@plane/types";
import { CyclesOutline, ModuleOutline, PagesOutline, ViewsOutline } from "@makeplane/propel/icons";
// components
import { SettingsBoxedControlItem } from "@/components/settings/boxed-control-item";
import { SettingsHeading } from "@/components/settings/heading";
// hooks
import { useProject } from "@/hooks/store/use-project";
// plane web imports
// local imports
import { ProjectFeatureToggle } from "./helper";

type Props = {
  workspaceSlug: string;
  projectId: string;
  isAdmin: boolean;
};

const PROJECT_FEATURES_LIST = {
  cycles: {
    key: "cycles",
    property: "cycle_view",
    title: "Cycles",
    description: "Timebox work as you see fit per project and change frequency from one period to the next.",
    icon: <CyclesOutline className="h-5 w-5 flex-shrink-0 rotate-180 text-tertiary" />,
    isEnabled: true,
  },
  modules: {
    key: "modules",
    property: "module_view",
    title: "Modules",
    description: "Group work into sub-project-like set-ups with their own leads and assignees.",
    icon: <ModuleOutline width={20} height={20} className="flex-shrink-0 text-tertiary" />,
    isEnabled: true,
  },
  views: {
    key: "views",
    property: "issue_views_view",
    title: "Views",
    description: "Save sorts, filters, and display options for later or share them.",
    icon: <ViewsOutline className="h-5 w-5 flex-shrink-0 text-tertiary" />,
    isEnabled: true,
  },
  pages: {
    key: "pages",
    property: "page_view",
    title: "Pages",
    description: "Write anything like you write anything.",
    icon: <PagesOutline className="h-5 w-5 flex-shrink-0 text-tertiary" />,
    isEnabled: true,
  },
};

export const ProjectFeaturesList = observer(function ProjectFeaturesList(props: Props) {
  const { workspaceSlug, projectId, isAdmin } = props;
  // store hooks
  const { t } = useTranslation();
  const { getProjectById, updateProject } = useProject();
  // derived values
  const currentProjectDetails = getProjectById(projectId);

  const handleSubmit = (_featureKey: string, featureProperty: string) => {
    if (!workspaceSlug || !projectId || !currentProjectDetails) return;

    // making the request to update the project feature
    const settingsPayload = {
      [featureProperty]: !currentProjectDetails?.[featureProperty as keyof IProject],
    };
    const updateProjectPromise = updateProject(workspaceSlug, projectId, settingsPayload);

    setPromiseToast(updateProjectPromise, {
      loading: t("project.features.updating"),
      success: {
        title: t("toast.success"), // nosemgrep: typescript.react.portability.i18next.i18next-key-format
        message: () => t("project.features.update_success"),
      },
      error: {
        title: t("toast.error"), // nosemgrep: typescript.react.portability.i18next.i18next-key-format
        message: () => t("project.features.update_error"),
      },
    });
  };

  return (
    <section className="flex flex-col gap-y-4">
      <SettingsHeading
        title={t("common.features")}
        description={t("project.features.create_description")}
        variant="h5"
      />
      {Object.entries(PROJECT_FEATURES_LIST).map(([featureItemKey, featureItem]) => (
        <SettingsBoxedControlItem
          key={featureItemKey}
          title={
            <span>
              {t("common.actions.enable")} <span className="lowercase">{t(featureItem.key)}</span>
            </span>
          }
          description={t(`${featureItem.key}_description`)}
          control={
            <ProjectFeatureToggle
              workspaceSlug={workspaceSlug}
              projectId={projectId}
              featureItem={featureItem}
              value={Boolean(currentProjectDetails?.[featureItem.property as keyof IProject])}
              handleSubmit={handleSubmit}
              disabled={!isAdmin}
            />
          }
        />
      ))}
    </section>
  );
});

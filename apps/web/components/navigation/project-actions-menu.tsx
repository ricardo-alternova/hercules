/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { useNavigate } from "react-router";
import {
  ArchiveOutline,
  LinkOutline,
  LogOutOutline,
  MoreHorizontalOutline,
  SettingsOutline,
} from "@makeplane/propel/icons";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { Menu, MenuContent, MenuItem, MenuTrigger } from "@makeplane/propel/components/menu";

type Props = {
  workspaceSlug: string;
  project: {
    id: string;
  };
  isAuthorized: boolean;
  onCopyText: () => void;
  onLeaveProject: () => void;
};

export function ProjectActionsMenu({ workspaceSlug, project, isAuthorized, onCopyText, onLeaveProject }: Props) {
  // states
  const [isMenuActive, setIsMenuActive] = useState(false);
  // translation
  const { t } = useTranslation();
  // router
  const navigate = useNavigate();

  return (
    <div className="shrink-0">
      <Menu open={isMenuActive} onOpenChange={setIsMenuActive}>
        <MenuTrigger
          render={
            <IconButton
              variant="ghost"
              size="xs"
              aria-label={t("aria_labels.projects_sidebar.toggle_quick_actions_menu")}
              icon={<Icon icon={MoreHorizontalOutline} />}
            />
          }
        />
        <MenuContent side="bottom" align="start">
          <MenuItem icon={<Icon icon={LinkOutline} />} label={t("copy_link")} onClick={onCopyText} />
          {isAuthorized && (
            <MenuItem
              icon={<Icon icon={ArchiveOutline} />}
              label={t("archives")}
              onClick={() => {
                void navigate(`/${workspaceSlug}/projects/${project?.id}/archives/issues`);
              }}
            />
          )}
          <MenuItem
            icon={<Icon icon={SettingsOutline} />}
            label={t("settings")}
            onClick={() => {
              void navigate(`/${workspaceSlug}/settings/projects/${project?.id}`);
            }}
          />
          {/* Leave project */}
          {!isAuthorized && (
            <MenuItem icon={<Icon icon={LogOutOutline} />} label={t("leave_project")} onClick={onLeaveProject} />
          )}
        </MenuContent>
      </Menu>
    </div>
  );
}

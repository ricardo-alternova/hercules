/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { observer } from "mobx-react";
import { HelpOutline } from "@makeplane/propel/icons";
import { useTranslation } from "@plane/i18n";
// ui
import { Menu, MenuContent, MenuFooter, MenuItem, MenuTrigger } from "@makeplane/propel/components/menu";
import { Tooltip } from "@makeplane/propel/components/tooltip";
import { IconButton } from "@makeplane/propel/elements/icon-button";
// hooks
import { isInstalledApp } from "@/helpers/device.helper";
import { useInstanceVersionLabel } from "@/hooks/use-instance-version";
import { usePowerK } from "@/hooks/store/use-power-k";
// local
import { InstallHelpDialog } from "./install-help-dialog";

export const HelpMenuRoot = observer(function HelpMenuRoot() {
  // store hooks
  const { t } = useTranslation();
  const { toggleShortcutsListModal } = usePowerK();
  const versionLabel = useInstanceVersionLabel();
  const [isInstallHelpOpen, setIsInstallHelpOpen] = useState(false);
  // Already running as an installed app: nothing to explain.
  const isInstalled = isInstalledApp();
  return (
    <>
      <Menu>
        <Tooltip label={t("power_k.group_titles.help")} side="bottom">
          <MenuTrigger
            render={
              <IconButton
                variant="ghost"
                size="md"
                aria-label={t("power_k.group_titles.help")}
                render={<button type="button" className="data-popup-open:bg-layer-transparent-active" />}
              >
                <HelpOutline className="size-4.5" />
              </IconButton>
            }
          />
        </Tooltip>
        <MenuContent
          side="bottom"
          align="end"
          footer={versionLabel ? <MenuFooter>{versionLabel}</MenuFooter> : undefined}
        >
          <MenuItem label={t("keyboard_shortcuts")} onClick={() => toggleShortcutsListModal(true)} />
          {!isInstalled && <MenuItem label={t("brand.web.install.menu")} onClick={() => setIsInstallHelpOpen(true)} />}
        </MenuContent>
      </Menu>
      <InstallHelpDialog isOpen={isInstallHelpOpen} onClose={() => setIsInstallHelpOpen(false)} />
    </>
  );
});

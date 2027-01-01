/**
 * Copyright (c) 2026 the Hercules contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
import { useTranslation } from "@plane/i18n";
import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { RightSidePaneOutline } from "@makeplane/propel/icons";
// hooks
import { useAppTheme } from "@/hooks/store/use-app-theme";

// Below lg (1024 px) the Properties panel is an overlay; this opens it and moves focus into it. The panel's owner
// (IssueDetailRoot) closes it on Escape or a press outside and returns focus here.
export const WorkItemPropertiesToggle = observer(function WorkItemPropertiesToggle() {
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

// Copyright (c) 2026 the Hercules contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { useLocation, useNavigate } from "react-router";
import { ChevronLeftOutline } from "@makeplane/propel/icons";
import { useTranslation } from "@plane/i18n";
import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { isInstalledApp } from "@/helpers/device.helper";

/**
 * An installed app has no browser back button. The header offers one while this window holds an earlier screen of the
 * app: React Router numbers the window's history entries (idx, 0 for the screen the window opened on; a redirect keeps
 * the number). On the first screen the breadcrumb and the sidebar lead up instead.
 */
const focusMain = () => {
  const main = document.querySelector<HTMLElement>("[data-app-shell] main");
  if (!main) return;
  main.tabIndex = -1;
  main.addEventListener("blur", () => main.removeAttribute("tabindex"), { once: true });
  main.focus({ preventScroll: true });
};

export function InstalledAppBackButton() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  useLocation(); // render again on every navigation
  const hasEarlierScreen = ((window.history.state as { idx?: number } | null)?.idx ?? 0) > 0;
  if (!isInstalledApp() || !hasEarlierScreen) return null;
  return (
    <IconButton
      size="md"
      variant="ghost"
      icon={<Icon icon={ChevronLeftOutline} />}
      aria-label={t("common.actions.go-back")}
      data-leaves-page=""
      onClick={() => {
        // Focus moves to the earlier screen's main content (the shell's main stays mounted), not to the page body.
        window.addEventListener("popstate", () => requestAnimationFrame(focusMain), { once: true });
        void navigate(-1);
      }}
    />
  );
}

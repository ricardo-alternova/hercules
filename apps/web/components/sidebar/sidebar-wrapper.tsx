/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useRef, useState } from "react";
import { observer } from "mobx-react";
import { usePathname } from "next/navigation";
// plane helpers
import { useOutsideClickDetector } from "@plane/hooks";
import { useTranslation } from "@plane/i18n";
import { PreferencesOutline } from "@makeplane/propel/icons";
import { ScrollArea } from "@makeplane/propel/components/scroll-area";
// components
import { CustomizeNavigationDialog } from "@/components/navigation/customize-navigation-dialog";
// hooks
import { useAppTheme } from "@/hooks/store/use-app-theme";
import useSize from "@/hooks/use-window-size";
// plane web components
import { AppSidebarToggleButton } from "./sidebar-toggle-button";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { Icon } from "@makeplane/propel/components/icon";

type TSidebarWrapperProps = {
  title: string;
  children: React.ReactNode;
  quickActions?: React.ReactNode;
};

export const SidebarWrapper = observer(function SidebarWrapper(props: TSidebarWrapperProps) {
  const { title, children, quickActions } = props;
  // translation
  const { t } = useTranslation();
  // state
  const [isCustomizeNavDialogOpen, setIsCustomizeNavDialogOpen] = useState(false);
  // store hooks
  const { toggleSidebar, sidebarCollapsed } = useAppTheme();
  const windowSize = useSize();
  const pathname = usePathname();
  // refs
  const ref = useRef<HTMLDivElement>(null);

  // below md the sidebar floats over the page: it starts closed and closes on an outside tap, Escape or navigation
  const isNarrow = windowSize[0] < 768;
  useOutsideClickDetector(ref, () => {
    if (sidebarCollapsed === false && window.innerWidth < 768) toggleSidebar(true);
  });

  useEffect(() => {
    if (isNarrow && !sidebarCollapsed) toggleSidebar(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isNarrow, pathname]);

  // the toggle that opened or closed the sidebar unmounts, so focus moves into the sidebar or back to the header toggle
  const wasCollapsed = useRef(sidebarCollapsed);
  useEffect(() => {
    const previous = wasCollapsed.current;
    wasCollapsed.current = sidebarCollapsed;
    if (previous === undefined || previous === sidebarCollapsed) return;
    const active = document.activeElement;
    const lost = !active || active === document.body || !!active.closest("[inert], [data-sidebar-toggle]");
    if (!lost) return;
    if (!sidebarCollapsed) ref.current?.querySelector<HTMLElement>("a[href]")?.focus({ preventScroll: true });
    else
      setTimeout(() =>
        Array.from(document.querySelectorAll<HTMLElement>("[data-sidebar-toggle]"))
          .find((toggle) => toggle.offsetParent !== null && !toggle.closest("[inert]"))
          ?.focus()
      );
  }, [sidebarCollapsed]);

  // below md the open sidebar covers the page, so Escape closes it
  const isOverlayOpen = isNarrow && sidebarCollapsed === false;
  useEffect(() => {
    if (!isOverlayOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      if (event.target instanceof Element && event.target.closest('[role="menu"], [role="dialog"], [role="listbox"]'))
        return;
      toggleSidebar(true);
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [isOverlayOpen, toggleSidebar]);

  return (
    <>
      <CustomizeNavigationDialog isOpen={isCustomizeNavDialogOpen} onClose={() => setIsCustomizeNavDialogOpen(false)} />
      <div ref={ref} className="relative flex h-full w-full animate-fade-in flex-col pt-2.5">
        <div className="flex flex-col gap-3 px-3">
          {/* Workspace switcher and settings */}

          <div className="flex items-center justify-between gap-2 px-1">
            <span className="text-body-md-medium text-primary">{title}</span>
            <div className="flex items-center gap-2">
              {title === "Projects" && (
                <IconButton
                  size="md"
                  variant="ghost"
                  icon={<Icon icon={PreferencesOutline} />}
                  aria-label={t("customize_navigation")}
                  onClick={() => setIsCustomizeNavDialogOpen(true)}
                />
              )}
              <AppSidebarToggleButton />
            </div>
          </div>
          {/* Quick actions */}
          {quickActions}
        </div>

        <div className="flex min-h-0 flex-1 flex-col">
          <ScrollArea orientation="vertical" visibility="auto" size="sm">
            <div className="flex min-h-full w-full flex-col gap-3 overflow-x-hidden px-3 pt-3 pb-3">{children}</div>
          </ScrollArea>
        </div>
      </div>
    </>
  );
});

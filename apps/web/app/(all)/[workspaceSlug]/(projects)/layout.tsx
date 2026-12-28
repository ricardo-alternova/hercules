/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { observer } from "mobx-react";
import { Outlet } from "react-router";
import { ProjectsAppPowerKProvider } from "@/components/power-k/projects-app-provider";
import { useAppTheme } from "@/hooks/store/use-app-theme";
import useSize from "@/hooks/use-window-size";
// plane web components
import { ProjectAppSidebar } from "./_sidebar";
import { ExtendedProjectSidebar } from "./extended-project-sidebar";

function WorkspaceLayout() {
  const { sidebarCollapsed, toggleSidebar } = useAppTheme();
  // below md the open sidebar covers the page: a tap beside it only closes it, and the page is out of reach meanwhile
  const isSidebarOverlayOpen = useSize()[0] < 768 && sidebarCollapsed === false;
  // the scrim closes the sidebar on pointer down and stays until that press's click lands on it, not on the page
  const [isScrimHeld, setIsScrimHeld] = useState(false);
  return (
    <>
      <ProjectsAppPowerKProvider />
      <div className="relative flex h-full w-full flex-col overflow-hidden rounded-lg border border-subtle">
        <div id="full-screen-portal" className="absolute inset-0 w-full" />
        <div className="relative flex size-full overflow-hidden">
          <ProjectAppSidebar />
          <ExtendedProjectSidebar />
          {(isSidebarOverlayOpen || isScrimHeld) && (
            <div
              aria-hidden
              className="absolute inset-0 z-20"
              onPointerDown={() => {
                setIsScrimHeld(true);
                toggleSidebar(true, false);
              }}
              onClick={() => setIsScrimHeld(false)}
              onPointerCancel={() => setIsScrimHeld(false)}
            />
          )}
          <main
            className="relative flex h-full w-full flex-col overflow-hidden bg-surface-1"
            inert={isSidebarOverlayOpen}
          >
            <Outlet />
          </main>
        </div>
      </div>
    </>
  );
}

export default observer(WorkspaceLayout);

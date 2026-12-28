/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect } from "react";
import { Outlet, redirect } from "react-router";
// plane imports
import { cn } from "@plane/utils";
// local
import { ensureTrailingSlash } from "./compat/next/helper";
import { AppProvider } from "./provider";
import type { Route } from "./+types/layout";

const trailingSlashRedirectMiddleware: Route.ClientMiddlewareFunction = async ({ request }, next) => {
  const canonical = ensureTrailingSlash(request.url);
  if (canonical !== request.url) {
    throw redirect(canonical, { status: 308 });
  }
  return next();
};

export const clientMiddleware: Route.ClientMiddlewareFunction[] = [trailingSlashRedirectMiddleware];

// Safari on iPhone and iPad ignores interactive-widget, so its keyboard covers the bottom of the app instead of shrinking
// it. While the keyboard is open (the visible area is much shorter than the window at normal zoom), the shell takes the
// visible height and the page stays at the top, so the caret, the comment box and the editor toolbar stay above it.
// In every browser, when the keyboard comes up, a field marked data-keyboard-anchor (the comment box) scrolls fully
// into view, buttons included; the browser itself only keeps the caret visible.
function useKeyboardAwareShell() {
  useEffect(() => {
    const viewport = window.visualViewport;
    if (!viewport) return;
    const style = document.documentElement.style;
    let lastHeight = viewport.height;
    const update = () => {
      const keyboardOpen = Math.abs(viewport.scale - 1) < 0.01 && window.innerHeight - viewport.height > 120;
      if (keyboardOpen) {
        style.setProperty("--app-height", `${viewport.height}px`);
        window.scrollTo(0, 0);
      } else style.removeProperty("--app-height");
      if (viewport.height < lastHeight - 120)
        requestAnimationFrame(() =>
          document.activeElement?.closest("[data-keyboard-anchor]")?.scrollIntoView({ block: "nearest" })
        );
      lastHeight = viewport.height;
    };
    update();
    viewport.addEventListener("resize", update);
    viewport.addEventListener("scroll", update);
    return () => {
      viewport.removeEventListener("resize", update);
      viewport.removeEventListener("scroll", update);
    };
  }, []);
}

// Pathless layout route wrapping every route (see app/routes.ts). Providers, the store
// layer, and app chrome live here instead of root.tsx so they stay out of the SPA-mode
// server build — see the note in app/root.tsx.
export default function AppShellLayout() {
  useKeyboardAwareShell();
  return (
    <AppProvider>
      <div
        data-app-shell
        className={cn("relative flex w-full flex-col overflow-hidden bg-canvas", "desktop-app-container")}
      >
        <main className="relative h-full w-full overflow-hidden">
          <Outlet />
        </main>
      </div>
    </AppProvider>
  );
}

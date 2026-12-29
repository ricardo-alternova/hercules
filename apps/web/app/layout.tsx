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
// into view, buttons included, or with its end (the caret's line) in view when it is taller than the visible area; the
// browser itself only keeps the caret visible. That scrolling can move boxes the user cannot scroll (overflow hidden),
// so when the visible area grows again (the keyboard closes, or the phone turns upright) the window and every such box
// around the comment box go back to 0, and a comment box that still has focus is scrolled into view again. While typing
// makes the comment box grow past the bottom of the visible area, it scrolls into view again, so its Comment button
// stays above the keyboard.
function useKeyboardAwareShell() {
  useEffect(() => {
    const viewport = window.visualViewport;
    if (!viewport) return;
    const style = document.documentElement.style;
    let lastHeight = viewport.height;
    let wasOpen = false;
    let anchor: Element | null = null;
    const showAnchor = () =>
      requestAnimationFrame(() => {
        const focused = document.activeElement?.closest("[data-keyboard-anchor]");
        if (!focused) return;
        anchor = focused;
        focused.scrollIntoView({ block: focused.getBoundingClientRect().height > viewport.height ? "end" : "nearest" });
      });
    const resetScroll = () => {
      window.scrollTo(0, 0);
      const start = anchor?.isConnected ? anchor.parentElement : document.querySelector("[data-app-shell] main");
      for (let box = start; box; box = box.parentElement)
        if (getComputedStyle(box).overflowY === "hidden") box.scrollTop = 0;
    };
    const update = () => {
      const keyboardOpen = Math.abs(viewport.scale - 1) < 0.01 && window.innerHeight - viewport.height > 120;
      if (keyboardOpen) {
        style.setProperty("--app-height", `${viewport.height}px`);
        window.scrollTo(0, 0);
      } else style.removeProperty("--app-height");
      if (viewport.height < lastHeight - 120) showAnchor();
      else if (viewport.height > lastHeight + 120 || (wasOpen && !keyboardOpen)) {
        resetScroll();
        showAnchor();
      }
      wasOpen = keyboardOpen;
      lastHeight = viewport.height;
    };
    const onInput = (event: Event) => {
      const grown = event.target instanceof Element && event.target.closest("[data-keyboard-anchor]");
      if (grown && grown.getBoundingClientRect().bottom > viewport.height) showAnchor();
    };
    update();
    viewport.addEventListener("resize", update);
    viewport.addEventListener("scroll", update);
    document.addEventListener("input", onInput, true);
    return () => {
      viewport.removeEventListener("resize", update);
      viewport.removeEventListener("scroll", update);
      document.removeEventListener("input", onInput, true);
    };
  }, []);
}

// An open modal dialog makes the page behind it inert (AGENTS.md overlay rule). Base UI only hides the page from
// assistive technology and moves focus back from its focus guards on the next frame, so a fast Tab reached the page.
function useInertBehindModal() {
  useEffect(() => {
    const update = () => {
      const shell = document.querySelector<HTMLElement>("[data-app-shell]");
      if (!shell) return;
      shell.inert =
        !!shell.closest('[aria-hidden="true"]') &&
        !!document.querySelector(
          '[role="dialog"][data-open]:not([data-app-shell] *), [role="alertdialog"][data-open]:not([data-app-shell] *)'
        );
    };
    const observer = new MutationObserver(update);
    observer.observe(document.body, {
      subtree: true,
      childList: true,
      attributes: true,
      attributeFilter: ["aria-hidden", "data-open"],
    });
    update();
    return () => observer.disconnect();
  }, []);
}

// Pathless layout route wrapping every route (see app/routes.ts). Providers, the store
// layer, and app chrome live here instead of root.tsx so they stay out of the SPA-mode
// server build — see the note in app/root.tsx.
export default function AppShellLayout() {
  useKeyboardAwareShell();
  useInertBehindModal();
  return (
    <AppProvider>
      <div
        data-app-shell
        className={cn("relative flex w-full flex-col overflow-hidden bg-canvas", "desktop-app-container")}
      >
        <main className="relative h-full w-full overflow-hidden focus:outline-none">
          <Outlet />
        </main>
      </div>
    </AppProvider>
  );
}

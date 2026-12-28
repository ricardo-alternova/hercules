/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { ReactNode } from "react";
import { Links, Meta, Outlet, Scripts } from "react-router";
import type { LinksFunction } from "react-router";
import { ThemeProvider } from "next-themes";
// plane imports
import { SITE_DESCRIPTION, SITE_NAME, THEME_COLOR } from "@plane/constants";
// types
// assets
import favicon16 from "@/app/assets/favicon/favicon-16x16.png?url";
import favicon32 from "@/app/assets/favicon/favicon-32x32.png?url";
import faviconIco from "@/app/assets/favicon/favicon.ico?url";
import icon180 from "@/app/assets/icons/icon-180x180.png?url";
import icon512 from "@/app/assets/icons/icon-512x512.png?url";
import globalStyles from "@/styles/globals.css?url";
import type { Route } from "./+types/root";
// components
import { LogoSpinner } from "@/components/common/logo-spinner";
// lib
import { isStaleAssetError, recoverFromStaleAsset } from "@/lib/stale-asset-error";
// local
import { CustomErrorComponent } from "./error";
// fonts
/* oxlint-disable import/no-unassigned-import -- Fontsource imports register bundled font CSS. */
import "@fontsource-variable/inter";
import interVariableWoff2 from "@fontsource-variable/inter/files/inter-latin-wght-normal.woff2?url";
import "@fontsource/material-symbols-rounded";
import "@fontsource/ibm-plex-mono";
/* oxlint-enable import/no-unassigned-import */

const APP_TITLE = "Hercules";

// Runs before the app loads, so a reload in a stored light or dark theme does not flash the other browser bar colour.
// next-themes does the same for the page class; the store wrapper takes over after hydration (custom themes too).
// It adds a meta ahead of the two below instead of editing them: React matches head metas by their attributes when it
// hydrates, and would add a second copy of an edited one.
const THEME_COLOR_SCRIPT = `try{var t=localStorage.getItem("theme")||"";var c=t.indexOf("dark")===0?"${THEME_COLOR.dark}":t.indexOf("light")===0?"${THEME_COLOR.light}":"";if(c){var m=document.createElement("meta");m.name="theme-color";m.content=c;var f=document.querySelector('meta[name="theme-color"]');f.parentNode.insertBefore(m,f)}}catch(e){}`;

export const links: LinksFunction = () => [
  { rel: "icon", type: "image/png", sizes: "32x32", href: favicon32 },
  { rel: "icon", type: "image/png", sizes: "16x16", href: favicon16 },
  { rel: "shortcut icon", href: faviconIco },
  { rel: "manifest", href: "/site.webmanifest.json" },
  { rel: "apple-touch-icon", href: icon512 },
  { rel: "apple-touch-icon", sizes: "180x180", href: icon180 },
  { rel: "apple-touch-icon", sizes: "512x512", href: icon512 },
  { rel: "stylesheet", href: globalStyles },
  {
    rel: "preload",
    href: interVariableWoff2,
    as: "font",
    type: "font/woff2",
    crossOrigin: "anonymous",
  },
];

export function Layout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <meta charSet="utf-8" />
        {/* cover: the app draws under the notch and home indicator and keeps its content out of them (safe-area padding in
            app/layout.tsx and styles/globals.css). resizes-content: Chrome shrinks the page above the keyboard. */}
        <meta
          name="viewport"
          content="width=device-width, initial-scale=1, viewport-fit=cover, interactive-widget=resizes-content"
        />
        <meta name="theme-color" content={THEME_COLOR.light} media="(prefers-color-scheme: light)" />
        <meta name="theme-color" content={THEME_COLOR.dark} media="(prefers-color-scheme: dark)" />
        <script dangerouslySetInnerHTML={{ __html: THEME_COLOR_SCRIPT }} />
        {/* Meta info for PWA */}
        {/* i18n-ignore: product name */}
        <meta name="application-name" content="Hercules" />
        <meta name="apple-mobile-web-app-capable" content="yes" />
        <meta name="apple-mobile-web-app-status-bar-style" content="default" />
        <meta name="apple-mobile-web-app-title" content={SITE_NAME} />
        <meta name="format-detection" content="telephone=no" />
        <meta name="mobile-web-app-capable" content="yes" />
        <Meta />
        <Links />
      </head>
      <body suppressHydrationWarning>
        <div id="context-menu-portal" />
        <div id="editor-portal" />
        <ThemeProvider themes={["light", "dark", "light-contrast", "dark-contrast", "custom"]} defaultTheme="system">
          {children}
        </ThemeProvider>
        <Scripts />
      </body>
    </html>
  );
}

export const meta: Route.MetaFunction = () => [
  { title: APP_TITLE },
  { name: "description", content: SITE_DESCRIPTION },
  { property: "og:title", content: APP_TITLE },
  {
    property: "og:description",
    content: SITE_DESCRIPTION,
  },
  {
    name: "keywords",
    content:
      "software development, plan, ship, software, accelerate, code management, release management, project management, work item tracking, agile, scrum, kanban, collaboration",
  },
];

// Root stays shell-thin: in SPA mode React Router server-builds only the root route, so
// everything imported here is evaluated in Node just to prerender the fallback index.html.
// Providers, the store layer, and app chrome belong in app/layout.tsx — never import them here.
export default function Root() {
  return <Outlet />;
}

// Prerendered into index.html, so it shows while the client waits for locales before hydrating.
export function HydrateFallback() {
  return (
    <div data-app-shell className="relative flex w-full items-center justify-center bg-canvas">
      {/* i18n-ignore: renders before locales load */}
      <LogoSpinner label="Loading" />
    </div>
  );
}

export function ErrorBoundary({ error }: Route.ErrorBoundaryProps) {
  // A stale chunk failure surfaces here as React Router's own wrapper error
  // (the failed dynamic import itself never reaches a window event) — recover
  // the same way entry.client.tsx does instead of just showing the error page.
  if (import.meta.env.PROD && isStaleAssetError(error)) recoverFromStaleAsset();

  // Rendered instead of the app shell (app/layout.tsx), so it takes the shell's size and safe-area padding itself.
  return (
    <div data-app-shell>
      <CustomErrorComponent error={error} />
    </div>
  );
}

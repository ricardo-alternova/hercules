/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback, useEffect, useRef } from "react";
import { observer } from "mobx-react";
import { useRouter, useSearchParams } from "next/navigation";
// plane imports
import type { TPageVersion } from "@plane/types";
import { useTranslation } from "@plane/i18n";
import { PAGE_NAVIGATION_PANE_TABS_LIST } from "../navigation-pane/tab-panels";
import { cn } from "@plane/utils";
// hooks
import { useQueryParams } from "@/hooks/use-query-params";
// plane web imports
import type { EPageStoreType } from "@/hooks/store";
// local imports
import { PAGE_NAVIGATION_PANE_VERSION_QUERY_PARAM, PAGE_NAVIGATION_PANE_WIDTH } from "../navigation-pane";
import type { TVersionEditorProps } from "./editor";
import { PageVersionsMainContent } from "./main-content";

type Props = {
  editorComponent: React.FC<TVersionEditorProps>;
  fetchVersionDetails: (pageId: string, versionId: string) => Promise<TPageVersion | undefined>;
  handleRestore: (descriptionHTML: string) => Promise<void>;
  pageId: string;
  restoreEnabled: boolean;
  storeType: EPageStoreType;
};

export const PageVersionsOverlay = observer(function PageVersionsOverlay(props: Props) {
  const { editorComponent, fetchVersionDetails, handleRestore, pageId, restoreEnabled, storeType } = props;
  // navigation
  const router = useRouter();
  const searchParams = useSearchParams();
  // query params
  const { updateQueryParams } = useQueryParams();
  // derived values
  const activeVersion = searchParams.get(PAGE_NAVIGATION_PANE_VERSION_QUERY_PARAM);
  const isOpen = !!activeVersion;
  // translation
  const { t } = useTranslation();
  // focus: move into the panel when a version opens, give it back to the control that opened it on close.
  // From a bookmarked URL, or once the opener has gone, the version's history row takes it, and when the
  // whole pane closed, the pane's open button.
  const panelRef = useRef<HTMLDivElement>(null);
  const returnFocusRef = useRef<HTMLElement | null>(null);
  const openPaneLabel = t("page_navigation_pane.open_button"); // nosemgrep: typescript.react.portability.i18next.i18next-key-format
  const lastVersionRef = useRef<string | null>(null);
  useEffect(() => {
    if (isOpen) {
      lastVersionRef.current = activeVersion;
      if (!returnFocusRef.current && document.activeElement instanceof HTMLElement)
        returnFocusRef.current = document.activeElement;
      panelRef.current?.focus({ preventScroll: true });
      return;
    }
    const opener = returnFocusRef.current;
    const version = lastVersionRef.current;
    returnFocusRef.current = null;
    lastVersionRef.current = null;
    if (!version) return;
    const fallback = () =>
      document.querySelector<HTMLElement>(
        `a[href*="${PAGE_NAVIGATION_PANE_VERSION_QUERY_PARAM}=${CSS.escape(version)}"]`
      ) ??
      Array.from(document.querySelectorAll<HTMLElement>(`button[aria-label="${CSS.escape(openPaneLabel)}"]`)).find(
        (button) => button.offsetParent !== null && !button.closest("[inert]")
      );
    const target = opener?.isConnected && opener !== document.body ? opener : fallback();
    target?.focus({ preventScroll: true });
  }, [isOpen, activeVersion, openPaneLabel]);

  const handleClose = useCallback(() => {
    const updatedRoute = updateQueryParams({
      paramsToRemove: [PAGE_NAVIGATION_PANE_VERSION_QUERY_PARAM],
    });
    router.push(updatedRoute);
  }, [router, updateQueryParams]);

  // Escape closes the open version, unless it comes from a menu or dialog opened inside the panel
  const handleKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== "Escape" || event.defaultPrevented || !isOpen) return;
    if (event.target instanceof Element && event.target.closest('[role="menu"], [role="dialog"], [role="listbox"]'))
      return;
    handleClose();
  };

  return (
    <div
      ref={panelRef}
      role="region"
      aria-label={t(PAGE_NAVIGATION_PANE_TABS_LIST.version_history.i18n_label)}
      tabIndex={-1}
      inert={!isOpen}
      onKeyDown={handleKeyDown}
      className={cn(
        "pointer-events-none absolute inset-0 z-[16] flex h-full w-full overflow-hidden bg-surface-1 opacity-0 transition-opacity outline-none md:w-[calc(100%-var(--pane-width))]",
        {
          "pointer-events-auto opacity-100": isOpen,
        }
      )}
      style={{ "--pane-width": `${PAGE_NAVIGATION_PANE_WIDTH}px` } as React.CSSProperties}
    >
      <PageVersionsMainContent
        activeVersion={activeVersion}
        editorComponent={editorComponent}
        fetchVersionDetails={fetchVersionDetails}
        handleClose={handleClose}
        handleRestore={handleRestore}
        pageId={pageId}
        restoreEnabled={restoreEnabled}
        storeType={storeType}
      />
    </div>
  );
});

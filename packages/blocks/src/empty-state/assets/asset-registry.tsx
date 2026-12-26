/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import React from "react";
import type {
  CompactAssetType,
  DetailedAssetType,
  HorizontalStackAssetType,
  IllustrationAssetType,
  VerticalStackAssetType,
} from "./asset-types";

type IllustrationComponent = React.ComponentType<{ className?: string }>;
type LazyIllustration = React.LazyExoticComponent<IllustrationComponent>;

/**
 * Wraps a named-export illustration module in a `React.lazy` boundary.
 *
 * Each illustration is heavy (full inline SVG markup), and the registries below reference ~50 of
 * them. Importing the registry statically would pull every illustration into whichever chunk an
 * empty-state component lands in, even though a given empty state renders exactly one. Lazily
 * importing each illustration keeps them in their own on-demand chunks so only the rendered asset
 * is fetched. The `loader` specifier MUST stay a string literal so the bundler can code-split it.
 */
const lazyIllustration = (
  loader: () => Promise<Record<string, IllustrationComponent>>,
  exportName: string
): LazyIllustration =>
  React.lazy(async () => {
    let module: Record<string, IllustrationComponent>;
    try {
      module = await loader();
    } catch (error) {
      console.error(`[EmptyState] Illustration "${exportName}" failed to load its chunk.`, error);
      return { default: (() => null) as IllustrationComponent };
    }
    const Illustration = module?.[exportName];
    // A missing module or export means the illustration chunk resolved to nothing (stale deploy,
    // blocked request). These assets are purely decorative, so degrade to rendering nothing rather
    // than letting React.lazy reject and tear down the empty state — and the page — around it.
    if (!Illustration) {
      console.error(`[EmptyState] Illustration "${exportName}" failed to resolve from its chunk.`);
      return { default: (() => null) as IllustrationComponent };
    }
    return { default: Illustration };
  });

// Horizontal Stack Asset Registry
export const HORIZONTAL_STACK_ASSETS: Record<HorizontalStackAssetType, LazyIllustration> = {
  activity: lazyIllustration(() => import("./horizontal-stack/activity"), "ActivityHorizontalStackIllustration"),
  comment: lazyIllustration(() => import("./horizontal-stack/comment"), "CommentHorizontalStackIllustration"),
  estimate: lazyIllustration(() => import("./horizontal-stack/estimate"), "EstimateHorizontalStackIllustration"),
  export: lazyIllustration(() => import("./horizontal-stack/export"), "ExportHorizontalStackIllustration"),
  label: lazyIllustration(() => import("./horizontal-stack/label"), "LabelHorizontalStackIllustration"),
  link: lazyIllustration(() => import("./horizontal-stack/link"), "LinkHorizontalStackIllustration"),
  members: lazyIllustration(() => import("./horizontal-stack/members"), "MembersHorizontalStackIllustration"),
  note: lazyIllustration(() => import("./horizontal-stack/note"), "NoteHorizontalStackIllustration"),
  page: lazyIllustration(() => import("./horizontal-stack/page"), "PageHorizontalStackIllustration"),
  priority: lazyIllustration(() => import("./horizontal-stack/priority"), "PriorityHorizontalStackIllustration"),
  project: lazyIllustration(() => import("./horizontal-stack/project"), "ProjectHorizontalStackIllustration"),
  "search-compact": lazyIllustration(() => import("./horizontal-stack/search"), "SearchHorizontalStackIllustration"),
  token: lazyIllustration(() => import("./horizontal-stack/token"), "TokenHorizontalStackIllustration"),
  unknown: lazyIllustration(() => import("./horizontal-stack/unknown"), "UnknownHorizontalStackIllustration"),
  webhook: lazyIllustration(() => import("./horizontal-stack/webhook"), "WebhookHorizontalStackIllustration"),
  "work-item": lazyIllustration(() => import("./horizontal-stack/work-item"), "WorkItemHorizontalStackIllustration"),
  widget: lazyIllustration(() => import("./horizontal-stack/widget"), "WidgetHorizontalStackIllustration"),
};

// Vertical Stack Asset Registry
export const VERTICAL_STACK_ASSETS: Record<VerticalStackAssetType, LazyIllustration> = {
  archive: lazyIllustration(() => import("./vertical-stack/archive"), "ArchiveVerticalStackIllustration"),
  "archived-cycle": lazyIllustration(
    () => import("./vertical-stack/archived-cycle"),
    "ArchivedCycleVerticalStackIllustration"
  ),
  "archived-module": lazyIllustration(
    () => import("./vertical-stack/archived-module"),
    "ArchivedModuleVerticalStackIllustration"
  ),
  "archived-work-item": lazyIllustration(
    () => import("./vertical-stack/archived-work-item"),
    "ArchivedWorkItemVerticalStackIllustration"
  ),
  changelog: lazyIllustration(() => import("./vertical-stack/changelog"), "ChangelogVerticalStackIllustration"),
  cycle: lazyIllustration(() => import("./vertical-stack/cycle"), "CycleVerticalStackIllustration"),
  draft: lazyIllustration(() => import("./vertical-stack/draft"), "DraftVerticalStackIllustration"),
  "error-404": lazyIllustration(() => import("./vertical-stack/404-error"), "Error404VerticalStackIllustration"),
  inbox: lazyIllustration(() => import("./vertical-stack/inbox"), "InboxVerticalStackIllustration"),
  "invalid-link": lazyIllustration(
    () => import("./vertical-stack/invalid-link"),
    "InvalidLinkVerticalStackIllustration"
  ),
  module: lazyIllustration(() => import("./vertical-stack/module"), "ModuleVerticalStackIllustration"),
  "no-access": lazyIllustration(() => import("./vertical-stack/no-access"), "NoAccessVerticalStackIllustration"),
  page: lazyIllustration(() => import("./vertical-stack/page"), "PageVerticalStackIllustration"),
  project: lazyIllustration(() => import("./vertical-stack/project"), "ProjectVerticalStackIllustration"),
  "server-error": lazyIllustration(
    () => import("./vertical-stack/server-error"),
    "ServerErrorVerticalStackIllustration"
  ),
  view: lazyIllustration(() => import("./vertical-stack/view"), "ViewVerticalStackIllustration"),
  "work-item": lazyIllustration(() => import("./vertical-stack/work-item"), "WorkItemVerticalStackIllustration"),
};

// Illustration Asset Registry
export const ILLUSTRATION_ASSETS: Record<IllustrationAssetType, LazyIllustration> = {
  inbox: lazyIllustration(() => import("./illustration/inbox"), "InboxIllustration"),
  search: lazyIllustration(() => import("./illustration/search"), "SearchIllustration"),
};

// Helper functions to get assets
export const getCompactAsset = (assetKey: CompactAssetType, className?: string): React.ReactNode => {
  const AssetComponent =
    HORIZONTAL_STACK_ASSETS[assetKey as HorizontalStackAssetType] ||
    ILLUSTRATION_ASSETS[assetKey as IllustrationAssetType];

  if (!AssetComponent) {
    console.warn(`Asset "${assetKey}" not found in compact asset registry`);
    return null;
  }

  return <AssetComponent className={className} />;
};

export const getDetailedAsset = (assetKey: DetailedAssetType, className?: string): React.ReactNode => {
  const AssetComponent =
    VERTICAL_STACK_ASSETS[assetKey as VerticalStackAssetType] || ILLUSTRATION_ASSETS[assetKey as IllustrationAssetType];

  if (!AssetComponent) {
    console.warn(`Asset "${assetKey}" not found in detailed asset registry`);
    return null;
  }

  return <AssetComponent className={className} />;
};

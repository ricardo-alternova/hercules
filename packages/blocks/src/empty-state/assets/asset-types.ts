/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Horizontal Stack Asset Types
export type HorizontalStackAssetType =
  | "activity"
  | "comment"
  | "estimate"
  | "export"
  | "label"
  | "link"
  | "members"
  | "note"
  | "page"
  | "priority"
  | "project"
  | "search-compact"
  | "token"
  | "unknown"
  | "webhook"
  | "work-item"
  | "widget";

// Vertical Stack Asset Types
export type VerticalStackAssetType =
  | "archive"
  | "archived-cycle"
  | "archived-module"
  | "archived-work-item"
  | "changelog"
  | "cycle"
  | "draft"
  | "error-404"
  | "inbox"
  | "invalid-link"
  | "module"
  | "no-access"
  | "page"
  | "project"
  | "server-error"
  | "view"
  | "work-item";

// Illustration Asset Types
export type IllustrationAssetType = "inbox" | "search";

// Combined Asset Types for Compact (uses horizontal + illustration)
export type CompactAssetType = HorizontalStackAssetType | IllustrationAssetType;

// Combined Asset Types for Detailed (uses vertical + illustration)
export type DetailedAssetType = VerticalStackAssetType | IllustrationAssetType;

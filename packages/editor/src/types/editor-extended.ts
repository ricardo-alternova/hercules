/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

export type IEditorExtensionOptions = unknown;

import type { TEmbedConfig } from "./issue-embed";

// embedHandler renders work-item embeds; without it the node is kept but not shown.
export type IEditorPropsExtended = { embedHandler?: TEmbedConfig } | undefined;

export type ICollaborativeDocumentEditorPropsExtended = unknown;

export type TExtendedEditorCommands = never;

export type TExtendedCommandExtraProps = unknown;

export type TExtendedEditorRefApi = unknown;

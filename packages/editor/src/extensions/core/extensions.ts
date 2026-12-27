/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { Extensions } from "@tiptap/core";
// types
import type { IEditorProps } from "@/types";
// local imports
import { WorkItemEmbedExtension } from "../work-item-embed";
import { WorkItemEmbedExtensionConfig } from "../work-item-embed/extension-config";

export type TCoreAdditionalExtensionsProps = Pick<
  IEditorProps,
  "disabledExtensions" | "flaggedExtensions" | "fileHandler" | "extendedEditorProps"
>;

export const CoreEditorAdditionalExtensions = (props: TCoreAdditionalExtensionsProps): Extensions => {
  const issueEmbed = props.extendedEditorProps?.embedHandler?.issue;
  // always in the schema, so a stored embed survives an edit even where it is not rendered
  return [issueEmbed ? WorkItemEmbedExtension(issueEmbed) : WorkItemEmbedExtensionConfig];
};

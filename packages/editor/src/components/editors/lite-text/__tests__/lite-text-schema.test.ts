/**
 * Copyright (c) 2026 the Hercules contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { CoreEditorAdditionalExtensions } from "@/extensions/core/extensions";
import type { ILiteTextEditorProps } from "@/types";
import { LiteTextEditorWithRef } from "../editor";

const wrapper = vi.hoisted(() => ({ props: undefined as ILiteTextEditorProps | undefined }));
vi.mock("@/components/editors/editor-wrapper", () => ({
  EditorWrapper: (props: ILiteTextEditorProps) => {
    wrapper.props = props;
    return null;
  },
}));

// the comment editor as the web mounts it: none of its own disabled extensions name the embed
describe("the comment editor's schema", () => {
  it("has no work-item embed node", () => {
    const props = {
      id: "comment",
      editable: true,
      initialValue: "<p>comment</p>",
      disabledExtensions: [],
      flaggedExtensions: [],
      fileHandler: {},
      mentionHandler: {},
      getEditorMetaData: () => ({ file_assets: [], user_mentions: [] }),
    } as unknown as ILiteTextEditorProps;
    renderToStaticMarkup(createElement(LiteTextEditorWithRef, props));
    const names = CoreEditorAdditionalExtensions({
      disabledExtensions: wrapper.props?.disabledExtensions ?? [],
      flaggedExtensions: [],
      fileHandler: undefined as never,
      extendedEditorProps: {},
    }).map((extension) => extension.name);
    expect(wrapper.props).toBeDefined();
    expect(names).not.toContain("issue-embed-component");
  });
});

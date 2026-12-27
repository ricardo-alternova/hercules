/**
 * Copyright (c) 2026 the Hercules contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import { CustomCalloutExtensionConfig } from "../callout/extension-config";
import { DEFAULT_CALLOUT_BLOCK_ATTRIBUTES } from "../callout/utils";

type TSerialize = (state: unknown, node: unknown) => void;

const markdownLogo = (attrs: Record<string, unknown>) => {
  const storage = CustomCalloutExtensionConfig.config.addStorage?.call({} as never) as {
    markdown: { serialize: TSerialize };
  };
  let written = "";
  const state = {
    write: (text: string) => (written += text),
    wrapBlock: () => {},
    renderContent: () => {},
    closeBlock: () => {},
  };
  storage.markdown.serialize(state, { attrs: { "data-logo-in-use": "emoji", ...attrs } });
  return written.split("\n")[0];
};

describe("callout emoji", () => {
  it("new callouts store no remote image URL", () => {
    expect(DEFAULT_CALLOUT_BLOCK_ATTRIBUTES["data-emoji-url"]).toBeUndefined();
  });

  it("Copy as Markdown writes the emoji without a URL and ignores an old stored URL", () => {
    expect(markdownLogo({ "data-emoji-unicode": "128161" })).toBe("> 💡");
    expect(
      markdownLogo({
        "data-emoji-unicode": "128204",
        "data-emoji-url": "https://cdn.jsdelivr.net/npm/emoji-datasource-apple/img/apple/64/1f4cc.png",
      })
    ).toBe("> 📌");
  });
});

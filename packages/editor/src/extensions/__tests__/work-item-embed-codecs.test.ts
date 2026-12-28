/**
 * Copyright (c) 2026 the Hercules contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { generateHTML, generateJSON } from "@tiptap/html/server";
import { describe, expect, it } from "vitest";
import { convertHTMLToMarkdown } from "@plane/utils";
import { createDocumentCodecs } from "../../helpers/document-codecs";
import { CoreEditorAdditionalExtensions } from "../core/extensions";

const EMBED =
  '<issue-embed-component entity_name="issue" entity_identifier="0b6c1c84-7a3e-4f6e-9d47-1f2a3b4c5d6e" ' +
  'project_identifier="ATL" workspace_identifier="w2-north"></issue-embed-component>';

const { convertHTMLDocumentToAllFormats } = createDocumentCodecs({ generateHTML, generateJSON });

describe("work-item embeds in stored documents", () => {
  it.each(["rich", "document"] as const)("the %s conversion keeps the embed and its attributes", (variant) => {
    const { description_html, description_json } = convertHTMLDocumentToAllFormats({
      document_html: ["<p>before</p>", EMBED, "<p>after</p>"].join(""),
      variant,
    });
    expect(description_html).toContain(
      '<issue-embed-component entity_identifier="0b6c1c84-7a3e-4f6e-9d47-1f2a3b4c5d6e"'
    );
    expect(description_html).toContain('project_identifier="ATL"');
    expect(description_html).toContain('workspace_identifier="w2-north"');
    expect(JSON.stringify(description_json)).toContain('"type":"issue-embed-component"');
  });
});

describe("work-item embeds in Copy markdown", () => {
  it("writes each readable embed as its own link and drops the rest", () => {
    const markdown = convertHTMLToMarkdown({
      description_html: ["<p>before</p>", EMBED, EMBED, EMBED.replace("0b6c1c84", "ffffffff"), "<p>after</p>"].join(""),
      metaData: {
        file_assets: [],
        user_mentions: [],
        work_item_embeds: [
          {
            id: "0b6c1c84-7a3e-4f6e-9d47-1f2a3b4c5d6e",
            label: "ATL work item",
            url: "http://localhost/w/projects/p/issues/i/",
          },
        ],
      },
    });
    const link = "[ATL work item](http://localhost/w/projects/p/issues/i/)";
    expect(markdown).toBe(["before", link, link, "after\n"].join("\n\n"));
  });
});

describe("work-item embeds in the comment editor", () => {
  it("leaves the embed node out of the schema when issue-embed is disabled", () => {
    const names = (disabledExtensions: ("issue-embed" | "image")[]) =>
      CoreEditorAdditionalExtensions({
        disabledExtensions,
        flaggedExtensions: [],
        fileHandler: undefined as never,
        extendedEditorProps: {},
      }).map((extension) => extension.name);
    expect(names(["issue-embed"])).toEqual([]);
    expect(names(["image"])).toEqual(["issue-embed-component"]);
  });
});

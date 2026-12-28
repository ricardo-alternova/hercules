/**
 * Copyright (c) 2026 the Hercules contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import type { ReactElement } from "react";
import { isResolvableWorkItemEmbed } from "@plane/utils";
import { nodeRenderers } from "@/lib/pdf/node-renderers";
import { resolveWorkItemEmbeds } from "@/services/pdf-export/work-item-embeds";

const ITEM = "0b6c1c84-7a3e-4f6e-9d47-1f2a3b4c5d6e";
const ATLAS = "11111111-1111-4111-8111-111111111111";
const BOREAL = "22222222-2222-4222-8222-222222222222";
const OTHER = "33333333-3333-4333-8333-333333333333";

const embed = (attrs: Record<string, string>) => ({ type: "issue-embed-component", attrs });
const doc = (...nodes: ReturnType<typeof embed>[]) => ({ type: "doc", content: [{ type: "paragraph" }, ...nodes] });

// the reader is in Atlas and Boreal; the item lives in Boreal, Other is not joined
const api = (requests: string[]) => async (url: string) => {
  requests.push(url);
  if (url === "/api/workspaces/w2-north/projects/")
    return [
      { id: ATLAS, identifier: "ATL", member_role: 15 },
      { id: BOREAL, identifier: "BOR", member_role: 15 },
      { id: OTHER, identifier: "OTH", member_role: null },
    ];
  if (url === `/api/workspaces/w2-north/projects/${BOREAL}/issues/${ITEM}/`)
    return { id: ITEM, project_id: BOREAL, sequence_id: 2, name: "Synthetic item" };
  throw { statusCode: 404 };
};

describe("live PDF work-item embeds", () => {
  it("resolves an embed by its id, even with a stale project key or none, into a link built from ids", async () => {
    const requests: string[] = [];
    const resolved = await resolveWorkItemEmbeds(
      api(requests),
      doc(embed({ entity_identifier: ITEM, project_identifier: "OLD" }), embed({ entity_identifier: ITEM })),
      "w2-north",
      ATLAS,
      "http://localhost:8080"
    );
    expect(resolved).toEqual([
      {
        id: ITEM,
        label: "BOR-2 Synthetic item",
        url: `http://localhost:8080/w2-north/projects/${BOREAL}/issues/${ITEM}/`,
      },
    ]);
    expect(requests).not.toContain(`/api/workspaces/w2-north/projects/${OTHER}/issues/${ITEM}/`);
  });

  it("makes no request for malformed or foreign embeds", async () => {
    const requests: string[] = [];
    const resolved = await resolveWorkItemEmbeds(
      api(requests),
      doc(
        embed({ entity_identifier: "../../../../../users/me" }),
        embed({ entity_identifier: "<b>x</b>" }),
        embed({ entity_identifier: ITEM, workspace_identifier: "elsewhere" })
      ),
      "w2-north",
      ATLAS,
      undefined
    );
    expect(resolved).toEqual([]);
    expect(requests).toEqual([]);
  });

  it("skips a project the reader has not joined, even when it is listed first and refuses the item", async () => {
    const requests: string[] = [];
    const get = async (url: string) => {
      requests.push(url);
      if (url === "/api/workspaces/w2-north/projects/")
        return [
          { id: OTHER, identifier: "OTH", member_role: null },
          { id: BOREAL, identifier: "BOR", member_role: 15 },
        ];
      if (url.includes(OTHER)) throw { statusCode: 403 };
      return api([])(url);
    };
    const resolved = await resolveWorkItemEmbeds(
      get,
      doc(embed({ entity_identifier: ITEM })),
      "w2-north",
      undefined,
      undefined
    );
    expect(resolved.map((item) => item.label)).toEqual(["BOR-2 Synthetic item"]);
    expect(requests.some((url) => url.includes(OTHER))).toBe(false);
  });

  it("prints a resolved embed as its link and leaves an unresolved one out", () => {
    // the element tree's text and link targets
    const flatten = (node: unknown): string =>
      typeof node === "string"
        ? node
        : Array.isArray(node)
          ? node.map(flatten).join(" ")
          : node && typeof node === "object" && "props" in node
            ? [
                (node as ReactElement<{ src?: string }>).props.src ?? "",
                flatten((node as ReactElement<{ children?: unknown }>).props.children),
              ].join(" ")
            : "";
    const render = (id: string) =>
      flatten(
        nodeRenderers["issue-embed-component"](embed({ entity_identifier: id }), [], {
          getKey: () => "k",
          metadata: { workItemEmbeds: [{ id: ITEM, label: "BOR-2 Synthetic item", url: "http://localhost/x" }] },
        })
      );
    expect(render(ITEM)).toContain("BOR-2 Synthetic item");
    expect(render(ITEM)).toContain("http://localhost/x");
    expect(render(OTHER)).not.toContain("Synthetic");
  });
});

// the one rule the web card, the web exports and the live PDF share
describe("isResolvableWorkItemEmbed", () => {
  it("accepts only a UUID item id in the current workspace or with no workspace stored", () => {
    expect(isResolvableWorkItemEmbed(ITEM, undefined, "w2-north")).toBe(true);
    expect(isResolvableWorkItemEmbed(ITEM.toUpperCase(), "w2-north", "w2-north")).toBe(true);
    expect(isResolvableWorkItemEmbed(ITEM, "elsewhere", "w2-north")).toBe(false);
    for (const id of [undefined, null, "", "ATL-2", "../../../../../users/me", `${ITEM}/`, `x${ITEM}`])
      expect(isResolvableWorkItemEmbed(id, "w2-north", "w2-north")).toBe(false);
  });
});

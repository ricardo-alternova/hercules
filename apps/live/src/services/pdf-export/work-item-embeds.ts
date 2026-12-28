/**
 * Copyright (c) 2026 the Hercules contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { PDFWorkItemEmbed, TipTapNode } from "@/lib/pdf/types";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

type TGet = (url: string) => Promise<unknown>;
type TProject = { id: string; identifier: string; member_role?: number | null };
type TItem = { id: string; project_id: string; sequence_id: number; name: string };

/**
 * Resolves the page's work-item embeds the way the web card does: only a UUID item id and the page's workspace, found by
 * id in the reader's projects (the page's project first) through the reader's own session. Each resolved embed becomes
 * the link «KEY-sequence name»; malformed, foreign, deleted and unreadable embeds are left out.
 */
export const resolveWorkItemEmbeds = async (
  get: TGet,
  doc: TipTapNode,
  workspaceSlug: string,
  projectId: string | undefined,
  origin: string | undefined
): Promise<PDFWorkItemEmbed[]> => {
  const embeds: Record<string, string | undefined>[] = [];
  const traverse = (node: TipTapNode) => {
    if (node.type === "issue-embed-component" && node.attrs)
      embeds.push(node.attrs as Record<string, string | undefined>);
    node.content?.forEach(traverse);
  };
  traverse(doc);
  const ids = [
    ...new Set(
      embeds
        .filter(
          (attrs) =>
            !!attrs.entity_identifier &&
            UUID.test(attrs.entity_identifier) &&
            (!attrs.workspace_identifier || attrs.workspace_identifier === workspaceSlug)
        )
        .map((attrs) => attrs.entity_identifier as string)
    ),
  ];
  if (ids.length === 0) return [];
  const slug = encodeURIComponent(workspaceSlug);
  const projects = ((await get(`/api/workspaces/${slug}/projects/`)) as TProject[]).filter((p) => !!p.member_role);
  const candidates = projects.toSorted((a, b) => Number(b.id === projectId) - Number(a.id === projectId));
  const resolved: PDFWorkItemEmbed[] = [];
  for (const id of ids) {
    for (const project of candidates) {
      // oxlint-disable-next-line no-await-in-loop -- one project at a time, stopping at the one that has the item
      const item = (await get(`/api/workspaces/${slug}/projects/${project.id}/issues/${id}/`).catch(
        (error: { statusCode?: number }) => error.statusCode
      )) as TItem | number | undefined;
      if (typeof item === "object") {
        resolved.push({
          id,
          label: `${project.identifier}-${item.sequence_id} ${item.name}`,
          url: origin ? `${origin}/${slug}/projects/${project.id}/issues/${id}/` : undefined,
        });
        break;
      }
      if (item !== 404) break;
    }
  }
  return resolved;
};

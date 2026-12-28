/**
 * Copyright (c) 2026 the Hercules contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

const WORK_ITEM_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * A work-item embed resolves only with a UUID item id and, when it names a workspace, the current one. The card, the
 * Markdown and HTML exports and the live PDF use this rule; anything else gets the notice or is left out, unrequested.
 */
export const isResolvableWorkItemEmbed = (
  itemId: string | null | undefined,
  embedWorkspaceSlug: string | null | undefined,
  workspaceSlug: string
): itemId is string =>
  !!itemId && WORK_ITEM_ID.test(itemId) && (!embedWorkspaceSlug || embedWorkspaceSlug === workspaceSlug);

// Copyright (c) 2026 the Hercules contributors
// SPDX-License-Identifier: AGPL-3.0-only
/* global expect, test, vi */

// Ruling 270: a work item's updated_at comes only from the server; a local store update (a count refresh, an
// optimistic edit) leaves it as the server sent it.
vi.mock("@/lib/store-context", () => ({
  rootStore: { projectRoot: { project: { getProjectIdentifierById: () => "CIN" } } },
}));
vi.mock("@/services/issue", () => ({ IssueService: vi.fn() }));

test("updateIssue keeps the server's updated_at; addIssue takes the server's newer one", async () => {
  const { IssueStore } = await import("./issue.store.ts");
  const store = new IssueStore();
  store.addIssue([{ id: "i", project_id: "p", sequence_id: 3, updated_at: "2026-12-25T11:36:00Z" }]);

  store.updateIssue("i", { attachment_count: 2 });
  expect(store.getIssueById("i")).toMatchObject({ attachment_count: 2, updated_at: "2026-12-25T11:36:00Z" });

  store.addIssue([{ id: "i", project_id: "p", sequence_id: 3, updated_at: "2026-12-31T09:00:00Z" }]);
  expect(store.getIssueById("i").updated_at).toBe("2026-12-31T09:00:00Z");
});

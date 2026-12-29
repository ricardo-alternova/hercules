// Copyright (c) 2026 the Hercules contributors
// SPDX-License-Identifier: AGPL-3.0-only
/* global expect, test, vi */

// SI-6: a failed upload is sent again only under the account that chose the file.
const service = vi.hoisted(() => ({
  createIssueAttachmentUpload: vi.fn(async () => ({ asset_id: "asset" })),
  finishIssueAttachmentUpload: vi.fn(),
  deleteIssueAttachment: vi.fn(),
}));
const account = vi.hoisted(() => ({ same: false }));
vi.mock("@/services/issue", () => ({
  // Called with new: the store gets the fake service.
  IssueAttachmentService: function IssueAttachmentService() {
    return service;
  },
}));
vi.mock("@/lib/session", () => ({ isSameAccount: async () => account.same }));

test("Retry under another account sends nothing; under the same account it uploads again", async () => {
  const { IssueAttachmentStore } = await import("./attachment.store.ts");
  const root = { issueDetail: {}, issues: { updateIssue: vi.fn() } };
  const store = new IssueAttachmentStore(root, "issue");
  service.finishIssueAttachmentUpload.mockRejectedValueOnce(undefined);
  const file = { name: "notes.txt", size: 12, type: "text/plain" };
  await expect(store.createAttachment("w", "p", "i", file)).rejects.toBeUndefined();
  const [row] = Object.values(store.attachmentsUploadStatusMap.i);
  expect(row.failed).toBe(true);

  await row.retry();
  expect(service.finishIssueAttachmentUpload).toHaveBeenCalledTimes(1);

  account.same = true;
  service.finishIssueAttachmentUpload.mockResolvedValueOnce({ id: "attachment" });
  await row.retry();
  expect(service.finishIssueAttachmentUpload).toHaveBeenCalledTimes(2);
  expect(store.attachments.i).toEqual(["attachment"]);
});

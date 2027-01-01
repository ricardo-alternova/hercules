/**
 * Copyright (c) 2026 the Hercules contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 */

import { Effect } from "effect";
import { beforeEach, describe, expect, it, vi } from "vitest";

const PAGE_ID = "11111111-1111-4111-8111-111111111111";

const mocks = vi.hoisted(() => ({
  doc: { contentJSON: { type: "doc", content: [] as unknown[] }, titleHTML: "" },
  pageService: {
    fetchDescriptionBinary: vi.fn(async () => Buffer.from([1])),
    fetchUserMentions: vi.fn(async () => [{ id: "u1", display_name: "member.w2" }]),
    fetchDetails: vi.fn(async () => ({ name: "" })),
    get: vi.fn(),
    getHeader: () => ({}),
  },
  render: vi.fn(async () => Buffer.from("%PDF-")),
}));
vi.mock("@/env", () => ({ env: { API_BASE_URL: "http://api.test" } }));
vi.mock("@plane/editor/server", () => ({ getAllDocumentFormatsFromDocumentEditorBinaryData: () => mocks.doc }));
vi.mock("@/services/page/handler", () => ({ getPageService: () => mocks.pageService }));
vi.mock("@/lib/pdf", () => ({ renderPlaneDocToPdfBuffer: mocks.render }));

const { PdfExportService, exportToPdf } = await import("@/services/pdf-export/pdf-export.service");

const run = (input: Partial<Parameters<typeof exportToPdf>[0]> = {}) =>
  Effect.runPromise(
    Effect.provide(
      exportToPdf({ pageId: PAGE_ID, workspaceSlug: "ws", cookie: "c", requestId: "r", noAssets: true, ...input }),
      PdfExportService.Default
    )
  );

const paragraph = (...content: unknown[]) => ({ type: "doc", content: [{ type: "paragraph", content }] });

beforeEach(() => {
  vi.clearAllMocks();
  mocks.doc = { contentJSON: paragraph({ type: "text", text: "plain" }), titleHTML: "" };
});

// Ruling 268 (2): the workspace roster is fetched only for a page that mentions someone.
describe("exportToPdf member names", () => {
  it("sends no members request for a page without a mention", async () => {
    await run();
    expect(mocks.pageService.fetchUserMentions).not.toHaveBeenCalled();
    expect(mocks.render).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({ metadata: expect.objectContaining({ userMentions: [] }) })
    );
  });

  it("fetches the roster for a mention nested in the page", async () => {
    mocks.doc.contentJSON = paragraph({
      type: "mention",
      attrs: { entity_name: "user_mention", entity_identifier: "u1" },
    });
    await run();
    expect(mocks.pageService.fetchUserMentions).toHaveBeenCalledWith("ws");
  });
});

// Ruling 270 clarity (5): the file is named after the page's title; page-<id>.pdf only when the title is empty.
describe("exportToPdf file name", () => {
  it("uses the page title", async () => {
    mocks.doc.titleHTML = "Borealis Handbook";
    expect((await run()).outputFileName).toBe("Borealis Handbook.pdf");
  });

  it("uses the page's name when the stored document has no title", async () => {
    mocks.pageService.fetchDetails.mockResolvedValueOnce({ name: "Borealis Handbook" });
    expect((await run()).outputFileName).toBe("Borealis Handbook.pdf");
  });

  it.each(["", "   "])("falls back to the page id for the empty title %j", async (title) => {
    mocks.doc.titleHTML = title;
    mocks.pageService.fetchDetails.mockResolvedValueOnce({ name: title });
    expect((await run()).outputFileName).toBe(`page-${PAGE_ID}.pdf`);
  });

  it("keeps a file name the caller chose", async () => {
    mocks.doc.titleHTML = "Borealis Handbook";
    expect((await run({ fileName: "chosen.pdf" })).outputFileName).toBe("chosen.pdf");
  });
});

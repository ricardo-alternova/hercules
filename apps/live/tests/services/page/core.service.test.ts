/**
 * Copyright (c) 2026 the Hercules contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 */

import { describe, expect, it, vi } from "vitest";

const ASSET_ID = "22222222-2222-4222-8222-222222222222";
const PROJECT_ID = "33333333-3333-4333-8333-333333333333";

vi.mock("@plane/logger", () => ({ logger: { info: vi.fn(), error: vi.fn(), warn: vi.fn(), debug: vi.fn() } }));
vi.mock("@/env", () => ({ env: { LIVE_SERVER_SECRET_KEY: "secret" } }));
// the real APIService pulls in unbuilt workspace packages; only its `get` and headers matter here
vi.mock("@/services/api.service", () => ({
  APIService: class {
    get = vi.fn();
    getHeader = () => ({ Cookie: "c" });
  },
}));

const { PageCoreService } = await import("@/services/page/core.service");

class Service extends PageCoreService {
  protected basePath = "/api/workspaces/ws/projects/p";
}

const service = () => {
  const s = new Service();
  const get = vi.spyOn(s, "get").mockResolvedValue({ status: 302, headers: { location: "http://storage/a" } } as never);
  return { s, get };
};

// Ruling 261: the asset path comes from the page's image src, and the request carries the live server's secret.
describe("PageCoreService.resolveImageAssetUrl", () => {
  it("asks the API for an asset id with the secret", async () => {
    const { s, get } = service();
    expect(await s.resolveImageAssetUrl("ws", ASSET_ID, PROJECT_ID)).toBe("http://storage/a");
    expect(get).toHaveBeenCalledWith(
      `/api/assets/v2/workspaces/ws/projects/${PROJECT_ID}/${ASSET_ID}/?disposition=inline`,
      expect.objectContaining({ headers: { Cookie: "c", "live-server-secret-key": "secret" } })
    );
  });

  it.each(["..", ".", "", "x/../y", `${ASSET_ID}/..`, "not-an-id"])(
    "sends no request for a source that is not an asset id: %j",
    async (src) => {
      const { s, get } = service();
      expect(await s.resolveImageAssetUrl("ws", src, PROJECT_ID)).toBeNull();
      expect(get).not.toHaveBeenCalled();
    }
  );
});

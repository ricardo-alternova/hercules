// Copyright (c) 2026 the Hercules contributors
// SPDX-License-Identifier: AGPL-3.0-only
/* global afterEach, beforeAll, describe, expect, test, vi */

// A deployment whose API has its own origin, separate from the web app's.
const API = "http://api.synthetic.test";
vi.mock("@plane/constants", () => ({ API_BASE_URL: "http://api.synthetic.test" }));
vi.mock("@plane/editor", () => ({ hasUnsyncedLiveChanges: () => false, storeLiveDocuments: async () => false }));

let session;
let unsaved;
const replace = vi.fn();
const answer = (status, body = {}) => Promise.resolve(new Response(JSON.stringify(body), { status }));

beforeAll(async () => {
  globalThis.window = { location: { href: "http://web.synthetic.test/w/browse/ATL-1/", replace } };
  globalThis.document = { activeElement: null, body: null };
  session = await import("./session.ts");
  unsaved = await import("./unsaved-work.ts");
  // A private screen is open, loaded for the owner.
  session.subscribeSession(() => undefined);
  session.setSessionAccount?.("owner");
});

afterEach(() => {
  vi.unstubAllGlobals();
  replace.mockClear();
  unsaved.clearUnsaved("description");
});

describe("session checks use the API origin", () => {
  test("another tab's sign-out polls the API origin and leaves", async () => {
    const fetch = vi.fn(() => answer(401));
    vi.stubGlobal("fetch", fetch);
    const otherTab = new BroadcastChannel("hercules-session");
    // oxlint-disable-next-line unicorn/require-post-message-target-origin -- BroadcastChannel has no target origin.
    otherTab.postMessage({ type: "signed-out" });
    await vi.waitFor(() => expect(replace).toHaveBeenCalledWith("/?signed_out=other_tab"));
    expect(fetch.mock.calls[0][0]).toBe(`${API}/api/users/me/`);
    otherTab.close();
  });
});

describe("unsaved text is sent again only under the account that typed it", () => {
  test("the same account may send it", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => answer(200, { id: "owner" }))
    );
    expect(await session.isSameAccount()).toBe(true);
    expect(replace).not.toHaveBeenCalled();
  });

  test("another account discards it and reloads the screen with the notice", async () => {
    const fetch = vi.fn(() => answer(200, { id: "member" }));
    vi.stubGlobal("fetch", fetch);
    unsaved.setUnsaved("description", async () => undefined);
    expect(await session.isSameAccount()).toBe(false);
    expect(fetch.mock.calls[0][0]).toBe(`${API}/api/users/me/`);
    await vi.waitFor(() =>
      expect(replace).toHaveBeenCalledWith("http://web.synthetic.test/w/browse/ATL-1/?signed_in=other_account")
    );
  });

  test("no answer in time means not now", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        (_url, init) =>
          new Promise((_resolve, reject) => init.signal.addEventListener("abort", () => reject(init.signal.reason)))
      )
    );
    const started = Date.now();
    expect(await session.isSameAccount()).toBe(false);
    expect(Date.now() - started).toBeLessThan(2000);
    expect(replace).not.toHaveBeenCalled();
  });
});

// Copyright (c) 2026 the Hercules contributors
// SPDX-License-Identifier: AGPL-3.0-only
/* global afterEach, beforeAll, describe, expect, test, vi */

// Sign-out across tabs and the sign-in dialog's triggers (SI-6). Each test loads the session module afresh.
vi.mock("@plane/constants", () => ({ API_BASE_URL: "http://api.synthetic.test" }));
const live = { pending: false, fails: false };
vi.mock("@plane/editor", () => ({
  hasUnsyncedLiveChanges: () => false,
  storeLiveDocuments: async () => {
    if (live.fails) throw new Error("synthetic live store failure");
    return live.pending;
  },
}));

const replace = vi.fn();
function HTMLElement() {}
const answer = (status, body = {}) => Promise.resolve(new Response(JSON.stringify(body), { status }));
const tabs = [];
let unsubscribe = [];

beforeAll(() => {
  globalThis.HTMLElement = HTMLElement;
  globalThis.window = { location: { href: "http://web.synthetic.test/w/browse/ATL-1/", replace } };
  globalThis.document = { activeElement: null, body: null };
});

// A private screen loaded for the owner, in a fresh module; earlier modules stop listening.
async function load() {
  unsubscribe.forEach((stop) => stop());
  vi.resetModules();
  const session = await import("./session.ts");
  const unsaved = await import("./unsaved-work.ts");
  unsubscribe = [session.subscribeSession(() => undefined)];
  session.setSessionAccount("owner");
  return { session, unsaved };
}

// Another tab of the same origin.
function otherTab() {
  const tab = new BroadcastChannel("hercules-session");
  tabs.push(tab);
  return tab;
}

afterEach(() => {
  vi.unstubAllGlobals();
  replace.mockClear();
  tabs.splice(0).forEach((tab) => tab.close());
  live.pending = false;
  live.fails = false;
});

describe("the sign-in dialog", () => {
  test("a 401 while checking who typed the text opens it", async () => {
    const { session } = await load();
    const seen = [];
    unsubscribe.push(session.subscribeSession((expired) => seen.push(expired)));
    vi.stubGlobal(
      "fetch",
      vi.fn(() => answer(401))
    );
    expect(await session.isSameAccount()).toBe(false);
    expect(session.isSessionExpired()).toBe(true);
    expect(seen).toEqual([true]);
  });

  test("with no private screen open, a 401 is left to the sign-in redirect", async () => {
    const { session } = await load();
    unsubscribe.splice(0).forEach((stop) => stop());
    expect(session.expireSession()).toBe(false);
    expect(session.isSessionExpired()).toBe(false);
  });
});

describe("another tab signs out", () => {
  const signOutElsewhere = async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => answer(401))
    );
    // oxlint-disable-next-line unicorn/require-post-message-target-origin -- BroadcastChannel has no target origin.
    otherTab().postMessage({ type: "signed-out" });
  };

  test("text this tab has not stored is reported as lost", async () => {
    const { unsaved } = await load();
    unsaved.setUnsaved("comment");
    await signOutElsewhere();
    await vi.waitFor(() => expect(replace).toHaveBeenCalledWith("/?signed_out=other_tab_unsaved"));
    unsaved.clearUnsaved("comment");
  });

  test.each([
    ["a page the live server has not stored", { pending: true }],
    ["a live store that failed", { fails: true }],
  ])("%s is reported as lost", async (_name, state) => {
    await load();
    Object.assign(live, state);
    const signingOut = otherTab();
    const ready = new Promise((resolve) => {
      signingOut.addEventListener("message", ({ data }) => data.type === "sign-out-ready" && resolve());
    });
    // oxlint-disable-next-line unicorn/require-post-message-target-origin -- BroadcastChannel has no target origin.
    signingOut.postMessage({ type: "sign-out-prepare", id: "synthetic" });
    await ready;
    await signOutElsewhere();
    await vi.waitFor(() => expect(replace).toHaveBeenCalledWith("/?signed_out=other_tab_unsaved"));
  });
});

describe("this tab signs out", () => {
  test("it waits for every tab that answered in time to finish storing", async () => {
    const { session } = await load();
    const quick = otherTab();
    const slow = otherTab();
    /* oxlint-disable unicorn/require-post-message-target-origin -- BroadcastChannel has no target origin. */
    quick.addEventListener("message", ({ data }) => {
      if (data.type !== "sign-out-prepare") return;
      quick.postMessage({ type: "sign-out-busy", id: data.id, tab: "quick" });
      setTimeout(() => quick.postMessage({ type: "sign-out-ready", id: data.id, tab: "quick" }), 20);
    });
    slow.addEventListener("message", ({ data }) => {
      if (data.type !== "sign-out-prepare") return;
      setTimeout(() => slow.postMessage({ type: "sign-out-busy", id: data.id, tab: "slow" }), 100);
      setTimeout(() => slow.postMessage({ type: "sign-out-ready", id: data.id, tab: "slow" }), 600);
    });
    /* oxlint-enable unicorn/require-post-message-target-origin */
    const started = Date.now();
    await session.prepareSignOut();
    expect(Date.now() - started).toBeGreaterThanOrEqual(550);
  });
});

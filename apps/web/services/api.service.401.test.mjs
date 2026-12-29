// Copyright (c) 2026 the Hercules contributors
// SPDX-License-Identifier: AGPL-3.0-only
/* global afterEach, expect, test, vi */
import { subscribeSession } from "@/lib/session";
import { APIService } from "./api.service";

class SyntheticService extends APIService {}
const unauthorized = () => Promise.reject(Object.assign(new Error("Unauthorized"), { response: { status: 401 } }));

afterEach(() => vi.unstubAllGlobals());

test("a 401 on a private screen opens the sign-in dialog; with none open it goes to sign-in", async () => {
  const replace = vi.fn();
  vi.stubGlobal("HTMLElement", function HTMLElement() {});
  vi.stubGlobal("document", { activeElement: null, body: null });
  vi.stubGlobal("window", { location: { pathname: "/w/browse/ATL-1/", search: "", replace } });
  const service = new SyntheticService("http://api.synthetic.test");
  const stop = subscribeSession(() => undefined);
  await expect(service.get("/api/users/me/", {}, { adapter: unauthorized })).rejects.toThrow();
  expect(replace).not.toHaveBeenCalled();
  stop();
  await expect(service.get("/api/users/me/", {}, { adapter: unauthorized })).rejects.toThrow();
  expect(replace).toHaveBeenCalledWith("/?next_path=%2Fw%2Fbrowse%2FATL-1%2F");
});

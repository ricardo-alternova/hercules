// Copyright (c) 2026 the Hercules contributors
// SPDX-License-Identifier: AGPL-3.0-only
import assert from "node:assert/strict";
import test from "node:test";
import { clearUnsaved, saveUnsaved, setUnsaved, whenSaved } from "./unsaved-work.ts";

test("a reload waits until all pending text is cleared", async () => {
  setUnsaved("description");
  setUnsaved("comment");
  let ready = false;
  const reload = whenSaved().then(() => {
    ready = true;
    return ready;
  });
  clearUnsaved("description");
  await Promise.resolve();
  assert.equal(ready, false);
  clearUnsaved("comment");
  await reload;
  assert.equal(ready, true);
});

test("saving retries descriptions and counts unsent comments", async () => {
  setUnsaved("description", async () => {
    clearUnsaved("description");
  });
  setUnsaved("comment");
  assert.equal(await saveUnsaved(), true);
  clearUnsaved("comment");
  assert.equal(await saveUnsaved(), false);
});

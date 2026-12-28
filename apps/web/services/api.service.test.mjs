// Copyright (c) 2026 the Hercules contributors
// SPDX-License-Identifier: AGPL-3.0-only
/* global describe, expect, test */
import { withIdempotencyKey } from "./api.service";

describe("create request idempotency", () => {
  test("sends the key in the header without adding it to the body", () => {
    const data = { name: "Synthetic issue", idempotency_key: "retry" };
    expect(withIdempotencyKey(data)).toEqual([
      { name: "Synthetic issue" },
      { headers: { "Idempotency-Key": "retry" } },
    ]);
    expect(data.idempotency_key).toBe("retry");
  });

  test("keeps an unkeyed request unchanged", () => {
    const body = { comment_html: "<p>Synthetic comment</p>" };
    expect(withIdempotencyKey(body)).toEqual([body, {}]);
  });
});

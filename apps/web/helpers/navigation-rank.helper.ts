/**
 * Copyright (c) 2026 the Hercules contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 */

// Plane's Stickies and Analytics sidebar rows stay stored for a return to Plane. A reorder in Hercules
// skips their ranks, so Plane never sees two entries with the same rank.
const HIDDEN_KEYS = ["stickies", "analytics"];

export const ranksSkippingHidden = (count: number, stored: Record<string, { sort_order: number } | undefined>) => {
  const taken = new Set(HIDDEN_KEYS.map((key) => stored[key]?.sort_order));
  const ranks: number[] = [];
  for (let rank = 0; ranks.length < count; rank++) if (!taken.has(rank)) ranks.push(rank);
  return ranks;
};

// A dragged entry's new rank is computed from its visible neighbours only. Move it toward the entry below
// until it no longer equals a hidden entry's stored rank. When the gap holds no further value, keep the
// midpoint: a tie with a hidden entry is harmless, while the entry below's rank would reorder the list.
export const rankAvoidingHidden = (
  rank: number,
  below: number,
  stored: Record<string, { sort_order: number } | undefined>
) => {
  const taken = new Set(HIDDEN_KEYS.map((key) => stored[key]?.sort_order));
  let free = rank;
  while (taken.has(free)) {
    const next = (free + below) / 2;
    if (next === free || next === below) return rank;
    free = next;
  }
  return free;
};

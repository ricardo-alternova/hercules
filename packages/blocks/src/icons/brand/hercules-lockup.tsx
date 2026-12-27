/**
 * Copyright (c) 2026 the Hercules contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { HerculesMark } from "./hercules-mark";

export function HerculesLockup({ className = "text-primary" }: { className?: string }) {
  return (
    <span className={`inline-flex items-center gap-2 ${className}`}>
      <HerculesMark className="size-6" />
      {/* i18n-ignore: product name */}
      <span className="text-h5-semibold tracking-[-0.01em]">Hercules</span>
    </span>
  );
}

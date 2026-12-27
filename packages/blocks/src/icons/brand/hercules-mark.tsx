/**
 * Copyright (c) 2026 the Hercules contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

export function HerculesMark({ className }: { className?: string }) {
  return (
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" aria-hidden="true" className={className}>
      <rect width="64" height="64" rx="14" fill="#5a45c2" />
      <g fill="#ffffff">
        <path d="M32 7c2.8 0 4.2 2.7 4.2 6.2V46l-1.7 10.5h-5L27.8 46V13.2C27.8 9.7 29.2 7 32 7z" />
        <path d="M8 22h48a2 2 0 0 1 2 2v1.6L54.5 29h-45L6 25.6V24a2 2 0 0 1 2-2z" />
        <rect x="12.5" y="15" width="5" height="17" rx="2.5" />
        <rect x="20.5" y="15" width="5" height="17" rx="2.5" />
        <rect x="38.5" y="15" width="5" height="17" rx="2.5" />
        <rect x="46.5" y="15" width="5" height="17" rx="2.5" />
        <path d="M20 49h24a2 2 0 0 1 2 2v1.2L44 54.5H20L18 52.2V51a2 2 0 0 1 2-2z" />
      </g>
    </svg>
  );
}

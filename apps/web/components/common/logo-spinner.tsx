/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { HerculesMark } from "@plane/blocks/icons";
import { useTranslation } from "@plane/i18n";

export function LogoSpinner({ label }: { label?: string }) {
  const { t } = useTranslation();
  return (
    <div className="flex items-center justify-center" role="status" aria-label={label ?? t("brand.web.loading")}>
      <HerculesMark className="size-10 motion-safe:animate-pulse" />
    </div>
  );
}

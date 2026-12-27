/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useTranslation } from "@plane/i18n";
export function MaintenanceMessage() {
  const { t } = useTranslation();
  return (
    <div className="flex flex-col gap-2.5">
      <h1 className="text-left text-h5-semibold text-primary">{t("brand.web.startup_error")}</h1>
      <span className="text-left text-body-sm-medium text-secondary">{t("brand.web.startup_error_details")}</span>
    </div>
  );
}

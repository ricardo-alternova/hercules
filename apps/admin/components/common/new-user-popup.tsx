/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useTranslation } from "@plane/i18n";
import { observer } from "mobx-react";
import Link from "next/link";
import { HerculesMark } from "@plane/blocks/icons";
// ui
import { Button } from "@makeplane/propel/components/button";
// hooks
import { useTheme } from "@/hooks/store";
// icons

export const NewUserPopup = observer(function NewUserPopup() {
  const { t } = useTranslation();
  // hooks
  const { isNewUserPopup, toggleNewUserPopup } = useTheme();

  if (!isNewUserPopup) return <></>;
  return (
    <div className="shadow-md absolute right-8 bottom-8 w-96 rounded-lg border border-subtle bg-surface-1 p-6">
      <div className="flex gap-4">
        <div className="grow">
          <div className="text-body-sm-semibold">Create workspace</div>
          <div className="py-2 text-body-xs-medium text-tertiary">{t("brand.admin.setup_done")}</div>
          <div className="flex items-center gap-4 pt-2">
            <Button
              variant="primary"
              size="md"
              stretch="auto"
              nativeButton={false}
              render={<Link href="/workspace/create" />}
              label="Create workspace"
            />
            <Button variant="secondary" size="md" stretch="auto" onClick={toggleNewUserPopup} label="Close" />
          </div>
        </div>
        <div className="flex shrink-0 items-center justify-center">
          <HerculesMark className="size-20" />
        </div>
      </div>
    </div>
  );
});

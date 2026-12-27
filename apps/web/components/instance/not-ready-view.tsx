/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useTranslation } from "@plane/i18n";
import { GOD_MODE_URL } from "@plane/constants";
// assets
import DefaultLayout from "@/layouts/default-layout";
import { HerculesLockup, HerculesMark } from "@plane/blocks/icons";
import { Button } from "@makeplane/propel/components/button";

export function InstanceNotReady() {
  const { t } = useTranslation();
  return (
    <DefaultLayout>
      <div className="relative z-10 flex h-screen w-screen overflow-hidden">
        <div className="flex h-full w-full flex-col items-center px-8 pt-6 pb-10">
          <div className="sticky top-0 flex w-full shrink-0 items-center justify-between gap-6">
            <HerculesLockup />
          </div>
          <div className="flex h-full w-full flex-col items-center justify-center gap-7">
            <div className="flex flex-col items-center gap-11">
              <HerculesMark className="size-16" />
              <div className="flex max-w-124 flex-col items-center gap-3">
                <h1 className="text-h2-semibold text-primary">{t("brand.web.welcome")}</h1>
                <p className="text-center text-body-md-regular text-secondary">
                  Set up your instance and create your first workspace to begin managing projects and work.
                </p>
              </div>
            </div>
            <div className="w-72">
              <Button
                variant="primary"
                size="lg"
                stretch="full"
                nativeButton={false}
                render={<a href={GOD_MODE_URL}>Get started</a>}
                label="Get started"
              />
            </div>
          </div>
        </div>
      </div>
    </DefaultLayout>
  );
}

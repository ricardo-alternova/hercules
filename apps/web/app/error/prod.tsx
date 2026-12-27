/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// plane imports
import { Button } from "@makeplane/propel/components/button";
import { EmptyStateDetailed } from "@plane/blocks/empty-state";
// layouts
import DefaultLayout from "@/layouts/default-layout";

// Production Error Component
interface ProdErrorComponentProps {
  onGoHome: () => void;
  onReload: () => void;
}

export function ProdErrorComponent({ onGoHome, onReload }: ProdErrorComponentProps) {
  return (
    <DefaultLayout>
      {/* The blocks illustration is themed through CSS tokens, so no theme lookup is needed here. */}
      <div className="size-full px-6">
        <EmptyStateDetailed
          align="center"
          assetKey="server-error"
          assetClassName="size-40"
          // i18n-ignore: the root error page can render before locales load
          title="Something went wrong"
          // i18n-ignore: the root error page can render before locales load
          description="Try reloading the page. If it keeps happening, ask your administrator to check the server logs."
          customButton={
            <div className="flex flex-col gap-4 sm:flex-row">
              <Button variant="primary" size="lg" stretch="auto" label="Reload" onClick={onReload} />
              <Button variant="secondary" size="lg" stretch="auto" label="Go to home" onClick={onGoHome} />
            </div>
          }
        />
      </div>
    </DefaultLayout>
  );
}

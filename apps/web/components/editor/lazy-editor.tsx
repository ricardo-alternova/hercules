/**
 * Copyright (c) 2026 the Hercules contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 */

import { lazy } from "react";
import { Skeleton } from "@plane/blocks/skeleton";
import { useTranslation } from "@plane/i18n";
import { cn } from "@plane/utils";
import { loadWhenOnline } from "@/lib/load-when-online";

// The editor (tiptap, yjs, highlight.js) loads where an editor renders, not with every list route.
// Offline it waits for the connection; a failed load reaches the error boundary, which reloads once for a stale deploy.
const loadEditor = () => loadWhenOnline(() => import("@plane/editor"));

export const LiteTextEditorWithRef = lazy(() => loadEditor().then((m) => ({ default: m.LiteTextEditorWithRef })));
export const RichTextEditorWithRef = lazy(() => loadEditor().then((m) => ({ default: m.RichTextEditorWithRef })));

// Stands in for the editor's first line while it loads: same box, announced as loading.
export function EditorLoading({ className }: { className?: string }) {
  const { t } = useTranslation();
  return (
    <Skeleton className={cn("min-h-6", className)} ariaLabel={t("brand.web.loading")}>
      <Skeleton.Item height="20px" width="100%" />
    </Skeleton>
  );
}

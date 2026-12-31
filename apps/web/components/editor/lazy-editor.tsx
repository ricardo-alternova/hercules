/**
 * Copyright (c) 2026 the Hercules contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 */

import { Component, lazy, Suspense, useLayoutEffect, useRef } from "react";
import type { ComponentType, ReactNode } from "react";
import { Button } from "@makeplane/propel/components/button";
import { Skeleton } from "@plane/blocks/skeleton";
import { useTranslation } from "@plane/i18n";
import { cn } from "@plane/utils";
import { loadWhenOnline } from "@/lib/load-when-online";
import { hasUnsavedInput, isStaleAssetError, recoverFromStaleAsset } from "@/lib/stale-asset-error";

// A React.lazy keeps its first failure, so Retry swaps in a fresh one that asks for the chunk again.
export function retryableLazy<P extends object>(load: () => Promise<ComponentType<P>>) {
  const make = () => lazy(() => loadWhenOnline(load).then((component) => ({ default: component })));
  let current = make();
  return {
    get Component() {
      return current;
    },
    retry: () => {
      current = make();
    },
  };
}

// The editor (tiptap, yjs, highlight.js) loads where an editor renders, not with every list route.
export const liteTextEditor = retryableLazy(() => import("@plane/editor").then((m) => m.LiteTextEditorWithRef));
export const richTextEditor = retryableLazy(() => import("@plane/editor").then((m) => m.RichTextEditorWithRef));

type TChunkBoxProps = {
  // The box while the chunk loads, and the size of the error that replaces it.
  loading: ReactNode;
  className?: string;
  retry: () => void;
  // Called on every render, so a Retry renders the fresh lazy component.
  children: () => ReactNode;
};

// A lazy chunk that fails to load shows the error and Retry in its own box; the rest of the page stays.
// When Retry fails too, a missing chunk means a new version replaced this one: reload once, unless that loses input.
export class ChunkBox extends Component<TChunkBoxProps, { failed: boolean; retried: boolean }> {
  state = { failed: false, retried: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error: unknown) {
    if (this.state.retried && isStaleAssetError(error) && !hasUnsavedInput()) recoverFromStaleAsset();
  }

  render() {
    if (this.state.failed)
      return (
        <ChunkError
          className={this.props.className}
          onRetry={() => {
            this.props.retry();
            this.setState({ failed: false, retried: true });
          }}
        />
      );
    return <Suspense fallback={this.props.loading}>{this.props.children()}</Suspense>;
  }
}

function ChunkError({ className, onRetry }: { className?: string; onRetry: () => void }) {
  const { t } = useTranslation();
  return (
    <div role="alert" className={cn("flex items-center gap-2 text-body-xs-regular text-secondary", className)}>
      <span>{t("brand.web.error_title")}</span>
      <Button
        variant="secondary"
        size="sm"
        stretch="auto"
        label={t("issue.attachment-upload.retry")}
        onClick={onRetry}
      />
    </div>
  );
}

// Stands in for the editor's first line while it loads: same box, announced as loading. An editable box takes
// focus (keys typed meanwhile are not accepted) and hands it to the editor once it mounts.
export function EditorLoading({
  className,
  lineHeight,
  focusable = false,
}: {
  // The editor container's classes (its padding), and the height of the editor's first line.
  className?: string;
  lineHeight: string;
  focusable?: boolean;
}) {
  const { t } = useTranslation();
  const box = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const node = box.current;
    return () => {
      const parent = node?.parentElement;
      if (!node || !parent) return;
      const hadFocus = document.activeElement === node;
      // The editor's first render is empty: hold the height until it (or the error) shows, so nothing below moves.
      const minHeight = parent.style.minHeight;
      parent.style.minHeight = `${parent.offsetHeight}px`;
      const settle = () => {
        const editor = parent.querySelector<HTMLElement>(".ProseMirror");
        if (!editor && !parent.querySelector('[role="alert"]')) return false;
        parent.style.minHeight = minHeight;
        if (hadFocus && editor?.isContentEditable) editor.focus();
        return true;
      };
      if (settle()) return;
      const observer = new MutationObserver(() => settle() && observer.disconnect());
      observer.observe(parent, { childList: true, subtree: true });
    };
  }, []);
  return (
    <div
      ref={box}
      tabIndex={focusable ? 0 : undefined}
      className="rounded-sm outline-none focus:ring-1 focus:ring-accent-strong"
    >
      <Skeleton className={cn("flex", className)} ariaLabel={t("brand.web.loading")}>
        <Skeleton.Item width="100%" height={lineHeight} className="bg-[color:var(--illustration-fill-tertiary)]" />
      </Skeleton>
    </div>
  );
}

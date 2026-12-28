/**
 * Copyright (c) 2026 the Hercules contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback, useRef } from "react";
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import {
  Dialog,
  DialogActions,
  DialogBody,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogHeading,
  DialogMain,
  DialogTitle,
} from "@makeplane/propel/components/dialog";

// One entry per browser that can install Hercules; each has a title and a steps key under brand.web.install.
const BROWSERS = ["chrome_desktop", "android", "ios", "macos", "firefox_android"] as const;

type Props = {
  isOpen: boolean;
  onClose: () => void;
};

/** How to install Hercules as an app in each supported browser. The browser does the installing; Hercules only explains. */
export function InstallHelpDialog({ isOpen, onClose }: Props) {
  const { t } = useTranslation();
  const title = t("brand.web.install.title");
  const closeRef = useRef<HTMLButtonElement>(null);
  // DialogContent passes this through to the Base UI popup.
  const popupFocus = { initialFocus: closeRef };
  // Overflow depends on the translation and viewport. Give keyboard users access to the scrollport when needed.
  const setScrollport = useCallback((body: HTMLDivElement | null) => {
    if (!body) return;
    const syncTabStop = () => {
      body.tabIndex = body.scrollHeight > body.clientHeight ? 0 : -1;
    };
    const observer = new ResizeObserver(syncTabStop);
    observer.observe(body);
    for (const child of body.children) observer.observe(child);
    syncTabStop();
    return () => observer.disconnect();
  }, []);
  const closeLabel = t("close"); // nosemgrep: typescript.react.portability.i18next.i18next-key-format
  return (
    <Dialog open={isOpen} onOpenChange={(open) => !open && onClose()}>
      {/* data-install-help: on short screens (a phone in landscape) globals.css moves the dialog up. */}
      <DialogContent size="sm" data-install-help {...popupFocus}>
        <DialogMain>
          <DialogHeader>
            <DialogHeading>
              <DialogTitle>{title}</DialogTitle>
            </DialogHeading>
          </DialogHeader>
          <DialogBody ref={setScrollport} role="region" aria-label={title}>
            {/* The description scrolls with the steps, so a short screen still shows them. */}
            <DialogDescription>{t("brand.web.install.description")}</DialogDescription>
            <dl className="mt-3 divide-y divide-subtle rounded-md border border-subtle">
              {BROWSERS.map((browser) => (
                <div key={browser} className="px-3 py-2.5">
                  <dt className="text-body-sm-medium text-primary">{t(`brand.web.install.${browser}_title`)}</dt>
                  <dd className="mt-0.5 text-body-sm-regular text-secondary">
                    {t(`brand.web.install.${browser}_steps`)}
                  </dd>
                </div>
              ))}
            </dl>
            <p className="mt-3 text-caption-md-regular text-tertiary">{t("brand.web.install.other")}</p>
          </DialogBody>
        </DialogMain>
        <DialogActions>
          <Button ref={closeRef} variant="primary" size="lg" stretch="auto" label={closeLabel} onClick={onClose} />
        </DialogActions>
      </DialogContent>
    </Dialog>
  );
}

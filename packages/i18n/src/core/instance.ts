/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import i18n from "i18next";
import { initReactI18next } from "react-i18next";
import ICU from "i18next-icu";
import resourcesToBackend from "i18next-resources-to-backend";
import { SUPPORTED_LANGUAGES, FALLBACK_LANGUAGE, LANGUAGE_STORAGE_KEY } from "../constants/language";
import { NAMESPACES, DEFAULT_NAMESPACE } from "../constants/namespaces";
// English is bundled, so a failed or slow locale load shows English instead of keys.
import accessibility from "../locales/en/accessibility.json";
import auth from "../locales/en/auth.json";
import automation from "../locales/en/automation.json";
import common from "../locales/en/common.json";
import cycle from "../locales/en/cycle.json";
import editor from "../locales/en/editor.json";
import emptyState from "../locales/en/empty-state.json";
import home from "../locales/en/home.json";
import module from "../locales/en/module.json";
import navigation from "../locales/en/navigation.json";
import notification from "../locales/en/notification.json";
import page from "../locales/en/page.json";
import powerK from "../locales/en/power-k.json";
import project from "../locales/en/project.json";
import projectSettings from "../locales/en/project-settings.json";
import settings from "../locales/en/settings.json";
import workItem from "../locales/en/work-item.json";
import workspace from "../locales/en/workspace.json";
import workspaceSettings from "../locales/en/workspace-settings.json";

import type { i18n as I18nInstance } from "i18next";

export const i18nInstance: I18nInstance = i18n.createInstance();

i18nInstance
  .use(ICU)
  .use(initReactI18next)
  .use(resourcesToBackend((language: string, namespace: string) => import(`../locales/${language}/${namespace}.json`)));

const initialLng =
  typeof window !== "undefined" ? localStorage.getItem(LANGUAGE_STORAGE_KEY) || FALLBACK_LANGUAGE : FALLBACK_LANGUAGE;

export const initPromise = i18nInstance
  .init({
    resources: {
      [FALLBACK_LANGUAGE]: {
        accessibility,
        auth,
        automation,
        common,
        cycle,
        editor,
        "empty-state": emptyState,
        home,
        module,
        navigation,
        notification,
        page,
        "power-k": powerK,
        project,
        "project-settings": projectSettings,
        settings,
        "work-item": workItem,
        workspace,
        "workspace-settings": workspaceSettings,
      },
    },
    lng: initialLng,
    fallbackLng: FALLBACK_LANGUAGE,
    supportedLngs: SUPPORTED_LANGUAGES.map((l) => l.value),
    ns: NAMESPACES,
    defaultNS: DEFAULT_NAMESPACE,
    // fallbackNS ensures all namespaces are searched for any key, so components
    // don't need to pass NAMESPACES to useTranslation (which triggers re-render cascades).
    fallbackNS: NAMESPACES.filter((ns) => ns !== DEFAULT_NAMESPACE),
    partialBundledLanguages: true,
    keySeparator: ".",
    nsSeparator: false,
    interpolation: { escapeValue: false },
    returnNull: false,
    returnEmptyString: false,
    // Pinned explicitly even though it's the default — i18next-icu intercepts the
    // format pipeline and returns raw objects regardless of this flag, so the runtime
    // guard in useTranslation is what actually prevents React crashes. Documenting
    // intent here so this isn't accidentally flipped.
    returnObjects: false,
    react: { useSuspense: false },
  })
  // Eagerly pre-load all namespaces for the initial language so they're cached
  // before any component renders. This prevents the re-render cascade that occurs
  // when react-i18next triggers concurrent async loads for unloaded namespaces.
  .then(() => i18nInstance.loadNamespaces(NAMESPACES));

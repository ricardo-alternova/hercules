/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useTranslation } from "@plane/i18n";
import { KeyOutline, MailOutline } from "@makeplane/propel/icons";
// types
import type {
  TCoreInstanceAuthenticationModeKeys,
  TGetBaseAuthenticationModeProps,
  TInstanceAuthenticationModes,
} from "@plane/types";
// assets
import giteaLogo from "@/app/assets/logos/gitea-logo.svg?url";
import githubLightModeImage from "@/app/assets/logos/github-black.png?url";
import githubDarkModeImage from "@/app/assets/logos/github-white.png?url";
import gitlabLogo from "@/app/assets/logos/gitlab-logo.svg?url";
import googleLogo from "@/app/assets/logos/google-logo.svg?url";
// components
import { EmailCodesConfiguration } from "@/components/authentication/email-config-switch";
import { GiteaConfiguration } from "@/components/authentication/gitea-config";
import { GithubConfiguration } from "@/components/authentication/github-config";
import { GitlabConfiguration } from "@/components/authentication/gitlab-config";
import { GoogleConfiguration } from "@/components/authentication/google-config";
import { PasswordLoginConfiguration } from "@/components/authentication/password-config-switch";

// Authentication methods
export function useCoreAuthenticationModesMap({
  disabled,
  updateConfig,
  resolvedTheme,
}: TGetBaseAuthenticationModeProps): Record<TCoreInstanceAuthenticationModeKeys, TInstanceAuthenticationModes> {
  const { t } = useTranslation();
  return {
    "unique-codes": {
      key: "unique-codes",
      name: "Unique codes",
      description: t("brand.admin.email_codes"),
      icon: <MailOutline className="h-6 w-6 p-0.5 text-tertiary" />,
      config: <EmailCodesConfiguration disabled={disabled} updateConfig={updateConfig} />,
      enabledConfigKey: "ENABLE_MAGIC_LINK_LOGIN",
    },
    "passwords-login": {
      key: "passwords-login",
      name: "Passwords",
      description: "Allow members to create accounts with passwords and use it with their email addresses to sign in.",
      icon: <KeyOutline className="h-6 w-6 p-0.5 text-tertiary" />,
      config: <PasswordLoginConfiguration disabled={disabled} updateConfig={updateConfig} />,
      enabledConfigKey: "ENABLE_EMAIL_PASSWORD",
    },
    google: {
      key: "google",
      name: "Google",
      description: t("brand.admin.google"),
      icon: <img src={googleLogo} height={20} width={20} alt="Google Logo" />,
      config: <GoogleConfiguration disabled={disabled} updateConfig={updateConfig} />,
      enabledConfigKey: "IS_GOOGLE_ENABLED",
    },
    github: {
      key: "github",
      name: "GitHub",
      description: t("brand.admin.github"),
      icon: (
        <img
          src={resolvedTheme === "dark" ? githubDarkModeImage : githubLightModeImage}
          height={20}
          width={20}
          alt="GitHub Logo"
        />
      ),
      config: <GithubConfiguration disabled={disabled} updateConfig={updateConfig} />,
      enabledConfigKey: "IS_GITHUB_ENABLED",
    },
    gitlab: {
      key: "gitlab",
      name: "GitLab",
      description: t("brand.admin.gitlab"),
      icon: <img src={gitlabLogo} height={20} width={20} alt="GitLab Logo" />,
      config: <GitlabConfiguration disabled={disabled} updateConfig={updateConfig} />,
      enabledConfigKey: "IS_GITLAB_ENABLED",
    },
    gitea: {
      key: "gitea",
      name: "Gitea",
      description: t("brand.admin.gitea"),
      icon: <img src={giteaLogo} height={20} width={20} alt="Gitea Logo" />,
      config: <GiteaConfiguration disabled={disabled} updateConfig={updateConfig} />,
      enabledConfigKey: "IS_GITEA_ENABLED",
    },
  };
}

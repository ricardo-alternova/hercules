/**
 * Copyright (c) 2026 the Hercules contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { observer } from "mobx-react";
import { Banner } from "@makeplane/propel/components/banner";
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
import { InputField } from "@makeplane/propel/components/input-field";
import { API_BASE_URL } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import { useInstance } from "@/hooks/store/use-instance";
import { useUser } from "@/hooks/store/user";
import {
  discardSession,
  isSessionExpired,
  isSessionLeaving,
  restoreSession,
  subscribeOtherTabSignIn,
  subscribeSession,
} from "@/lib/session";
import { AuthService } from "@/services/auth.service";

const authService = new AuthService();

// Who is signed in now, without the API client's 401 handling.
const signedInUserId = async (): Promise<string | undefined> => {
  const response = await fetch(`${API_BASE_URL}/api/users/me/`, { credentials: "include", cache: "no-store" });
  if (!response.ok) return undefined;
  const user = (await response.json()) as { id?: string };
  return user.id;
};

// Leaving drops the screen and the text in memory; sign-in brings the user back here.
const signInPath = () =>
  typeof window === "undefined"
    ? "/"
    : `/?next_path=${encodeURIComponent(window.location.pathname + window.location.search)}`;

/**
 * The session ended while a private screen was open. Signing in here keeps the screen, its editors and
 * the text in memory; a different account reloads the screen, which discards that text.
 */
export const SessionExpiredDialog = observer(function SessionExpiredDialog({
  onLeave,
}: {
  onLeave: (leaving: boolean) => void;
}) {
  const { t } = useTranslation();
  const { data: currentUser } = useUser();
  const { config } = useInstance();
  const passwordEnabled = !!config?.is_email_password_enabled;
  const codeEnabled = !!config?.is_magic_login_enabled && !!config?.is_smtp_configured;
  const [useEmailCode, setUseEmailCode] = useState(false);
  const [sentTo, setSentTo] = useState("");
  const [code, setCode] = useState("");
  const withCode = codeEnabled && (useEmailCode || !passwordEnabled);
  const hasMethod = passwordEnabled || codeEnabled;
  const submitting = useRef(false);
  const [isOpen, setIsOpen] = useState(isSessionExpired);
  const [email, setEmail] = useState("");
  const needsCode = withCode && (!sentTo || sentTo !== email);
  const [password, setPassword] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<"credentials" | "code" | "request">();

  useEffect(
    () =>
      subscribeSession((expired) => {
        if (isSessionLeaving()) onLeave(true);
        else setIsOpen(expired);
      }),
    [onLeave]
  );
  useEffect(() => {
    if (isOpen) setEmail(currentUser?.email ?? "");
  }, [isOpen, currentUser?.email]);

  // Same account: close and let pending saves retry. Another account: reload, dropping the text.
  const resume = useCallback(
    (userId: string, announce: boolean) => {
      if (userId !== currentUser?.id) {
        discardSession(window.location.href);
        return;
      }
      setPassword("");
      setCode("");
      setSentTo("");
      setUseEmailCode(false);
      setError(undefined);
      restoreSession(announce);
    },
    [currentUser?.id]
  );

  // Another tab signed in again.
  useEffect(
    () =>
      subscribeOtherTabSignIn(() => {
        void signedInUserId()
          .then((userId) => userId && resume(userId, false))
          .catch(() => undefined);
      }),
    [resume]
  );

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (submitting.current || !hasMethod) return;
    submitting.current = true;
    setIsSubmitting(true);
    setError(undefined);
    try {
      if (needsCode) {
        await authService.generateUniqueCode({ email });
        setSentTo(email);
        setCode("");
        return;
      }
      const { csrf_token: csrfToken } = await authService.requestCSRFToken();
      // The server answers with a redirect; the cookie is set without leaving this page.
      const fields = new URLSearchParams({ csrfmiddlewaretoken: csrfToken, email });
      fields.set(withCode ? "code" : "password", withCode ? code : password);
      await fetch(`${API_BASE_URL}/auth/${withCode ? "magic-sign-in" : "sign-in"}/`, {
        method: "POST",
        credentials: "include",
        redirect: "manual",
        body: fields,
      });
      const userId = await signedInUserId();
      if (userId) resume(userId, true);
      else setError(withCode ? "code" : "credentials");
    } catch {
      setError("request");
    } finally {
      submitting.current = false;
      setIsSubmitting(false);
    }
  };

  return (
    <Dialog open={isOpen} onOpenChange={() => undefined}>
      <DialogContent size="sm">
        <form onSubmit={(event) => void handleSubmit(event)}>
          <DialogMain>
            <DialogHeader>
              <DialogHeading>
                <DialogTitle>{t("auth.session-expired.title")}</DialogTitle>
              </DialogHeading>
            </DialogHeader>
            <DialogBody>
              <DialogDescription>{t("auth.session-expired.description")}</DialogDescription>
              {error && (
                <div className="mt-3">
                  <Banner
                    role="alert"
                    placement="inline"
                    variant="danger"
                    title={
                      error === "credentials"
                        ? t("auth.session-expired.invalid")
                        : error === "code"
                          ? t("auth.session-expired.invalid-code")
                          : t("auth.session-expired.try-again")
                    }
                  />
                </div>
              )}
              {hasMethod && (
                <div className="mt-4 space-y-3">
                  <InputField
                    size="lg"
                    orientation="vertical"
                    label={t("auth.common.email.label")}
                    id="session-email"
                    name="email"
                    type="email"
                    autoComplete="username"
                    value={email}
                    disabled={isSubmitting}
                    onChange={(event) => {
                      setEmail(event.target.value);
                      setSentTo("");
                      setCode("");
                    }}
                  />
                  {withCode ? (
                    !needsCode && (
                      <InputField
                        size="lg"
                        orientation="vertical"
                        label={t("auth.session-expired.code")}
                        id="session-code"
                        name="code"
                        inputMode="numeric"
                        autoComplete="one-time-code"
                        value={code}
                        onChange={(event) => setCode(event.target.value)}
                      />
                    )
                  ) : (
                    <InputField
                      size="lg"
                      orientation="vertical"
                      label={t("auth.common.password.label")}
                      id="session-password"
                      name="password"
                      type="password"
                      autoComplete="current-password"
                      value={password}
                      onChange={(event) => setPassword(event.target.value)}
                    />
                  )}
                  {passwordEnabled && codeEnabled && (
                    <button
                      type="button"
                      className="text-caption-md-regular text-accent-secondary underline"
                      disabled={isSubmitting}
                      onClick={() => {
                        setUseEmailCode(!useEmailCode);
                        setError(undefined);
                      }}
                    >
                      {withCode ? t("auth.common.password.label") : t("auth.session-expired.use-code")}
                    </button>
                  )}
                </div>
              )}
              <p className="mt-3 text-caption-md-regular text-tertiary">
                {/* oxlint-disable-next-line jsx-a11y/prefer-tag-over-role -- This action removes the expired session before navigating. */}
                <button type="button" role="link" className="underline" onClick={() => discardSession(signInPath())}>
                  {t("auth.session-expired.leave")}
                </button>{" "}
                {t("auth.session-expired.leave-warning")}
              </p>
            </DialogBody>
          </DialogMain>
          {hasMethod && (
            <DialogActions>
              <Button
                type="submit"
                variant="primary"
                size="lg"
                stretch="auto"
                label={needsCode ? t("auth.session-expired.use-code") : t("auth.session-expired.submit")}
                loading={isSubmitting}
                disabled={!email || (!needsCode && !(withCode ? code : password)) || isSubmitting}
              />
            </DialogActions>
          )}
        </form>
      </DialogContent>
    </Dialog>
  );
});

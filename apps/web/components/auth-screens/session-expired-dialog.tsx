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
  OTHER_ACCOUNT_PARAM,
  discardSession,
  focusBeforeExpiry,
  isSessionExpired,
  isSessionLeaving,
  restoreSession,
  setSessionAccount,
  subscribeOtherTabSignIn,
  subscribeSession,
  switchAccount,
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

// Focus after a same-account sign-in: where it was when the session ended, else the description.
const focusAfterSignIn = () => focusBeforeExpiry() ?? document.querySelector<HTMLElement>(".ProseMirror");

// DialogContent passes this on to Base UI's Dialog.Popup, whose finalFocus Propel's types leave out.
const popupFocus: Record<string, unknown> = { finalFocus: focusAfterSignIn };

// Read once after a reload as a different account, then dropped from the address.
const takeOtherAccountNotice = () => {
  if (typeof window === "undefined") return false;
  const url = new URL(window.location.href);
  if (!url.searchParams.has(OTHER_ACCOUNT_PARAM)) return false;
  url.searchParams.delete(OTHER_ACCOUNT_PARAM);
  window.history.replaceState(window.history.state, "", url);
  return true;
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
  const [otherAccountNotice, setOtherAccountNotice] = useState(takeOtherAccountNotice);

  // Text on this screen belongs to this account; retries check it is still the one signed in.
  useEffect(() => setSessionAccount(currentUser?.id), [currentUser?.id]);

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
        void switchAccount();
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
    <>
      {otherAccountNotice && (
        <div className="fixed inset-x-4 top-4 z-30 mx-auto max-w-lg">
          <Banner
            role="status"
            placement="inline"
            variant="info"
            title={t("auth.session-expired.other-account")}
            dismissLabel={t("issue.attachment-upload.dismiss")}
            onDismiss={() => setOtherAccountNotice(false)}
          />
        </div>
      )}
      <Dialog open={isOpen} onOpenChange={() => undefined}>
        <DialogContent size="sm" {...popupFocus}>
          {/* contents: the body scrolls inside the dialog and the actions stay in view on a short screen */}
          <form className="contents" onSubmit={(event) => void handleSubmit(event)}>
            <DialogMain>
              <DialogHeader>
                <DialogHeading>
                  <DialogTitle>{t("auth.session-expired.title")}</DialogTitle>
                </DialogHeading>
              </DialogHeader>
              <DialogBody tabIndex={0}>
                {hasMethod && <DialogDescription>{t("auth.session-expired.description")}</DialogDescription>}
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
                          description={t("auth.common.unique_code.paste_code")}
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
                        {withCode ? t("auth.session-expired.use-password") : t("auth.session-expired.use-code")}
                      </button>
                    )}
                  </div>
                )}
                {hasMethod ? (
                  <p className="mt-3 text-caption-md-regular text-tertiary">
                    <button
                      type="button"
                      // oxlint-disable-next-line jsx-a11y/prefer-tag-over-role -- This action removes the expired session before navigating.
                      role="link"
                      className="underline"
                      onClick={() => discardSession(signInPath())}
                    >
                      {t("auth.session-expired.leave")}
                    </button>{" "}
                    {t("auth.session-expired.leave-warning")}
                  </p>
                ) : (
                  <p className="text-body-sm-regular text-secondary">{t("auth.session-expired.leave-warning")}</p>
                )}
              </DialogBody>
            </DialogMain>
            <DialogActions>
              {hasMethod ? (
                <Button
                  type="submit"
                  variant="primary"
                  size="lg"
                  stretch="auto"
                  label={needsCode ? t("auth.session-expired.send-code") : t("auth.session-expired.submit")}
                  loading={isSubmitting}
                  disabled={!email || (!needsCode && !(withCode ? code : password)) || isSubmitting}
                />
              ) : (
                <Button
                  type="button"
                  variant="primary"
                  size="lg"
                  stretch="auto"
                  label={t("auth.session-expired.leave")}
                  onClick={() => discardSession(signInPath())}
                />
              )}
            </DialogActions>
          </form>
        </DialogContent>
      </Dialog>
    </>
  );
});

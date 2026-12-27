// Signing in, and the gate in front of the app: nothing else renders (or
// calls the API) until the backend has said this account may use it.
import { Suspense, useEffect, useState, type FormEvent, type ReactNode } from "react";
import { track } from "../analytics";
import { api, ApiError, unwrap } from "../api/client";
import {
  dropLink,
  finishLinkSignIn,
  refreshSignIn,
  resendVerification,
  useAuth,
  USES_FIREBASE,
} from "../auth";
import { errorText, useT, type Key } from "../i18n";
import { homeHref, showcaseHref, useAt } from "../router";
import { Showcase } from "../showcase/LazyShowcase";
import { authMessage } from "./authMessage";
import { EmailForm } from "./EmailForm";
import { EmailInput } from "./EmailInput";
import { GoogleButton } from "./GoogleButton";
import { Landing } from "./Landing";
import { LegalLinks } from "./LegalLinks";
import { SiteHeader } from "./SiteHeader";

export function SignInGate({ children }: { children: ReactNode }) {
  const t = useT();
  const state = useAuth((s) => s.state);
  const setAllowed = useAuth((s) => s.setAllowed);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  // Which of the two the sign-in page was opened for.
  const [signingIn, setSigningIn] = useState<"in" | "up" | null>(() =>
    location.hash === "#/signup" ? "up" : location.hash === "#/signin" ? "in" : null,
  );
  const showcase = useAt(showcaseHref);
  const email = state.status === "signed_in" ? state.email : null;
  const allowed = state.status === "signed_in" ? state.allowed : null;

  useEffect(() => {
    if (email === null || allowed !== null) return;
    let live = true;
    setError("");
    void (async () => {
      try {
        unwrap(await api.GET("/api/me"));
        if (live) setAllowed(true);
      } catch (e) {
        if (!live) return;
        if (e instanceof ApiError && e.status === 403) setAllowed(false);
        else if (!(e instanceof ApiError && e.status === 401)) setError(errorText(e));
      }
    })();
    return () => {
      live = false;
    };
  }, [email, allowed, attempt, setAllowed]);

  if (state.status === "loading") return <Centered>{t("loading")}</Centered>;
  if (state.status === "signed_out") {
    if (signingIn || state.link) {
      return (
        <SignInPage
          error={state.link === "failed" ? t("auth_link_bad") : state.error}
          confirming={state.link === "confirm"}
          creating={signingIn === "up"}
          onBack={() => {
            if (state.link) dropLink();
            if (["#/signup", "#/signin"].includes(location.hash)) location.replace(homeHref);
            setSigningIn(null);
          }}
          onCancelLink={() => {
            dropLink();
            setSigningIn("in");
          }}
        />
      );
    }
    // To the sign-in page, ready to create an account.
    const signUp = () => {
      location.hash = homeHref;
      setSigningIn("up");
    };
    if (showcase) {
      return (
        <Suspense fallback={null}>
          <Showcase onExit={() => (location.hash = homeHref)} onSignUp={signUp} />
        </Suspense>
      );
    }
    return (
      <Landing
        onEnter={() => setSigningIn("in")}
        onSignUp={signUp}
        onShowcase={() => (location.hash = showcaseHref)}
      />
    );
  }
  if (state.allowed === true) return <>{children}</>;
  if (state.allowed === false) return <NoAccess email={state.email} />;
  return (
    <Centered>
      {error ? (
        <>
          <p className="signin__error" role="alert">
            {error}
          </p>
          <button className="button" onClick={() => setAttempt((n) => n + 1)}>
            {t("try_again")}
          </button>
        </>
      ) : (
        t("loading")
      )}
    </Centered>
  );
}

function Centered({ children }: { children: ReactNode }) {
  return (
    <main className="signin">
      <div className="signin__card">{children}</div>
    </main>
  );
}

function SignInPage({
  error,
  creating: startCreating,
  confirming,
  onBack,
  onCancelLink,
}: {
  error?: string;
  /** Opened by a sign-in link: only its email address is needed. */
  confirming: boolean;
  creating: boolean;
  onBack: () => void;
  /** Leave the sign-in link, for the ordinary sign-in. */
  onCancelLink: () => void;
}) {
  const t = useT();
  const signIn = useAuth((s) => s.signIn);
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [creating, setCreating] = useState(startCreating);
  useEffect(() => {
    if (creating && !confirming) track("signup_started");
  }, [creating, confirming]);

  const submit = async (e?: FormEvent) => {
    e?.preventDefault();
    setBusy(true);
    await signIn(email);
    setBusy(false);
  };

  let helpKey: Key = creating ? "signup_help" : "signin_help";
  let switchKey: Key = creating ? "have_account" : "no_account";
  if (confirming) [helpKey, switchKey] = ["link_confirm", "link_cancel"];

  return (
    <div className="signin-page">
      <SiteHeader home={homeHref} onHome={onBack} />
      <Centered>
        <h1 className="signin__brand">FlowUI</h1>
        <p className="signin__help">{t(helpKey)}</p>
        {confirming ? (
          <ConfirmEmail />
        ) : USES_FIREBASE ? (
          <>
            <GoogleButton
              label={creating ? t("signup_google") : t("signin_google")}
              disabled={busy}
              onClick={() => void submit()}
            />
            <div className="signin__or">{t("signin_or")}</div>
            <EmailForm creating={creating} />
          </>
        ) : (
          <form className="signin__form" onSubmit={(e) => void submit(e)}>
            <EmailInput autoFocus value={email} onChange={setEmail} />
            <button className="button button--primary" disabled={busy || !email.includes("@")}>
              {creating ? t("signup_create") : t("signin_dev")}
            </button>
            <small className="signin__note">{t("signin_dev_note")}</small>
          </form>
        )}
        {error && (
          <p className="signin__error" role="alert">
            {error}
          </p>
        )}
        {/* Google and the emailed link make an account from either wording;
            this words the page, and offers a password to those signing in. */}
        <button
          type="button"
          className="signin__link"
          onClick={() => (confirming ? onCancelLink() : setCreating(!creating))}
        >
          {t(switchKey)}
        </button>
        <LegalLinks intro={t("legal_signup")} />
      </Centered>
    </div>
  );
}

// A sign-in link opened where it wasn't asked for (another browser or device).
function ConfirmEmail() {
  const t = useT();
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await finishLinkSignIn(email.trim());
    } catch (err) {
      // Here a refused address means it isn't the one the link was sent to.
      const other = (err as { code?: string }).code === "auth/invalid-email";
      setError(other ? t("auth_link_email") : authMessage(err));
    }
    setBusy(false);
  };
  return (
    <form className="signin__form" onSubmit={(e) => void submit(e)}>
      <EmailInput autoFocus value={email} onChange={setEmail} />
      <button className="button button--primary" disabled={busy}>
        {t("signin_dev")}
      </button>
      {error && (
        <p className="signin__error" role="alert">
          {error}
        </p>
      )}
    </form>
  );
}

// The server refuses an account until its email is verified.
function NoAccess({ email }: { email: string }) {
  const t = useT();
  const signOut = useAuth((s) => s.signOut);
  const [note, setNote] = useState("");
  const resend = async () => {
    try {
      await resendVerification();
      setNote(t("verify_sent"));
    } catch (e) {
      setNote(authMessage(e));
    }
  };
  return (
    <Centered>
      <h1 className="signin__brand">{t("noaccess_title")}</h1>
      <p className="signin__help">{t("noaccess_help", { email })}</p>
      {USES_FIREBASE && (
        <>
          <button className="button button--primary" onClick={() => void refreshSignIn()}>
            {t("verify_done")}
          </button>
          <button className="signin__link" onClick={() => void resend()}>
            {t("verify_resend")}
          </button>
          {note && (
            <p className="signin__note" role="status">
              {note}
            </p>
          )}
        </>
      )}
      <button className="button" onClick={() => void signOut()}>
        {t("sign_out")}
      </button>
    </Centered>
  );
}

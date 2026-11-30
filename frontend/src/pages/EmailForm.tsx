// Email and password: signing in, creating an account, resetting a password.
import { useState, type FormEvent } from "react";
import { resetPassword, signInWithEmail, signUpWithEmail } from "../auth";
import { useT } from "../i18n";
import { authMessage } from "./authMessage";

/** The password rule set in the Firebase console. */
const MIN_PASSWORD = 10;

export function EmailForm({ creating }: { creating: boolean }) {
  const t = useT();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");

  const run = async (what: () => Promise<void>) => {
    setBusy(true);
    setError("");
    setNote("");
    try {
      await what();
    } catch (err) {
      setError(authMessage(err));
    }
    setBusy(false);
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void run(() => (creating ? signUpWithEmail : signInWithEmail)(email.trim(), password));
  };

  return (
    <form className="signin__form" onSubmit={submit}>
      <input
        type="email"
        autoComplete="email"
        required
        value={email}
        placeholder={t("signin_email_ph")}
        aria-label={t("signin_email_ph")}
        onChange={(e) => setEmail(e.target.value)}
      />
      <input
        type="password"
        autoComplete={creating ? "new-password" : "current-password"}
        required
        minLength={creating ? MIN_PASSWORD : undefined}
        value={password}
        placeholder={t("password_ph")}
        aria-label={t("password_ph")}
        onChange={(e) => setPassword(e.target.value)}
      />
      {creating && (
        <small className="signin__note">{t("password_rule", { n: MIN_PASSWORD })}</small>
      )}
      <button className="button button--primary" disabled={busy}>
        {creating ? t("signup_create") : t("signin_dev")}
      </button>
      {!creating && (
        <button
          type="button"
          className="signin__link"
          disabled={busy || !email.includes("@")}
          onClick={() =>
            void run(async () => {
              await resetPassword(email.trim());
              // The same whether or not the account exists.
              setNote(t("reset_sent"));
            })
          }
        >
          {t("reset_password")}
        </button>
      )}
      {note && <small className="signin__note">{note}</small>}
      {error && (
        <p className="signin__error" role="alert">
          {error}
        </p>
      )}
    </form>
  );
}

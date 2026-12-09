// Signing in or up with an emailed link, or, for an account that has set one,
// with its password.
import { useState, type FormEvent } from "react";
import { sendSignInLink, signInWithEmail } from "../auth";
import { useLanguage, useT } from "../i18n";
import { authMessage } from "./authMessage";
import { EmailInput } from "./EmailInput";

export function EmailForm({ creating }: { creating: boolean }) {
  const t = useT();
  const language = useLanguage((s) => s.language);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [wantsPassword, setWantsPassword] = useState(false);
  const [sentTo, setSentTo] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // A new account has no password yet.
  const withPassword = wantsPassword && !creating;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      if (withPassword) {
        await signInWithEmail(email.trim(), password);
      } else {
        await sendSignInLink(email.trim(), language);
        setSentTo(email.trim());
      }
    } catch (err) {
      setError(authMessage(err));
    }
    setBusy(false);
  };

  if (sentTo) {
    return (
      <div className="signin__form">
        <p className="signin__help" role="status">
          {t("link_sent", { email: sentTo })}
        </p>
        <button type="button" className="signin__link" onClick={() => setSentTo("")}>
          {t("link_again")}
        </button>
      </div>
    );
  }
  return (
    <form className="signin__form" onSubmit={(e) => void submit(e)}>
      <EmailInput value={email} onChange={setEmail} />
      {withPassword && (
        <input
          type="password"
          autoComplete="current-password"
          required
          value={password}
          placeholder={t("password_ph")}
          aria-label={t("password_ph")}
          onChange={(e) => setPassword(e.target.value)}
        />
      )}
      <button className="button button--primary" disabled={busy}>
        {withPassword ? t("signin_dev") : t("link_send")}
      </button>
      {!withPassword && <small className="signin__note">{t("link_note")}</small>}
      {!creating && (
        <button
          type="button"
          className="signin__link"
          onClick={() => {
            setWantsPassword(!wantsPassword);
            setError("");
          }}
        >
          {withPassword ? t("use_link") : t("use_password")}
        </button>
      )}
      {error && (
        <p className="signin__error" role="alert">
          {error}
        </p>
      )}
    </form>
  );
}

// The Account page's password: optional, set once signed in. Sign-in by emailed
// link and Google work without one.
import { useState, type FormEvent } from "react";
import { setPassword, USES_FIREBASE, useAuth } from "../auth";
import { useT } from "../i18n";
import { authMessage } from "./authMessage";

/** The password rule set in the Firebase console. */
const MIN_PASSWORD = 10;

export function PasswordRow() {
  const t = useT();
  const state = useAuth((s) => s.state);
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState("");
  if (!USES_FIREBASE || state.status !== "signed_in" || !state.email.includes("@")) return null;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await setPassword(value);
      setSaved(true);
      setOpen(false);
      setValue("");
    } catch (err) {
      setError(authMessage(err));
    }
    setBusy(false);
  };

  return (
    <section className="settings__row">
      <div>
        <h2 className="settings__label">{t("password_ph")}</h2>
        <p className="home__help">{saved ? t("password_saved") : t("password_help")}</p>
        {error && (
          <p className="signin__error" role="alert">
            {error}
          </p>
        )}
      </div>
      {open ? (
        <form className="signin__form settings__password" onSubmit={(e) => void submit(e)}>
          {/* So password managers file it under the right account. */}
          <input type="email" autoComplete="username" value={state.email} readOnly hidden />
          <input
            type="password"
            autoComplete="new-password"
            required
            autoFocus
            minLength={MIN_PASSWORD}
            value={value}
            placeholder={t("password_new")}
            aria-label={t("password_new")}
            onChange={(e) => setValue(e.target.value)}
          />
          <small className="signin__note">{t("password_rule", { n: MIN_PASSWORD })}</small>
          <button className="button button--primary" disabled={busy}>
            {t("password_save")}
          </button>
        </form>
      ) : (
        <button
          type="button"
          className="button"
          onClick={() => {
            setOpen(true);
            setSaved(false);
          }}
        >
          {t("password_set")}
        </button>
      )}
    </section>
  );
}

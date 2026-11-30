// Deleting your account: what goes is spelled out, and a word typed to confirm.
import { useState, type FormEvent } from "react";
import { api, ApiError, unwrap } from "../api/client";
import { removeSignIn, useAuth } from "../auth";
import { errorText, useT } from "../i18n";
import { landingHref } from "../router";
import { hasPlan, useBilling } from "../store/billing";

const WORD = "DELETE";

interface Loses {
  collections: number;
  shared: number;
}

export function DeleteAccount() {
  const t = useT();
  const billing = useBilling((s) => s.billing);
  const signOut = useAuth((s) => s.signOut);
  const [loses, setLoses] = useState<Loses | null>(null);
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const open = async () => {
    setError("");
    try {
      const all = unwrap(await api.GET("/api/collections"));
      const own = all.filter((c) => c.your_role === "owner");
      setLoses({
        collections: own.length,
        shared: own.filter((c) => c.member_count > 1).length,
      });
    } catch (e) {
      setError(errorText(e));
    }
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (typed !== WORD) return;
    setBusy(true);
    setError("");
    try {
      unwrap(await api.DELETE("/api/me", { body: { confirm: WORD } }));
    } catch (err) {
      const stale = err instanceof ApiError && err.body.error.context?.reason === "stale_sign_in";
      setError(stale ? t("delete_account_stale") : errorText(err));
      setBusy(false);
      return;
    }
    try {
      await removeSignIn();
    } catch {
      alert(t("delete_account_signin_left"));
    }
    location.hash = landingHref;
    await signOut();
  };

  const subscribed = hasPlan(billing);
  return (
    <section className="delete-account">
      <h2>{t("delete_account")}</h2>
      {loses ? (
        <form className="delete-account__box" onSubmit={(e) => void submit(e)}>
          <p>{t("delete_account_intro")}</p>
          <ul>
            <li>{t("delete_account_collections", { n: loses.collections })}</li>
            {loses.shared > 0 && <li>{t.n("delete_account_shared", loses.shared)}</li>}
            {billing && billing.balance > 0 && (
              <li>{t("delete_account_credits", { n: billing.balance })}</li>
            )}
            {subscribed && <li>{t("delete_account_plan")}</li>}
          </ul>
          <label>
            {t("delete_account_type", { word: WORD })}
            <input value={typed} autoComplete="off" onChange={(e) => setTyped(e.target.value)} />
          </label>
          <div className="billing__row">
            <button className="button delete-account__go" disabled={busy || typed !== WORD}>
              {t("delete_account_go")}
            </button>
            <button type="button" className="button" disabled={busy} onClick={() => setLoses(null)}>
              {t("cancel")}
            </button>
          </div>
        </form>
      ) : (
        <button type="button" className="button" onClick={() => void open()}>
          {t("delete_account")}
        </button>
      )}
      {error && (
        <p className="signin__error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}

// Adding the other way to reach an account: an email to a phone account (to be
// invited to collections), or a phone number to an email one.
import { useState, type FormEvent } from "react";
import { addEmail, linkedPhone, USES_FIREBASE, useAuth } from "../auth";
import { useT } from "../i18n";
import { authMessage } from "./authMessage";
import { PhoneForm } from "./PhoneForm";

export function AccountContacts() {
  const t = useT();
  const state = useAuth((s) => s.state);
  const [email, setEmail] = useState("");
  const [note, setNote] = useState("");
  const [linking, setLinking] = useState(false);
  if (!USES_FIREBASE || state.status !== "signed_in") return null;
  const phoneOnly = !state.email.includes("@");
  const phone = linkedPhone();

  const add = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await addEmail(email.trim());
      setNote(t("email_link_sent"));
    } catch (err) {
      setNote(authMessage(err));
    }
  };

  return (
    <>
      <h2>{t("account_title")}</h2>
      <p>{state.email}</p>
      {phoneOnly ? (
        <form className="signin__form" onSubmit={(e) => void add(e)}>
          <p className="billing__hint">{t("add_email_help")}</p>
          <input
            type="email"
            required
            value={email}
            placeholder={t("signin_email_ph")}
            aria-label={t("signin_email_ph")}
            onChange={(e) => setEmail(e.target.value)}
          />
          <button className="button">{t("add_email")}</button>
          {note && <small className="signin__note">{note}</small>}
        </form>
      ) : phone ? (
        <p>
          {phone}
          {note && <small className="signin__note"> {note}</small>}
        </p>
      ) : linking ? (
        <PhoneForm
          link
          onDone={() => {
            setNote(t("phone_added"));
            setLinking(false);
          }}
        />
      ) : (
        <button className="button" onClick={() => setLinking(true)}>
          {t("add_phone")}
        </button>
      )}
    </>
  );
}

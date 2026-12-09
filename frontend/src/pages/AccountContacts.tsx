// For an account made by phone number: adding an email, which it needs to sign
// in again (there is no sign-in by phone).
import { useState, type FormEvent } from "react";
import { addEmail, USES_FIREBASE, useAuth } from "../auth";
import { useT } from "../i18n";
import { authMessage } from "./authMessage";
import { EmailInput } from "./EmailInput";

export function AccountContacts() {
  const t = useT();
  const state = useAuth((s) => s.state);
  const [email, setEmail] = useState("");
  const [note, setNote] = useState("");
  if (!USES_FIREBASE || state.status !== "signed_in" || state.email.includes("@")) return null;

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
      <form className="signin__form" onSubmit={(e) => void add(e)}>
        <p className="billing__hint">{t("add_email_help")}</p>
        <EmailInput value={email} onChange={setEmail} />
        <button className="button">{t("add_email")}</button>
        {note && <small className="signin__note">{note}</small>}
      </form>
    </>
  );
}

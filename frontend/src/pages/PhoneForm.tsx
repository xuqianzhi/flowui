// A phone number, then the code texted to it.
import { useState, type FormEvent } from "react";
import { sendCode } from "../auth";
import { useT } from "../i18n";
import { authMessage } from "./authMessage";

export function PhoneForm({ link = false, onDone }: { link?: boolean; onDone?: () => void }) {
  const t = useT();
  const [phone, setPhone] = useState("+1");
  const [code, setCode] = useState("");
  const [confirm, setConfirm] = useState<((code: string) => Promise<void>) | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const button = e.currentTarget.querySelector("button")!;
    setBusy(true);
    setError("");
    try {
      if (confirm) {
        await confirm(code.trim());
        onDone?.();
      } else {
        const check = await sendCode(phone.replace(/[^+\d]/g, ""), button, link);
        setConfirm(() => check);
      }
    } catch (err) {
      setError(authMessage(err));
    }
    setBusy(false);
  };

  return (
    <form className="signin__form" onSubmit={(e) => void submit(e)}>
      {confirm ? (
        <input
          inputMode="numeric"
          autoComplete="one-time-code"
          required
          autoFocus
          value={code}
          placeholder={t("code_ph")}
          aria-label={t("code_ph")}
          onChange={(e) => setCode(e.target.value)}
        />
      ) : (
        <input
          type="tel"
          autoComplete="tel"
          required
          value={phone}
          placeholder={t("phone_ph")}
          aria-label={t("phone_ph")}
          onChange={(e) => setPhone(e.target.value)}
        />
      )}
      <button className="button button--primary" disabled={busy}>
        {confirm ? t("code_check") : t("code_send")}
      </button>
      {!confirm && <small className="signin__note">{t("phone_note")}</small>}
      {error && (
        <p className="signin__error" role="alert">
          {error}
        </p>
      )}
    </form>
  );
}

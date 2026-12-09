import { useT } from "../i18n";

export function EmailInput({
  value,
  onChange,
  autoFocus,
}: {
  value: string;
  onChange: (value: string) => void;
  autoFocus?: boolean;
}) {
  const t = useT();
  return (
    <input
      type="email"
      autoComplete="email"
      required
      autoFocus={autoFocus}
      value={value}
      placeholder={t("signin_email_ph")}
      aria-label={t("signin_email_ph")}
      onChange={(e) => onChange(e.target.value)}
    />
  );
}

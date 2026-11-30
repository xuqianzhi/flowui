// The terms, refund and privacy pages (public/*.html), in a new tab.
import { useT } from "../i18n";

export function LegalLinks({ intro }: { intro: string }) {
  const t = useT();
  const link = (href: string, text: string) => (
    <a href={href} target="_blank" rel="noreferrer">
      {text}
    </a>
  );
  return (
    <p className="billing__hint legal-links">
      {intro} {link("/terms.html", t("legal_terms"))} · {link("/refunds.html", t("legal_refunds"))} ·{" "}
      {link("/privacy.html", t("legal_privacy"))}
    </p>
  );
}

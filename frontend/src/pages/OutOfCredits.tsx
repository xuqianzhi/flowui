// Shown when something was refused for lack of credits.
import { useT } from "../i18n";
import { billingHref } from "../router";
import { useBilling } from "../store/billing";

export function OutOfCredits() {
  const t = useT();
  const short = useBilling((s) => s.short);
  const dismiss = useBilling((s) => s.dismissShort);
  const ownerPays = useBilling((s) => s.ownerPays);
  const status = useBilling((s) => s.billing?.status);
  if (!short) return null;
  return (
    <div className="paywall" role="dialog" aria-modal="true" aria-labelledby="paywall-title">
      <div className="paywall__card">
        <h2 id="paywall-title">{t("paywall_title")}</h2>
        <p>
          {t.language === "en"
            ? short.message
            : short.context?.trial_only === "true"
              ? t("paywall_trial")
              : t("paywall_needs", { n: short.context?.needed ?? "" })}
        </p>
        {ownerPays ? (
          // Buying credits yourself wouldn't help.
          <p className="billing__hint">{t("paywall_owner")}</p>
        ) : (
          status !== "active" &&
          status !== "trialing" && <p className="billing__hint">{t("paywall_discount")}</p>
        )}
        <div className="billing__row">
          {!ownerPays && (
            <a className="button button--primary" href={billingHref} onClick={dismiss}>
              {t("paywall_get")}
            </a>
          )}
          <button className="button" onClick={dismiss}>
            {t("cancel")}
          </button>
        </div>
      </div>
    </div>
  );
}

/** The balance, leading to the account page. */
export function BalanceChip() {
  const t = useT();
  const billing = useBilling((s) => s.billing);
  if (!billing) return null;
  return (
    <a className="balance-chip" href={billingHref}>
      {t.n("credits", billing.balance, { n: billing.balance.toLocaleString() })}
    </a>
  );
}

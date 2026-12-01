// Shown when something was refused for lack of credits, or by the plan.
import type { ReactNode } from "react";
import { useT } from "../i18n";
import { billingHref } from "../router";
import { useBilling } from "../store/billing";

export function OutOfCredits() {
  const t = useT();
  const short = useBilling((s) => s.short);
  const ownerPays = useBilling((s) => s.ownerPays);
  const status = useBilling((s) => s.billing?.status);
  if (!short) return null;
  if (short.code === "plan_limit") {
    const { what, resolution, kind, limit, yours } = short.context ?? {};
    // An editor can't upgrade for the owner.
    const theirs = ownerPays || yours === "false";
    const lacking = () => {
      if (what) return t("plan_no_model", { what });
      if (resolution) return t("plan_no_resolution", { what: resolution });
      const full = kind === "project" ? "plan_full_project" : "plan_full_collection";
      return t(full, { n: limit ?? "" });
    };
    return (
      <Paywall title={t("plan_limit_title")} action={theirs ? null : t("plan_see")}>
        <p>{t.language === "en" ? short.message : lacking()}</p>
        {theirs && <p className="billing__hint">{t("plan_owner_upgrade")}</p>}
      </Paywall>
    );
  }
  return (
    <Paywall title={t("paywall_title")} action={ownerPays ? null : t("paywall_get")}>
      <p>
        {t.language === "en"
          ? short.message
          : t("paywall_needs", { n: short.context?.needed ?? "" })}
      </p>
      {ownerPays ? (
        // Buying credits yourself wouldn't help.
        <p className="billing__hint">{t("paywall_owner")}</p>
      ) : (
        status !== "active" &&
        status !== "trialing" && <p className="billing__hint">{t("paywall_discount")}</p>
      )}
    </Paywall>
  );
}

/** The dialog over a refused request. `action`: its button to the account
    page (null: none). */
function Paywall({
  title,
  action,
  children,
}: {
  title: string;
  action: string | null;
  children: ReactNode;
}) {
  const t = useT();
  const dismiss = useBilling((s) => s.dismissShort);
  return (
    <div className="paywall" role="dialog" aria-modal="true" aria-labelledby="paywall-title">
      <div className="paywall__card">
        <h2 id="paywall-title">{title}</h2>
        {children}
        <div className="billing__row">
          {action && (
            <a className="button button--primary" href={billingHref} onClick={dismiss}>
              {action}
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

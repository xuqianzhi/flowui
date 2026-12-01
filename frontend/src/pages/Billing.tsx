// Your plan and credits: what's left, what was spent, buying more, and (for a
// phone sign-up) adding an email.
import { useEffect, useState } from "react";
import { api, unwrap } from "../api/client";
import type { CheckoutItem, CreditLine } from "../api/types";
import { errorText, useLanguage, useT, type Key } from "../i18n";
import { hasPlan, toStripe, useBilling } from "../store/billing";
import { AccountContacts } from "./AccountContacts";
import { DeleteAccount } from "./DeleteAccount";
import { LegalLinks } from "./LegalLinks";
import { PlanCards, usePrices } from "./Plans";

const REASONS: Record<string, Key> = {
  free: "credit_free",
  trial: "credit_trial",
  plan: "credit_plan",
  topup: "credit_topup",
  admin: "credit_admin",
  charge: "credit_charge",
  refund: "credit_refund",
  refunded: "credit_refunded",
  disputed: "credit_refunded",
  ended: "credit_ended",
};

export function Billing({ paid }: { paid: boolean }) {
  const t = useT();
  const language = useLanguage((s) => s.language);
  const billing = useBilling((s) => s.billing);
  const models = useBilling((s) => s.models);
  const refresh = useBilling((s) => s.refresh);
  const prices = usePrices();
  const [lines, setLines] = useState<CreditLine[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    let live = true;
    const load = async () => {
      await refresh();
      try {
        const rows = unwrap(await api.GET("/api/billing/ledger"));
        if (live) setLines(rows);
      } catch (e) {
        if (live) setError(errorText(e));
      }
    };
    void load();
    // Just back from paying: Stripe tells the server a moment later.
    const timer = paid ? setInterval(() => void load(), 3000) : undefined;
    const stop = setTimeout(() => clearInterval(timer), 30_000);
    return () => {
      live = false;
      clearInterval(timer);
      clearTimeout(stop);
    };
  }, [paid, refresh]);

  const buy = async (item: CheckoutItem | "portal") => {
    setError("");
    try {
      await toStripe(item);
    } catch (e) {
      setError(errorText(e));
    }
  };

  const refill = async () => {
    setError("");
    try {
      useBilling.setState({ billing: unwrap(await api.POST("/api/billing/refill")) });
      setLines(unwrap(await api.GET("/api/billing/ledger")));
    } catch (e) {
      setError(errorText(e));
    }
  };

  // Paid up: what the top-up discount takes (the server decides the price).
  const subscribed = billing?.status === "active" || billing?.status === "trialing";
  const planned = hasPlan(billing);
  // The card marked "Your plan": the subscription's, or Free.
  const currentCard = () => {
    if (planned) return billing?.plan;
    return billing?.rules.id === "free" ? "free" : null;
  };
  const day = (iso: string) => new Date(iso).toLocaleDateString(language);

  return (
    <main className="home__page">
      <div className="home__inner billing">
        <h1>{t("billing_title")}</h1>
        {paid && (
          <p className="billing__notice" role="status">
            {t("billing_paid")}
          </p>
        )}
        {error && (
          <p className="signin__error" role="alert">
            {error}
          </p>
        )}
        {billing?.status === "past_due" && (
          <p className="billing__notice billing__notice--warn" role="alert">
            {t("billing_past_due")}{" "}
            <button className="button" onClick={() => void buy("portal")}>
              {t("billing_manage")}
            </button>
          </p>
        )}

        {billing && (
          <>
            <p className="billing__balance">
              <strong>{billing.balance.toLocaleString()}</strong>{" "}
              {t.n("credit_word", billing.balance)}
              {billing.free_balance > 0 && (
                <small>{t("billing_free_credits", { n: billing.free_balance })}</small>
              )}
            </p>
            {billing.rules.id === "free" && billing.free_monthly && (
              <p>{t("billing_free_renews")}</p>
            )}
            {/* No subscription, yet Starter's rules: held credits keep them. */}
            {!subscribed && billing.rules.id === "starter" && (
              <p>{t("billing_keeps_starter")}</p>
            )}
            {billing.admin_refill > 0 && (
              <div className="billing__admin">
                <p>{t("billing_admin", { n: billing.admin_refill })}</p>
                <button className="button button--primary" onClick={() => void refill()}>
                  {t("billing_refill", { n: billing.admin_refill })}
                </button>
              </div>
            )}
            {billing.free_text_limit > 0 && (
              <p>
                {t("billing_free", {
                  text: billing.free_text_limit - billing.free_text_used,
                  images: billing.free_images_limit - billing.free_images_used,
                })}
              </p>
            )}
            {subscribed && billing.period_end && (
              <p>
                {billing.cancel_at_period_end
                  ? t("billing_ends", { date: day(billing.period_end) })
                  : t("billing_renews", { date: day(billing.period_end) })}
              </p>
            )}
            {billing.payments && prices && (
              <>
                <div className="billing__row">
                  <button className="button button--primary" onClick={() => void buy("topup")}>
                    {t("billing_topup", {
                      n: prices.topup_credits,
                      usd: subscribed ? prices.topup_subscriber_usd : prices.topup_usd,
                    })}
                  </button>
                  {billing.has_customer && (
                    <button className="button" onClick={() => void buy("portal")}>
                      {t("billing_manage")}
                    </button>
                  )}
                </div>
                {!planned && (
                  <p className="billing__hint">
                    {t("billing_discount", { usd: prices.topup_subscriber_usd })}
                  </p>
                )}
                <h2>{t("billing_plans")}</h2>
                <PlanCards
                  prices={prices}
                  current={currentCard()}
                  // An existing subscription changes plan in Stripe's portal.
                  action={planned ? t("billing_change") : t("billing_subscribe")}
                  onPick={(item) => void buy(planned ? "portal" : item)}
                />
                <p className="billing__hint">{t("billing_renewal_terms")}</p>
                <LegalLinks intro={t("legal_buy")} />
              </>
            )}
            {lines.length > 0 && (
              <>
                <h2>{t("billing_history")}</h2>
                <table className="billing__lines">
                  <tbody>
                    {lines.map((line, i) => (
                      <tr key={i}>
                        <td>{day(line.created_at)}</td>
                        <td>
                          {t(REASONS[line.reason] ?? "credit_admin")}
                          {line.model &&
                            ` · ${models.find((m) => m.id === line.model)?.label ?? line.model}`}
                        </td>
                        <td>{line.delta > 0 ? `+${line.delta}` : line.delta}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </>
            )}
          </>
        )}
        <AccountContacts />
        <DeleteAccount />
      </div>
    </main>
  );
}

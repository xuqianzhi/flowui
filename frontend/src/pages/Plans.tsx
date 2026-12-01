// The plans, the free one included, as cards: on the account page.
import { useEffect, useState } from "react";
import { api, unwrap } from "../api/client";
import type { CheckoutItem, PriceList } from "../api/types";
import { useT } from "../i18n";

/** The price list (null until it loads, or if it can't). */
export function usePrices(): PriceList | null {
  const [prices, setPrices] = useState<PriceList | null>(null);
  useEffect(() => {
    let live = true;
    void (async () => {
      try {
        const list = unwrap(await api.GET("/api/prices"));
        if (live) setPrices(list);
      } catch {
        // No pricing shown.
      }
    })();
    return () => {
      live = false;
    };
  }, []);
  return prices;
}

export function PlanCards({
  prices,
  current,
  action,
  onPick,
}: {
  prices: PriceList;
  /** The plan already subscribed to. */
  current?: string | null;
  /** Each card's button; none without one. */
  action?: string;
  onPick?: (item: CheckoutItem) => void;
}) {
  const t = useT();
  return (
    <ul className="plans">
      {prices.plans.map((plan) => (
        <li key={plan.id} className={`plans__card${plan.id === current ? " is-current" : ""}`}>
          <h3>{plan.label}</h3>
          <p className="plans__price">
            ${plan.usd}
            <small>{t("per_month")}</small>
          </p>
          <ul>
            <li>{t("plan_credits", { n: plan.credits.toLocaleString() })}</li>
            {plan.discount_pct > 0 && (
              <li>{t("plan_discount", { n: plan.discount_pct })}</li>
            )}
            {plan.free_text_per_day > 0 && (
              <li>{t("plan_free_text", { n: plan.free_text_per_day })}</li>
            )}
            {plan.free_images_per_day > 0 && (
              <li>{t("plan_free_images", { n: plan.free_images_per_day })}</li>
            )}
            {plan.model_names ? (
              (["text", "image", "video"] as const).map((kind) => {
                const only = kind === "video" && plan.resolutions;
                const list = plan.model_names![kind]?.join(", ") ?? "";
                return (
                  <li key={kind}>
                    {t(`plan_models_${kind}`, { list })}
                    {only && ` (${t("plan_resolutions", { list: only.join(", ") })})`}
                  </li>
                );
              })
            ) : (
              <li>{t("plan_all_models")}</li>
            )}
            <li>
              {t("plan_limits", {
                collections: plan.collections ?? t("plan_unlimited"),
                projects: plan.projects ?? t("plan_unlimited"),
              })}
            </li>
          </ul>
          {plan.id === current ? (
            <span className="plans__current">{t("plan_current")}</span>
          ) : (
            plan.usd > 0 &&
            action &&
            onPick && (
              <button
                className="button button--primary"
                onClick={() => onPick(plan.id as CheckoutItem)}
              >
                {action}
              </button>
            )
          )}
        </li>
      ))}
    </ul>
  );
}

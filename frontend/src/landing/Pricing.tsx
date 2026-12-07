// The landing page's pricing: say how many ads you make and the plan that
// fits steps forward. Cards rise in as they're scrolled to.
import { useEffect, useState } from "react";
import type { PriceList } from "../api/types";
import { useInView, useReducedMotion } from "./motion";

type Plan = PriceList["plans"][number];

const MOST_ADS = 100;

/** About how many example ads a month: large counts to the nearest ten. */
function adsFor(plan: Plan): number {
  return plan.ads >= 50 ? Math.round(plan.ads / 10) * 10 : plan.ads;
}

/** "1 project", "10 projects", "Unlimited projects". */
function howMany(n: number | null | undefined, word: string): string {
  return `${n ?? "Unlimited"} ${word}${n === 1 ? "" : "s"}`;
}

/** Counts from 0 up to `to` once `on`. */
function useCountUp(to: number, on: boolean, still: boolean): number {
  const [value, setValue] = useState(still ? to : 0);
  useEffect(() => {
    if (still) return setValue(to);
    if (!on) return;
    let frame = 0;
    const start = performance.now();
    const step = (now: number) => {
      const done = Math.min(1, (now - start) / 900);
      setValue(Math.round(to * (1 - (1 - done) ** 3)));
      if (done < 1) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [to, on, still]);
  return value;
}

export function Pricing({
  prices,
  startLabel,
  onStart,
}: {
  prices: PriceList;
  /** What each plan's button says. */
  startLabel: string;
  onStart: () => void;
}) {
  const still = useReducedMotion();
  const [ref, inView] = useInView<HTMLDivElement>();
  // Stays in once seen: scrolling away mustn't hide the prices again.
  const [shown, setShown] = useState(false);
  useEffect(() => {
    if (inView) setShown(true);
  }, [inView]);
  const [ads, setAds] = useState(5);
  const plans = prices.plans;
  // The slider picks among the plans that can make the example ad.
  const paid = plans.filter((p) => p.ads > 0);
  const fit = paid.find((p) => adsFor(p) >= ads) ?? paid.at(-1)!;
  const over = ads > adsFor(fit);

  return (
    <div ref={ref} className={`pricing${shown || still ? " is-shown" : ""}`}>
      <label className="pricing__slider">
        <span>
          How many videos do you post a month? <strong>{ads}</strong>
        </span>
        <input
          type="range"
          min={1}
          max={MOST_ADS}
          value={ads}
          onChange={(e) => setAds(Number(e.target.value))}
          style={{ "--filled": `${((ads - 1) / (MOST_ADS - 1)) * 100}%` } as React.CSSProperties}
        />
      </label>
      <p className="pricing__verdict" role="status">
        <b key={fit.id}>{fit.label}</b>
        {over ? " plus top-ups covers that." : " covers that."}
      </p>
      <ul className="pricing__cards">
        {plans.map((plan, i) => (
          <PlanCard
            key={plan.id}
            plan={plan}
            wanted={ads}
            fits={plan.id === fit.id}
            shown={shown}
            still={still}
            delay={i * 120}
            startLabel={startLabel}
            onStart={onStart}
          />
        ))}
      </ul>
      <p className="pricing__note">
        "Videos" here are 8-second 480p ads with five images, on Seedance 2.0; yours may cost
        more or less. Credit top-up: {prices.topup_credits} credits for ${prices.topup_usd},
        or ${prices.topup_subscriber_usd} with a subscription.
      </p>
    </div>
  );
}

function PlanCard({
  plan,
  wanted,
  fits,
  shown,
  still,
  delay,
  startLabel,
  onStart,
}: {
  plan: Plan;
  wanted: number;
  fits: boolean;
  shown: boolean;
  still: boolean;
  delay: number;
  startLabel: string;
  onStart: () => void;
}) {
  const usd = useCountUp(plan.usd, shown, still);
  const makes = adsFor(plan);
  const used = makes ? Math.min(1, wanted / makes) : 0;
  return (
    <li
      className={`pricing__card${fits ? " is-fit" : ""}`}
      style={{ "--delay": `${delay}ms` } as React.CSSProperties}
    >
      {fits && <span className="pricing__badge">Fits you</span>}
      <h3>{plan.label}</h3>
      <p className="pricing__price">
        <span aria-hidden="true">${usd}</span>
        <span className="pricing__sr">${plan.usd}</span>
        <small> / month</small>
      </p>
      {makes ? (
        <>
          <p className="pricing__makes">
            About <strong>{makes}</strong> videos a month
          </p>
          <div className={`pricing__meter${wanted > makes ? " is-over" : ""}`} aria-hidden="true">
            <i style={{ width: `${shown ? used * 100 : 0}%` }} />
          </div>
        </>
      ) : (
        // No count: it can't make the example ad.
        <p className="pricing__makes">To try it out</p>
      )}
      <ul>
        <li>{plan.credits.toLocaleString()} credits a month</li>
        {plan.discount_pct > 0 && <li>{plan.discount_pct}% off every generation</li>}
        {plan.free_text_per_day > 0 && <li>{plan.free_text_per_day} free text steps a day</li>}
        {plan.free_images_per_day > 0 && <li>{plan.free_images_per_day} free images a day</li>}
        <li>{plan.model_names ? "Limited model access" : "All models"}</li>
        <li>{howMany(plan.collections, "collection")}</li>
        <li>{howMany(plan.projects, "project")}</li>
      </ul>
      <button
        type="button"
        className={`landing__button${fits ? " landing__button--primary" : ""}`}
        onClick={onStart}
      >
        {startLabel}
      </button>
    </li>
  );
}

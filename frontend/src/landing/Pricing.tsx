// The landing page's pricing: say how many ads you make and the plan that
// fits steps forward. Cards rise in as they're scrolled to.
import { useEffect, useState } from "react";
import type { PriceList } from "../api/types";
import { useInView, useReducedMotion } from "./motion";

type Plan = PriceList["plans"][number];

const MOST_ADS = 30;

/** About how many example ads a month a plan's credits make. */
function adsFor(plan: Plan, prices: PriceList): number {
  const images = plan.free_images_per_day > 0 ? 0 : prices.ad_image_credits;
  return Math.floor(plan.credits / (prices.ad_video_credits + images));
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
  const fit = plans.find((p) => adsFor(p, prices) >= ads) ?? plans.at(-1)!;
  const over = ads > adsFor(fit, prices);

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
            makes={adsFor(plan, prices)}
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
        "Videos" here are 8-second 480p ads with five images, on the default video model; yours may
        cost more or less. Credit top-up: {prices.topup_credits} credits for ${prices.topup_usd},
        or ${prices.topup_subscriber_usd} with a subscription.
      </p>
    </div>
  );
}

function PlanCard({
  plan,
  makes,
  wanted,
  fits,
  shown,
  still,
  delay,
  startLabel,
  onStart,
}: {
  plan: Plan;
  makes: number;
  wanted: number;
  fits: boolean;
  shown: boolean;
  still: boolean;
  delay: number;
  startLabel: string;
  onStart: () => void;
}) {
  const usd = useCountUp(plan.usd, shown, still);
  const used = Math.min(1, wanted / makes);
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
      <p className="pricing__makes">
        About <strong>{makes}</strong> videos a month
      </p>
      <div className={`pricing__meter${wanted > makes ? " is-over" : ""}`} aria-hidden="true">
        <i style={{ width: `${shown ? used * 100 : 0}%` }} />
      </div>
      <ul>
        <li>{plan.credits.toLocaleString()} credits a month</li>
        <li>{plan.free_text_per_day} free text steps a day</li>
        {plan.free_images_per_day > 0 && <li>{plan.free_images_per_day} free images a day</li>}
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

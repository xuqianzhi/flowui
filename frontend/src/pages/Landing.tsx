// The landing page: what signed-out visitors see, and where the app's name
// leads someone signed in. English only for now (as is the demo). "See how it
// works" and "Explore the example" open the showcase; "Start free" opens
// sign-up; "Sign in" opens the sign-in page. Signed in, "Dashboard" takes the
// place of "Sign in" and "Start free".
import { useEffect } from "react";
import { LandingView, type LandingProps } from "../landing/LandingView";
import { askAgain, trackingEnabled, observeLanding, observePricing } from "../analytics";
import { homeTitle } from "../seo/links";
import { usePrices } from "./Plans";

export function Landing(props: LandingProps) {
  const prices = usePrices();
  useEffect(() => {
    const before = document.title;
    document.title = homeTitle;
    const stop = observeLanding();
    return () => { document.title = before; stop(); };
  }, []);
  useEffect(() => {
    if (prices) return observePricing();
  }, [prices]);
  return (
    <LandingView
      {...props}
      prices={prices}
      onCookies={trackingEnabled ? askAgain : undefined}
    />
  );
}

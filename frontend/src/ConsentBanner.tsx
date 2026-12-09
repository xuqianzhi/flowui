// Asks, once, whether Meta's ad pixel may load (see metaPixel.ts). Shown only
// in builds that have a pixel; the choice is kept in this browser and can be
// changed from "Ad cookie settings" at the bottom of the home page.
import { useSyncExternalStore } from "react";
import { isAsking, onConsentChange, setConsent } from "./metaPixel";

export function ConsentBanner() {
  const asking = useSyncExternalStore(onConsentChange, isAsking);
  if (!asking) return null;
  return (
    <div className="consent" role="dialog" aria-label="Ad cookies">
      <p>
        We'd like to use Meta's advertising pixel to see which of our ads bring visitors and
        signups. It sets cookies and sends Meta your visit, device details and signup.{" "}
        <a href="/privacy.html">Privacy policy</a>
      </p>
      <div className="consent__buttons">
        <button type="button" className="consent__decline" onClick={() => setConsent("denied")}>
          Decline
        </button>
        <button type="button" className="consent__accept" onClick={() => setConsent("granted")}>
          Accept
        </button>
      </div>
    </div>
  );
}

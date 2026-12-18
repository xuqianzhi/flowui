// The landing page: what signed-out visitors see, and where the app's name
// leads someone signed in. English only for now (as is the demo). "See how it
// works" and "Explore the example" open the showcase; "Start free" opens
// sign-up; "Sign in" opens the sign-in page. Signed in, "Dashboard" takes the
// place of "Sign in" and "Start free".
import { useEffect } from "react";
import { Compare } from "../landing/Compare";
import { HeroDemo } from "../landing/HeroDemo";
import { Arrow, Play } from "../landing/Icons";
import { Pricing } from "../landing/Pricing";
import { useReducedMotion, useReveal } from "../landing/motion";
import { Steps } from "../landing/Steps";
import { askAgain, pixelEnabled } from "../metaPixel";
import { billingHref, homeHref, landingHref } from "../router";
import { usePrices } from "./Plans";
import { SiteHeader } from "./SiteHeader";
import "../landing/landing.css";

const PAGE_TITLE = "FlowUI: workflow-based AI video generator";

const QUESTIONS = [
  "Running a channel that posts the same video format every day?",
  "Repeating the same steps by hand for every single video?",
  "Copying and pasting between your script tool, image tool, video tool and editor?",
  "Making the same kind of video for dozens of products or clients?",
];

export function Landing({
  signedIn = false,
  onEnter,
  onShowcase,
  onSignUp,
}: {
  signedIn?: boolean;
  /** Signed out: "Start free". */
  onSignUp?: () => void;
  /** To the dashboard when signed in, else to the sign-in page. */
  onEnter: () => void;
  onShowcase: () => void;
}) {
  const reduced = useReducedMotion();
  const page = useReveal<HTMLDivElement>();
  const prices = usePrices();

  useEffect(() => {
    const before = document.title;
    document.title = PAGE_TITLE;
    return () => {
      document.title = before;
    };
  }, []);

  return (
    <div ref={page} className={`landing${reduced ? "" : " landing--motion"}`}>
      <SiteHeader home={signedIn ? landingHref : homeHref}>
        {!signedIn && (
          <button type="button" className="site-header__link" onClick={onEnter}>
            Sign in
          </button>
        )}
        <button
          type="button"
          className="landing__button landing__button--primary"
          onClick={signedIn ? onEnter : onSignUp}
        >
          {signedIn ? "Dashboard" : "Start free"}
        </button>
      </SiteHeader>

      <main>
        <section className="landing__hero">
          <h1>
            Make AI videos from <em>one reusable workflow</em>
          </h1>
          <p className="landing__lead">
            Design the steps once, then make a new video for every topic with a click, without
            creating each one by hand.
          </p>
          <div className="landing__actions">
            <button
              type="button"
              className="landing__button landing__button--primary"
              onClick={signedIn ? onEnter : onSignUp}
            >
              {signedIn ? "Dashboard" : "Start free"}
              <Arrow />
            </button>
            <button
              type="button"
              className="landing__button landing__button--play"
              onClick={onShowcase}
            >
              <Play />
              See how it works
            </button>
          </div>
          <HeroDemo />
        </section>

        <section className="landing__section landing__challenges">
          <h2 data-reveal>
            Does this sound <em>like you?</em>
          </h2>
          <ul className="landing__questions">
            {QUESTIONS.map((q, i) => (
              <li key={q} data-reveal style={{ transitionDelay: `${i * 150}ms` }}>
                {q}
              </li>
            ))}
          </ul>
          <p className="landing__closing" data-reveal>
            Every video starts from zero, even though the format never changes.
          </p>
        </section>

        <section className="landing__section">
          <h2 data-reveal>
            Build the format once. <em>Reuse it every time.</em>
          </h2>
          <p className="landing__lead">
            Design your workflow once. After that, a new video is a new topic and a click.
          </p>
          <Compare />
          <Steps />
        </section>

        <section className="landing__section landing__example">
          <h2 data-reveal>
            See it <em>in action</em>
          </h2>
          <p className="landing__lead">
            Explore a real example. Click through every step to see how one format turns into a
            finished video.
          </p>
          <button
            type="button"
            className="landing__button landing__button--primary"
            onClick={onShowcase}
          >
            Explore the example
            <Arrow />
          </button>
        </section>
      </main>

      {prices && (
        <section className="landing__section">
          <h2>Pricing</h2>
          <p className="landing__lead">
            Free plan: {prices.plans.find((p) => p.id === "free")?.credits} credits every month, no card needed. Paid plans
            renew monthly; cancel any time. Subscribing gives you a discounted top-up price.
          </p>
          <Pricing
                prices={prices}
                startLabel={signedIn ? "Dashboard" : "Start free"}
                // Signed in: to their plan and credits, where the plans are bought.
                onStart={
                  signedIn ? () => (location.hash = billingHref) : (onSignUp ?? onShowcase)
                }
              />
        </section>
      )}

      <footer className="landing__footer">
        <strong className="landing__wordmark">FlowUI</strong>
        <p>Make the same video format again and again, without the copy-paste.</p>
        <small>© {new Date().getFullYear()} FlowUI</small>
        {/* With ".html", so the dev server finds them too (hosting redirects
            /privacy.html to /privacy). */}
        <nav className="landing__legal">
          <a href="/terms.html">Terms of service</a>
          <a href="/refunds.html">Refund policy</a>
          <a href="/privacy.html">Privacy policy</a>
          {pixelEnabled && (
            <button type="button" className="landing__legal-button" onClick={askAgain}>
              Ad cookie settings
            </button>
          )}
        </nav>
      </footer>
    </div>
  );
}

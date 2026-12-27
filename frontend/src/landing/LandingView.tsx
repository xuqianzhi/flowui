// Shared by the signed-out build snapshot and the interactive home page.
import type { ReactNode } from "react";
import type { PriceList } from "../api/types";
import { SiteHeader } from "../pages/SiteHeader";
import { guides } from "../seo/links";
import { Compare } from "./Compare";
import { HeroDemo } from "./HeroDemo";
import { Arrow, Play } from "./Icons";
import { Pricing } from "./Pricing";
import { useReducedMotion, useReveal } from "./motion";
import { Steps } from "./Steps";
import "./landing.css";

const QUESTIONS = [
  "Running a channel that posts the same video format every day?",
  "Repeating the same steps by hand for every single video?",
  "Copying and pasting between your script tool, image tool, video tool and editor?",
  "Making the same kind of video for dozens of products or clients?",
];

export interface LandingProps {
  signedIn?: boolean;
  onSignUp?: () => void;
  onEnter: () => void;
  onShowcase: () => void;
}

function Action({ href, className, onClick, children }: {
  href: string; className: string; onClick?: () => void; children: ReactNode;
}) {
  if (import.meta.env.SSR) return <a className={className} href={href}>{children}</a>;
  return <button type="button" className={className} onClick={onClick}>{children}</button>;
}

export function LandingView({
  signedIn = false, onEnter, onSignUp, onShowcase, onCookies, prices,
}: LandingProps & { onCookies?: () => void; prices: PriceList | null }) {
  const reduced = useReducedMotion();
  const page = useReveal<HTMLDivElement>();
  return (
    <div ref={page} className={`landing${reduced || import.meta.env.SSR ? "" : " landing--motion"}`}>
      <SiteHeader home={signedIn ? "#/home" : "#/"}>
        {!signedIn && (
          <Action href="/#/signin" className="site-header__link" onClick={onEnter}>
            Sign in
          </Action>
        )}
        <Action href="/#/signup" className="landing__button landing__button--primary" onClick={signedIn ? onEnter : onSignUp}>
          {signedIn ? "Dashboard" : "Start free"}
        </Action>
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
            <Action href="/#/signup" className="landing__button landing__button--primary" onClick={signedIn ? onEnter : onSignUp}>
              {signedIn ? "Dashboard" : "Start free"}
              <Arrow />
            </Action>
            <Action href="/#/showcase" className="landing__button landing__button--play" onClick={onShowcase}>
              <Play />
              See how it works
            </Action>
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
          <Action href="/#/showcase" className="landing__button landing__button--primary" onClick={onShowcase}>
            Explore the example
            <Arrow />
          </Action>
        </section>
      </main>

      {prices && (
        <section className="landing__section" data-pricing>
          <h2>Pricing</h2>
          <p className="landing__lead">
            Free plan: {prices.plans.find((p) => p.id === "free")?.credits} credits every month, no card needed. Paid plans
            renew monthly; cancel any time. Subscribing gives you a discounted top-up price.
          </p>
          <Pricing
            prices={prices}
            startLabel={signedIn ? "Dashboard" : "Start free"}
            onStart={signedIn ? () => (location.hash = "#/billing") : (onSignUp ?? onShowcase)}
          />
        </section>
      )}

      <footer className="landing__footer">
        <strong className="landing__wordmark">FlowUI</strong>
        <p>Make the same video format again and again, without the copy-paste.</p>
        <small>© {new Date().getFullYear()} FlowUI</small>
        <nav className="landing__legal" aria-label="Video guides">
          {guides.map(({ slug, label }) => <a key={slug} href={`/${slug}`}>{label}</a>)}
        </nav>
        <nav className="landing__legal" aria-label="Legal">
          <a href="/terms">Terms of service</a>
          <a href="/refunds">Refund policy</a>
          <a href="/privacy">Privacy policy</a>
          {onCookies && (
            <button type="button" className="landing__legal-button" onClick={onCookies}>
              Cookie settings
            </button>
          )}
        </nav>
      </footer>
    </div>
  );
}

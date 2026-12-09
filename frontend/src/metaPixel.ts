// Meta (Facebook) Pixel: lets Meta count visits and signups from its ads.
// It does nothing unless VITE_META_PIXEL_ID is set when the app is built
// (see .env.example), so local work and builds without it send nothing, and
// even then it loads only after the visitor accepts it in the banner
// (ConsentBanner.tsx).

const PIXEL_ID = (import.meta.env.VITE_META_PIXEL_ID as string | undefined)?.trim();

interface Fbq {
  (...args: unknown[]): void;
  callMethod?: (...args: unknown[]) => void;
  queue: unknown[];
  loaded: boolean;
  version: string;
  push: Fbq;
}

declare global {
  interface Window {
    fbq?: Fbq;
    _fbq?: Fbq;
  }
}

const KEY = "flowui.adConsent";

export type Consent = "granted" | "denied" | null;

/** Whether this build has a pixel at all: no ID, nothing to ask about. */
export const pixelEnabled = Boolean(PIXEL_ID);

/** What the visitor chose; null until they have. */
export function consent(): Consent {
  const saved = localStorage.getItem(KEY);
  return saved === "granted" || saved === "denied" ? saved : null;
}

const listeners = new Set<() => void>();
let asking = false;

/** Whether the banner should show: not chosen yet, or reopened. */
export function isAsking(): boolean {
  return pixelEnabled && (asking || consent() === null);
}

export function onConsentChange(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Show the banner again so the choice can be changed. */
export function askAgain(): void {
  asking = true;
  listeners.forEach((l) => l());
}

export function setConsent(choice: "granted" | "denied"): void {
  localStorage.setItem(KEY, choice);
  asking = false;
  // A script that already ran can't be unloaded, but it can be told to stop,
  // and to start again.
  if (window.fbq) window.fbq("consent", choice === "granted" ? "grant" : "revoke");
  else if (choice === "granted") startPixel();
  listeners.forEach((l) => l());
}

/** Load Meta's script and count this visit, if the visitor allowed it. Call
 * at startup, and again when they accept. */
export function startPixel(): void {
  if (!PIXEL_ID || window.fbq || consent() !== "granted") return;
  // Meta's standard loader: calls queue up until its script has loaded.
  const fbq = function (this: unknown) {
    if (fbq.callMethod) fbq.callMethod.apply(fbq, arguments as unknown as unknown[]);
    else fbq.queue.push(arguments);
  } as unknown as Fbq;
  fbq.push = fbq;
  fbq.loaded = true;
  fbq.version = "2.0";
  fbq.queue = [];
  window.fbq = fbq;
  window._fbq ??= fbq;
  const script = document.createElement("script");
  script.async = true;
  script.src = "https://connect.facebook.net/en_US/fbevents.js";
  document.head.append(script);
  fbq("init", PIXEL_ID);
  fbq("track", "PageView");
}

/** A new account was created (the "signup" Meta optimizes ads for). */
export function trackSignup(): void {
  if (consent() !== "granted") return;
  window.fbq?.("track", "CompleteRegistration");
}

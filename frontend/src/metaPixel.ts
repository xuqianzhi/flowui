// Meta (Facebook) Pixel: lets Meta count visits and signups from its ads.
// It does nothing unless VITE_META_PIXEL_ID is set when the app is built
// (see .env.example), so local work and builds without it send nothing, and
// even then it loads only after the visitor accepts it in the banner
// (ConsentBanner.tsx). Signed-in visitors' choice, and signups, are also told
// to the server (routes/track.py), which reports them to Meta's Conversions
// API; a visitor who declined sends nothing, there either.

import { authHeader, useAuth } from "./auth";

const PIXEL_ID = (
  import.meta.env.VITE_META_PIXEL_ID as string | undefined
)?.trim();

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
  if (window.fbq)
    window.fbq("consent", choice === "granted" ? "grant" : "revoke");
  else if (choice === "granted") startPixel();
  void syncConsent(true);
  void sendPendingSignup();
  listeners.forEach((l) => l());
}

/** Load Meta's script and count this visit, if the visitor allowed it. Call
 * at startup, and again when they accept. */
export function startPixel(): void {
  if (!PIXEL_ID || window.fbq || consent() !== "granted") return;
  // Meta's standard loader: calls queue up until its script has loaded.
  const fbq = function (this: unknown) {
    if (fbq.callMethod)
      fbq.callMethod.apply(fbq, arguments as unknown as unknown[]);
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

const SOURCE_KEY = "flowui.adSource";
const TAGS = [
  "utm_source",
  "utm_medium",
  "utm_campaign",
  "utm_content",
  "utm_term",
  "fbclid",
];

/** Remember the campaign tags (utm_*, fbclid) of the link this visit came by,
 * for the signup. The first link wins; nothing is kept once ads are declined.
 * Call at startup. */
export function captureSource(): void {
  if (consent() === "denied" || localStorage.getItem(SOURCE_KEY)) return;
  const params = new URLSearchParams(location.search);
  const found: Record<string, string> = {};
  for (const tag of TAGS) {
    const value = params.get(tag);
    if (value) found[tag] = value.slice(0, 200);
  }
  if (Object.keys(found).length)
    localStorage.setItem(SOURCE_KEY, JSON.stringify(found));
}

function savedSource(): Record<string, string> {
  try {
    return JSON.parse(localStorage.getItem(SOURCE_KEY) ?? "{}") as Record<
      string,
      string
    >;
  } catch {
    return {};
  }
}

/** The saved tags as a query string ("" if none), to carry them in a link. */
export function sourceQuery(): string {
  const query = new URLSearchParams(savedSource()).toString();
  return query ? `?${query}` : "";
}

function cookie(name: string): string {
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
  return match?.[1] ? decodeURIComponent(match[1]) : "";
}

/** What Meta's server side needs to match the visit: its two cookies (the
 * click one is made from fbclid when only that is known). */
function adContext() {
  const source = savedSource();
  const fbc =
    cookie("_fbc") ||
    (source.fbclid ? `fb.1.${Date.now()}.${source.fbclid}` : "");
  return { fbp: cookie("_fbp"), fbc, source };
}

/** Whether the server took it. */
async function tellServer(path: string, body: object): Promise<boolean> {
  try {
    const header = await authHeader();
    if (!header) return false;
    const response = await fetch(`/api/track/${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: header },
      body: JSON.stringify(body),
      keepalive: true,
    });
    return response.ok;
  } catch {
    return false; // ads must never get in the way
  }
}

const SYNCED_KEY = "flowui.adSynced";

/** Tell the server (if signed in) what was chosen, so purchases are only
 * reported for those who accepted, and what was kept is forgotten otherwise.
 * Unless `force`, only when this account hasn't been told this choice yet. */
export async function syncConsent(force = false): Promise<void> {
  const choice = consent();
  const state = useAuth.getState().state;
  if (choice === null || state.status !== "signed_in") return;
  const told = `${choice}:${state.email}`;
  if (!force && localStorage.getItem(SYNCED_KEY) === told) return;
  if (await tellServer("consent", { granted: choice === "granted", ...adContext() })) {
    localStorage.setItem(SYNCED_KEY, told);
  }
}

const PENDING_KEY = "flowui.adSignup";

/** A new account was created (the "signup" Meta optimizes ads for). It is
 * reported once the visitor has accepted: a sign-in link may open in a
 * browser that hasn't asked yet. */
export function trackSignup(uid: string): void {
  if (consent() === "denied") return;
  localStorage.setItem(PENDING_KEY, uid);
  void sendPendingSignup();
}

/** Report a signup not yet reported. The same event ID goes to the pixel and,
 * from the server, to the Conversions API, so Meta counts it once (a retry
 * included). Call once signed in. */
export async function sendPendingSignup(): Promise<void> {
  const uid = localStorage.getItem(PENDING_KEY);
  const choice = consent();
  if (!uid || choice === null) return;
  if (choice === "denied") {
    localStorage.removeItem(PENDING_KEY);
    return;
  }
  window.fbq?.("track", "CompleteRegistration", {}, { eventID: `signup-${uid}` });
  const body = { ...adContext(), url: location.origin + location.pathname };
  if (await tellServer("signup", body)) localStorage.removeItem(PENDING_KEY);
}

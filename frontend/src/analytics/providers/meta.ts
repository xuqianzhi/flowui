import { choices, forgetCookies, pixelId, read, save } from "../consent";
import { tag } from "../attribution";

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

let active = false;

export function enablePixel() {
  if (!pixelId || !choices().ads) return;
  // The Pixel reads the actual page URL. Keep private routes and unknown parameters out.
  if (!["", "#/", "#/signup", "#/home", "#/showcase", "#/cookies"].includes(location.hash)) return;
  for (const [key, value] of new URLSearchParams(location.search)) {
    if (!TAGS.includes(key) || (key === "fbclid" ? !/^[a-zA-Z0-9_-]{1,200}$/.test(value) : !tag(value))) return;
  }
  active = true;
  if (window.fbq) {
    window.fbq("consent", "grant");
    return;
  }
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
  fbq("set", "autoConfig", false, pixelId);
  fbq("init", pixelId);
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

let linkSource: Record<string, string> | undefined;

function campaignCodes() {
  const params = new URLSearchParams(location.search);
  const found: Record<string, string> = {};
  for (const key of TAGS) {
    const value = params.get(key);
    if (!value) continue;
    const code = key === "fbclid" && /^[a-zA-Z0-9_-]{1,200}$/.test(value) ? value : tag(value);
    if (code) found[key] = code;
  }
  return found;
}

// Firebase removes the query string after sign-in. Never keep the link or its code.
export function holdLinkSource() {
  linkSource = campaignCodes();
}

export function captureSource() {
  if (!choices().ads) return;
  const found = linkSource ?? campaignCodes();
  linkSource = {};
  if (!read(SOURCE_KEY) && Object.keys(found).length) save(SOURCE_KEY, JSON.stringify(found));
}

function savedSource(): Record<string, string> {
  if (!choices().ads) return {};
  try {
    const parsed = JSON.parse(read(SOURCE_KEY) ?? "{}");
    return Object.fromEntries(TAGS.filter(key => typeof parsed[key] === "string" &&
      /^[a-zA-Z0-9_.-]{1,200}$/.test(parsed[key])).map(key => [key, parsed[key]]));
  } catch { return {}; }
}

export function clearSource() {
  // Do not reuse this URL's campaign when another account signs in.
  linkSource = {};
  save(SOURCE_KEY, null);
  save("flowui.adSignup", null);
}

export function pausePixel() {
  if (active) window.fbq?.("consent", "revoke");
  active = false;
}

export function revokePixel() {
  clearSource();
  active = false;
  window.fbq?.("consent", "revoke");
  forgetCookies(/^_fb[pc]$/);
}

export function registration(uid: string) {
  if (active && choices().ads) window.fbq?.("track", "CompleteRegistration", {}, { eventID: `signup-${uid}` });
}

/** The saved tags as a query string ("" if none), to carry them in a link. */
export function sourceQuery(): string {
  const query = new URLSearchParams(savedSource()).toString();
  return query ? `?${query}` : "";
}

function cookie(name: string): string {
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
  try { return match?.[1] ? decodeURIComponent(match[1]) : ""; } catch { return ""; }
}

/** What Meta's server side needs to match the visit: its two cookies (the
 * click one is made from fbclid when only that is known). */
export function adContext() {
  const source = choices().ads && !read(SOURCE_KEY) ? linkSource ?? campaignCodes() : savedSource();
  const fbc =
    cookie("_fbc") ||
    (source.fbclid ? `fb.1.${Date.now()}.${source.fbclid}` : "");
  return { fbp: cookie("_fbp"), fbc, source };
}

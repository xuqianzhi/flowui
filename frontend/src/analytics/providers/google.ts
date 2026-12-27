import { attribute, restoreAttribution, touch, type Touch } from "../attribution";
import { choices, forgetCookies, measurementId as id, read, save } from "../consent";
import { guide } from "../../seo";

type Context = { touch_at: number; client_id: string; first: Touch; last: Touch };
const key = "flowui.acquisition";
let context: Context | undefined;
let loaded = false;
let active = false;
let arrivalConsumed = false;
let visitorSent = false;
let onLanding = Boolean(guide);
const disabled = () => !id || !choices().analytics;

declare global {
  interface Window { dataLayer?: unknown[] }
}

function gtag(..._args: unknown[]) {
  (window.dataLayer ??= []).push(arguments);
}

// The first-party consent endpoint needs this context before it can verify a grant.
// Keep it in memory and leave the Google script disabled during that check.
export function prepareAnalytics() {
  if (disabled()) return;
  if (context) return context;
  const saved = restoreAttribution(read(key));
  const incoming = arrivalConsumed ? null : touch(location.search, document.referrer, location.hostname);
  arrivalConsumed = true;
  const client_id = saved?.client_id || crypto.randomUUID();
  context = { client_id, touch_at: incoming ? Date.now() : 0, ...attribute(saved, incoming) };
  return context;
}

export function canSend() {
  return active && !disabled();
}

export function enableAnalytics(userId?: string) {
  const info = prepareAnalytics();
  if (!info || active) return;
  save(key, JSON.stringify(info));
  const incoming = info.touch_at ? info.last : undefined;
  Reflect.set(window, "ga-disable-" + id, false);
  if (!loaded) {
    gtag("consent", "default", { analytics_storage: "denied", ad_storage: "denied",
      ad_user_data: "denied", ad_personalization: "denied" });
    gtag("js", new Date());
    const script = document.createElement("script");
    script.async = true;
    script.src = "https://www.googletagmanager.com/gtag/js?id=" + encodeURIComponent(id);
    document.head.append(script);
    loaded = true;
  }
  gtag("consent", "update", { analytics_storage: "granted" });
  gtag("config", id, { client_id: info.client_id, user_id: userId ?? null,
    send_page_view: false, allow_google_signals: false,
    allow_ad_personalization_signals: false, page_title: guide?.label ?? "FlowUI",
    page_location: location.origin + "/" + (guide?.slug ?? ""), page_referrer: "",
    campaign_source: incoming?.source, campaign_medium: incoming?.medium, campaign_name: incoming?.campaign });
  active = true;
  reportLanding();
}

function reportLanding() {
  if (onLanding && !visitorSent && canSend()) {
    visitorSent = true;
    send("landing_view");
  }
}

export function observeLanding() {
  onLanding = true;
  reportLanding();
  return () => { onLanding = false; };
}

export function pauseAnalytics() {
  active = false;
  if (loaded) Reflect.set(window, "ga-disable-" + id, true);
}

export function endSession() {
  arrivalConsumed = true;
  revokeAnalytics();
}

export function revokeAnalytics() {
  pauseAnalytics();
  context = undefined;
  visitorSent = false;
  save(key, null);
  if (loaded) {
    gtag("config", id, { user_id: null, send_page_view: false });
    gtag("consent", "update", { analytics_storage: "denied" });
  }
  forgetCookies(/^_ga($|_)/);
}

export function send(name: string) {
  if (!context || !canSend()) return;
  const { first, last } = context;
  gtag("event", name, { send_to: id, first_source: first.source, last_source: last.source,
    first_campaign: first.campaign, last_campaign: last.campaign, first_medium: first.medium,
    last_medium: last.medium, surface: guide?.slug ?? "app" });
}

// This is the only integration surface for application code. No free-form event properties.
import { authHeader, useAuth } from "../auth";
import { guide } from "../seo";
import {
  acknowledge, acknowledgeWithdrawal, bindWithdrawal, choice, pending, providers, read,
  rejectStaleGrant, remember, save, storageChanged, trackingEnabled, withdrawal, type Provider,
} from "./consent";
import * as google from "./providers/google";
import * as meta from "./providers/meta";

export { askAgain, trackingEnabled } from "./consent";
export { sourceQuery } from "./providers/meta";
export { observeLanding } from "./providers/google";

type EventName = "demo_started" | "demo_opened" | "pricing_viewed" | "signup_started";
let lastEvent: EventName | undefined;
let lastTime = 0;
let session = 0;
const signups = new Map<Provider, string>();
let checkPricing: (() => void) | undefined;

function safe(operation: () => void) {
  try { operation(); } catch { /* A blocked script must never interrupt sign-in. */ }
}

export function track(name: EventName) {
  safe(() => {
    if (!google.canSend() || (name === lastEvent && Date.now() - lastTime < 1000)) return;
    google.send(name);
    lastTime = Date.now();
    lastEvent = name;
  });
}

export function observePricing() {
  const section = document.querySelector("[data-pricing]");
  if (!section || !window.IntersectionObserver) return;
  let visible = false;
  const report = () => {
    if (!visible || !google.canSend()) return;
    track("pricing_viewed");
    observer.disconnect();
    checkPricing = undefined;
  };
  const observer = new IntersectionObserver(entries => {
    visible = entries.at(-1)?.isIntersecting ?? false;
    report();
  });
  checkPricing = report;
  observer.observe(section);
  return () => {
    observer.disconnect();
    if (checkPricing === report) checkPricing = undefined;
  };
}

function account() {
  const state = useAuth.getState().state;
  return state.status === "signed_in" && (state.allowed || guide) ? state.uid : undefined;
}

async function post(uid: string, path: string, body: object) {
  const header = await authHeader();
  if (!header || uid !== account()) return;
  return fetch("/api/track/" + path, {
    method: "POST", headers: { "Content-Type": "application/json", Authorization: header },
    body: JSON.stringify(body), keepalive: true, signal: AbortSignal.timeout(5000),
  });
}

function clearSignup(provider: Provider) {
  signups.delete(provider);
  if (provider === "ads") save("flowui.adSignup", null);
}

function revoke(provider: Provider) {
  clearSignup(provider);
  safe(provider === "ads" ? meta.revokePixel : google.revokeAnalytics);
}

function activate(provider: Provider, userId?: string) {
  safe(() => {
    if (provider === "ads") {
      meta.captureSource();
      meta.enablePixel();
    } else {
      google.enableAnalytics(userId);
      checkPricing?.();
    }
  });
}

async function syncProvider(uid: string, provider: Provider, stamp: number, version: number) {
  const sameAccount = () => version === session && uid === account();
  if (!sameAccount()) return;
  const path = provider === "analytics" ? "analytics" : "consent";
  const deniedAt = withdrawal(provider, uid);
  if (deniedAt) {
    const response = await post(uid, path, { granted: false, decision_at: deniedAt });
    // A conflict means a newer explicit decision already superseded this one.
    if (!response || (!response.ok && response.status !== 409)) return;
    acknowledgeWithdrawal(provider, uid, deniedAt);
  }
  const current = () => sameAccount() && choice(provider) === true &&
    pending(provider) === stamp && !withdrawal(provider, uid);
  if (!current()) return;
  if (provider === "ads") {
    const owner = read("flowui.adSignup");
    if (owner && owner !== uid) meta.clearSource();
  }
  const signup = signups.get(provider) === uid;
  const info = provider === "analytics" ? { ...google.prepareAnalytics(), signup } : meta.adContext();
  const response = await post(uid, path, { granted: true, decision_at: stamp, ...info });
  if (!response || !current()) return;
  if (response.status === 409) {
    rejectStaleGrant(provider);
    revoke(provider);
    return;
  }
  if (!response.ok) return;
  if (provider === "analytics") {
    const result = await response.json();
    if (!current() || !result.user_id) return;
    acknowledge(provider, stamp);
    activate(provider, result.user_id);
    if (signup) clearSignup(provider);
    return;
  }
  acknowledge(provider, stamp);
  activate(provider);

  // Old clients stored signups while undecided. The API checks eligibility and age.
  const legacy = read("flowui.adSignup");
  if (legacy && legacy !== uid) save("flowui.adSignup", null);
  if (!signup && legacy !== uid) return;
  save("flowui.adSignup", uid);
  const registered = await post(uid, "signup", { ...meta.adContext(), url: location.origin + "/" });
  if (registered?.ok && sameAccount() && choice("ads") === true) {
    clearSignup(provider);
    if (registered.headers.get("X-Signup-Accepted") === "1") meta.registration(uid);
  }
}

// Serialize each provider independently. A later grant must wait for a withdrawal.
const queues = new Map<Provider, { key: string; task: Promise<void> }>();
let scheduled = false;
function enqueue() {
  const uid = account();
  if (!uid || new URLSearchParams(location.search).has("oobCode")) return;
  const version = session;
  for (const provider of providers) {
    const grant = choice(provider);
    const stamp = pending(provider);
    const deniedAt = withdrawal(provider, uid);
    if (!grant && !deniedAt) continue;
    const key = JSON.stringify([version, uid, grant, stamp, deniedAt, signups.get(provider)]);
    const previous = queues.get(provider);
    if (previous?.key === key) continue;
    const task = (previous?.task ?? Promise.resolve())
      .then(() => syncProvider(uid, provider, stamp, version))
      .catch(() => {}) // Offline decisions remain pending for reconnect.
      .finally(() => {
        if (queues.get(provider)?.task === task) queues.delete(provider);
      });
    queues.set(provider, { key, task });
  }
}

function resync() {
  if (scheduled) return;
  scheduled = true;
  queueMicrotask(() => {
    scheduled = false;
    enqueue();
  });
}

export function trackSignup(uid: string) {
  for (const provider of providers) {
    if (choice(provider) !== false) signups.set(provider, uid);
  }
  resync();
}

function apply(explicit = false) {
  if (!trackingEnabled) return;
  const state = useAuth.getState().state;
  const link = new URLSearchParams(location.search).has("oobCode");
  for (const provider of providers) {
    if (choice(provider) === false) {
      if (state.status === "signed_in" && state.uid) bindWithdrawal(provider, state.uid);
      revoke(provider);
    } else if (choice(provider) && state.status === "signed_out" && !link) {
      activate(provider);
    } else {
      // While auth or account consent is unresolved, no provider can send events.
      safe(provider === "ads" ? meta.pausePixel : google.pauseAnalytics);
    }
  }
  if (link) {
    if (providers.includes("ads") && choice("ads") !== false) safe(meta.holdLinkSource);
    return;
  }
  if (explicit) enqueue();
  else resync();
}

export function setConsent(ads: boolean, analytics: boolean) {
  remember(ads, analytics);
  apply(true);
}

export function startAnalytics() {
  if (!trackingEnabled) return;
  save("flowui.adSynced", null);
  apply();
  useAuth.subscribe((current, previous) => {
    const before = previous.state;
    const after = current.state;
    if (before.status === "signed_in" &&
        (after.status === "signed_out" || (after.status === "signed_in" && before.uid !== after.uid))) {
      session++;
      for (const provider of providers) {
        if (signups.get(provider) === before.uid) clearSignup(provider);
        if (choice(provider)) acknowledge(provider, pending(provider));
      }
      safe(meta.pausePixel);
      meta.clearSource();
      lastEvent = undefined;
      safe(google.endSession);
      if (after.status === "signed_out") return;
    }
    apply();
  });
  window.addEventListener("online", () => { if (account()) apply(); });
  window.addEventListener("storage", event => {
    if (storageChanged(event.key)) apply();
  });
}

const production = import.meta.env.PROD && location.hostname === "flowui.studio";
export const pixelId = production ? import.meta.env.VITE_META_PIXEL_ID?.trim() : "";
export const measurementId = production ? import.meta.env.VITE_GA4_MEASUREMENT_ID?.trim() : "";
export const trackingEnabled = Boolean(pixelId || measurementId);

const fallback = new Map<string, string | null>();
export function read(key: string) {
  if (fallback.has(key)) return fallback.get(key) ?? null;
  try { return localStorage.getItem(key); } catch { return null; }
}
export function save(key: string, value: string | null) {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
    fallback.delete(key);
    return true;
  } catch {
    // A rejected write must take precedence over a readable, stale grant.
    fallback.set(key, value);
    return false;
  }
}

export function forgetCookies(pattern: RegExp) {
  for (const part of document.cookie.split(";")) {
    const key = part.trim().split("=")[0]!;
    if (pattern.test(key)) {
      for (const domain of ["", ";Domain=flowui.studio"]) {
        document.cookie = key + "=;Max-Age=0;Path=/" + domain;
      }
    }
  }
}

const keys = { ads: "flowui.adConsent", analytics: "flowui.analyticsConsent" };
export type Provider = keyof typeof keys;
export const providers = (Object.keys(keys) as Provider[]).filter(
  p => p === "ads" ? pixelId : measurementId,
);
const pendingKey = (provider: Provider) => keys[provider] + ".pending";
const withdrawalKey = (provider: Provider, uid: string) => keys[provider] + ".withdrawal." + uid;
const listeners = new Set<() => void>();
let asking = location.hash === "#/cookies";
let failed = false;
let lastStamp = 0;

export function choice(provider: Provider) {
  const value = read(keys[provider]);
  return value === "granted" ? true : value === "denied" ? false : null;
}

export function choices() {
  return { ads: !!pixelId && choice("ads") === true,
    analytics: !!measurementId && choice("analytics") === true };
}

function timestamp(key: string) {
  const value = Number(read(key));
  return Number.isSafeInteger(value) && value > 0 ? value : 0;
}

export function pending(provider: Provider) {
  return timestamp(pendingKey(provider));
}

export function acknowledge(provider: Provider, stamp: number) {
  if (stamp && pending(provider) === stamp) save(pendingKey(provider), null);
}

// Keep an unsent withdrawal tied to its account across logout, reload and shared browsers.
export function bindWithdrawal(provider: Provider, uid: string) {
  const stamp = pending(provider);
  if (!stamp || choice(provider) !== false) return;
  const key = withdrawalKey(provider, uid);
  if (!save(key, String(Math.max(stamp, timestamp(key))))) {
    // The in-memory retry survives logout in this tab, but cannot survive a reload.
    failed = asking = true;
    notify();
  }
  acknowledge(provider, stamp);
}

export function withdrawal(provider: Provider, uid: string) {
  return timestamp(withdrawalKey(provider, uid));
}

export function acknowledgeWithdrawal(provider: Provider, uid: string, stamp: number) {
  if (withdrawal(provider, uid) === stamp) save(withdrawalKey(provider, uid), null);
}

function notify() {
  listeners.forEach(f => f());
}

export function rejectStaleGrant(provider: Provider) {
  save(keys[provider], "denied");
  save(pendingKey(provider), null);
  notify();
}

export function isAsking() {
  return asking || providers.some(p => choice(p) === null);
}
export function storageFailed() { return failed; }
export function onConsentChange(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}
export function askAgain() {
  failed = false;
  asking = true;
  notify();
}
export function remember(ads: boolean, analytics: boolean) {
  failed = false;
  const stamp = Math.max(Date.now(), lastStamp + 1);
  lastStamp = stamp;
  for (const provider of providers) {
    const granted = provider === "ads" ? ads : analytics;
    const saved = save(keys[provider], granted ? "granted" : "denied");
    // Do not persist a new decision stamp next to an old value if its write failed.
    const queued = saved && save(pendingKey(provider), String(stamp));
    if (!queued) {
      fallback.set(pendingKey(provider), String(stamp));
      failed = true;
    }
  }
  asking = failed;
  notify();
}
export function dismiss() {
  asking = false;
  notify();
}

export function storageChanged(key: string | null) {
  if (key && !providers.some(p => keys[p] === key)) return false;
  if (key) fallback.delete(key);
  else fallback.clear();
  notify();
  return true;
}

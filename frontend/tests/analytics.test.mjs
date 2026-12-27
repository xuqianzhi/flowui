import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path/posix";
import test from "node:test";
import vm from "node:vm";
import ts from "typescript";

const settled = () => new Promise(resolve => setImmediate(resolve));
const compiled = new Map();

// Give each test a fresh browser and actual tracking modules, with no network or Firebase.
function browser(values = {}, { search = "", hash = "", accepted = true, cold = false } = {}) {
  const storage = new Map(Object.entries(values));
  const calls = [], pixel = [], events = {}, scripts = [];
  let auth = { state: { status: "loading" } }, subscriber, intersect;
  let writable = true, conflict = false, offline = false, wait;
  const status = {};
  const location = { search, hash, hostname: "flowui.studio", origin: "https://flowui.studio" };
  const localStorage = {
    getItem(key) { return storage.get(key) ?? null; },
    setItem(key, value) { if (!writable) throw Error("full"); storage.set(key, value); },
    removeItem(key) { if (!writable) throw Error("blocked"); storage.delete(key); },
  };
  class IntersectionObserver {
    constructor(callback) { intersect = value => callback([{ isIntersecting: value }]); }
    observe() {}
    disconnect() { intersect = () => {}; }
  }
  const window = {
    IntersectionObserver, fbq: cold ? undefined : (...args) => pixel.push(args),
    addEventListener(name, callback) { events[name] = callback; },
  };
  const context = vm.createContext({
    window, location, localStorage, URL, URLSearchParams, AbortSignal, crypto, queueMicrotask,
    IntersectionObserver, document: {
      cookie: "", referrer: "", querySelector: () => ({}),
      head: { append(script) { scripts.push(script.src); } }, createElement: () => ({}),
    },
    async fetch(url, init) {
      const body = JSON.parse(init.body);
      const endpoint = url.split("/").at(-1);
      calls.push({ endpoint, ...body });
      if (offline) throw Error("offline");
      if (wait) await wait;
      const code = status[endpoint] ?? (conflict ? 409 : 200);
      return {
        ok: code >= 200 && code < 300, status: code, json: async () => ({user_id:"anonymous"}),
        headers: {get: () => accepted ? "1" : null},
      };
    },
    env: { PROD: true, VITE_META_PIXEL_ID: "mock", VITE_GA4_MEASUREMENT_ID: "G-TEST" },
  });
  const modules = new Map([
    ["seo", {guide: null}],
    ["auth", {
      authHeader: async () => "mock", useAuth: {getState: () => auth, subscribe(fn) { subscriber = fn; }},
    }],
  ]);
  function load(name) {
    if (modules.has(name)) return modules.get(name);
    if (!compiled.has(name)) {
      const tsFile = readFileSync(new URL("../src/" + name + ".ts", import.meta.url), "utf8");
      const js = ts.transpileModule(tsFile.replaceAll("import.meta.env", "env"), {
        compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
      }).outputText;
      compiled.set(name, new vm.Script("(function(exports,require){" + js + "})", {filename: name}));
    }
    const exports = {};
    modules.set(name, exports);
    compiled.get(name).runInContext(context)(exports, p => load(path.join(path.dirname(name), p)));
    return exports;
  }
  const app = load("analytics/index");
  app.startAnalytics();
  return {
    app, storage, calls, pixel, scripts, status, location, events, consent: load("analytics/consent"),
    offline(value) { offline = value; },
    hold() {
      let release;
      wait = new Promise(resolve => { release = resolve; });
      return () => { wait = undefined; release(); };
    },
    pricing: value => intersect(value),
    blockWrites() { writable = false; },
    refuseGrant() { conflict = true; },
    ga(name) { return window.dataLayer?.filter(args => args[0] === "event" && args[1] === name).length ?? 0; },
    async signIn(uid = "alice", allowed = true) {
      const previous = auth;
      auth = { state: uid ? { status: "signed_in", allowed, uid } : {status: "signed_out"} };
      subscriber(auth, previous);
      await settled();
    },
  };
}

const granted = { "flowui.adConsent": "granted", "flowui.analyticsConsent": "granted" };
const legacy = { "flowui.adSignup": "alice", "flowui.adSource": '{"utm_campaign":"spring"}' };

test("offline withdrawals survive logout and reload, retry only for the same account, then stop", async () => {
  const b = browser(granted);
  await b.signIn("alice");
  b.calls.length = 0;
  b.offline(true);
  b.app.setConsent(false, false);
  await settled();
  const withdrawals = b.calls.map(c => ({ ...c }));
  assert.deepEqual(withdrawals.map(c => c.endpoint).sort(), ["analytics", "consent"]);
  assert.ok(withdrawals.every(c => c.granted === false && c.decision_at > 0));
  await b.signIn(null);

  const next = browser(Object.fromEntries(b.storage));
  await next.signIn("bob");
  assert.deepEqual(next.calls, []);
  await next.signIn("alice");
  assert.deepEqual(next.calls, withdrawals);
  next.events.online();
  await settled();
  await next.signIn(null);
  await next.signIn("alice");
  assert.deepEqual(next.calls, withdrawals);
  assert.deepEqual(next.scripts, []);
});

test("a failed withdrawal retries independently even when local storage is blocked", async () => {
  const b = browser(granted);
  await b.signIn();
  b.calls.length = 0;
  b.blockWrites();
  b.status.analytics = 503;
  b.app.setConsent(false, false);
  await settled();
  const failed = b.calls.find(c => c.endpoint === "analytics");
  assert.equal(failed.granted, false);
  assert.equal(b.consent.storageFailed(), true);
  await b.signIn(null);
  b.calls.length = 0;
  b.status.analytics = 200;
  await b.signIn();
  b.events.online();
  await settled();
  assert.deepEqual(b.calls, [failed]);
});

test("cached grants cannot load provider scripts or emit events before a remote withdrawal is checked", async () => {
  const b = browser(granted, { cold: true });
  const release = b.hold();
  b.app.observeLanding();
  b.app.observePricing();
  b.pricing(true);
  assert.deepEqual(b.scripts, []);
  await b.signIn();
  assert.equal(b.calls.length, 2);
  b.app.track("demo_started");
  assert.deepEqual(b.scripts, []);
  assert.ok(!b.storage.has("flowui.acquisition"));
  b.refuseGrant();
  release();
  await settled();
  assert.deepEqual(b.scripts, []);
  for (const name of ["demo_started", "landing_view", "pricing_viewed"]) assert.equal(b.ga(name), 0);
  assert.equal(b.consent.choices().analytics || b.consent.choices().ads, false);
});

test("a failed permission check stays paused until reconnect confirms the saved grants", async () => {
  const b = browser(granted);
  b.app.observeLanding();
  b.app.observePricing();
  b.pricing(true);
  b.offline(true);
  await b.signIn();
  assert.deepEqual(b.scripts, []);
  assert.deepEqual(b.pixel, []);
  b.offline(false);
  b.events.online();
  await settled();
  assert.equal(b.ga("landing_view"), 1);
  assert.equal(b.ga("pricing_viewed"), 1);
  assert.equal(b.pixel.filter(c => c[1] === "grant").length, 1);
  const release = b.hold();
  b.events.online();
  b.app.track("demo_started");
  assert.equal(b.ga("demo_started"), 0);
  b.refuseGrant();
  release();
  await settled();
  assert.equal(b.consent.choices().analytics || b.consent.choices().ads, false);
});

test("verification for one provider does not enable the other", async () => {
  const b = browser(granted, { cold: true });
  b.status.consent = 409;
  b.app.observeLanding();
  await b.signIn();
  assert.equal(b.ga("landing_view"), 1);
  assert.equal(b.scripts.length, 1);
  assert.match(b.scripts[0], /googletagmanager/);
  assert.equal(b.consent.choices().ads, false);
});

test("a pending access check and an out-of-date grant response cannot activate providers", async () => {
  const b = browser(granted, { cold: true });
  await b.signIn("alice", null);
  assert.deepEqual(b.calls, []);
  assert.deepEqual(b.scripts, []);
  const release = b.hold();
  await b.signIn("alice");
  assert.equal(b.calls.length, 2);
  b.app.setConsent(false, false);
  release();
  await settled();
  assert.deepEqual(b.scripts, []);
  assert.equal(b.calls.filter(c => !c.granted).length, 2);
});

test("an anonymous visit waits for auth, then uses local consent until sign-in", async () => {
  const b = browser(granted);
  b.app.observeLanding();
  assert.equal(b.ga("landing_view"), 0);
  await b.signIn(null);
  assert.equal(b.ga("landing_view"), 1);
  assert.deepEqual(b.calls, []);
  const release = b.hold();
  await b.signIn("alice");
  b.app.track("demo_started");
  assert.equal(b.ga("demo_started"), 0);
  assert.deepEqual(b.pixel.at(-1), ["consent", "revoke"]);
  release();
  await settled();
  b.app.track("demo_started");
  assert.equal(b.ga("demo_started"), 1);
  assert.equal(b.ga("landing_view"), 1);
});

test("reconnects coalesce and passive grants cannot override a remote withdrawal", async () => {
  const b = browser(granted);
  await b.signIn();
  b.calls.length = 0;
  b.refuseGrant();
  for (let n=0; n<3; n++) b.events.online();
  await settled();
  assert.equal(b.calls.length, 2);
  assert.ok(b.calls.every(call => call.decision_at === 0));
  assert.equal(b.consent.choices().analytics || b.consent.choices().ads, false);
  b.app.track("demo_started");
  assert.equal(b.ga("demo_started"), 0);
});

test("decline takes immediate precedence over readable grants when writes fail", async () => {
  const b = browser(granted);
  await b.signIn();
  b.calls.length = 0;
  b.blockWrites();
  b.app.setConsent(false, false);
  b.app.track("demo_started");
  await settled();
  assert.equal(b.consent.storageFailed(), true);
  assert.equal(b.ga("demo_started"), 0);
  assert.equal(b.calls.length, 2);
  assert.ok(b.calls.every(call => call.granted === false && call.decision_at > 0));
  assert.ok(b.pixel.some(args => args[1] === "revoke"));
});

test("declined signups stay discarded on opt-in and regrant", async () => {
  const b = browser();
  b.app.setConsent(false, false);
  b.app.trackSignup("alice");
  await b.signIn();
  b.app.setConsent(true, true);
  await settled();
  b.app.setConsent(false, false);
  b.app.setConsent(true, true);
  await settled();
  assert.ok(!b.calls.some(c => c.signup || c.endpoint === "signup"));
  for (const name of ["analytics","consent"]) {
    assert.deepEqual(b.calls.filter(c => c.endpoint === name).map(c => c.granted), [false,true,false,true]);
  }
});

test("an undecided legacy signup waits for matching consent and honors server eligibility", async () => {
  for (const [uid, accepted] of [["alice",true], ["alice",false], ["bob",true]]) {
    const b = browser(legacy, {accepted});
    await b.signIn(uid);
    assert.equal(b.calls.length, 0);
    assert.equal(b.storage.get("flowui.adSignup"), "alice");
    b.app.setConsent(true,false);
    await settled();
    const ad = b.calls.filter(c => ["consent","signup"].includes(c.endpoint));
    assert.deepEqual(ad.map(c => c.endpoint), uid === "alice" ? ["consent","signup"] : ["consent"]);
    assert.equal(ad[0].source.utm_campaign, uid === "alice" ? "spring" : undefined);
    assert.equal(b.pixel.some(p => p[1] === "CompleteRegistration"), uid === "alice" && accepted);
    assert.ok(!b.storage.has("flowui.adSignup"));
  }
});

test("email sign-in only carries eligible codes and each provider counts signup once", async () => {
  const b = browser({}, {search:"?oobCode=credential&utm_campaign=spring&fbclid=mock"});
  assert.equal(b.storage.size, 0);
  assert.equal(b.pixel.length, 0);
  b.location.search = "";
  b.app.trackSignup("alice");
  await b.signIn();
  b.app.setConsent(true,true);
  await settled();
  b.events.online();
  await settled();
  assert.equal(b.calls.filter(c => c.signup).length, 1);
  const signup = b.calls.filter(c => c.endpoint === "signup");
  assert.equal(signup.length, 1);
  assert.equal(signup[0].source.utm_campaign, "spring");
  assert.ok(!JSON.stringify(b.calls).includes("credential"));
  b.app.setConsent(false,false);
  await settled();
  b.app.setConsent(true,true);
  await settled();
  assert.equal(b.calls.filter(c => c.signup).length, 1);
});

test("pricing remains observable after opt-in and signup URL alone does not count", async () => {
  const b = browser({}, { hash: "#/signup" });
  await b.signIn();
  b.app.observePricing();
  b.pricing(true);
  b.pricing(false);
  b.app.setConsent(false,true);
  assert.equal(b.ga("pricing_viewed"), 0);
  b.pricing(true);
  assert.equal(b.ga("pricing_viewed"), 0);
  await settled();
  b.pricing(true);
  assert.equal(b.ga("pricing_viewed"), 1);
  assert.equal(b.ga("signup_started"), 0);
  assert.deepEqual(b.pixel, [["consent","revoke"]]);
  const signedIn = browser(granted, {hash: "#/signup"});
  await signedIn.signIn();
  assert.equal(signedIn.ga("signup_started"),0);
});

test("switching accounts rotates GA identity without reusing the URL campaign", async () => {
  const b = browser(granted, {search: "?utm_source=partner"});
  await b.signIn("alice");
  await b.signIn("bob");
  await b.signIn(null);
  await b.signIn("charlie");
  const hits = b.calls.filter(c => c.client_id);
  assert.equal(new Set(hits.map(c => c.client_id)).size, 3);
  assert.deepEqual(hits.map(c => c.last.source), ["partner","direct","direct"]);
  assert.ok(hits[0].touch_at > 0 && hits[1].touch_at === 0);
  const ads = b.calls.filter(c => c.endpoint === "consent");
  assert.deepEqual(ads.map(c => c.source.utm_source), ["partner", undefined, undefined]);
});

test("a second tab's decline stops events without overriding its decision", async () => {
  const b = browser(granted);
  await b.signIn();
  b.storage.set("flowui.analyticsConsent","denied");
  b.events.storage({key:"flowui.analyticsConsent"});
  b.app.track("demo_opened");
  assert.equal(b.ga("demo_opened"),0);
  assert.equal(b.consent.choices().ads,true);
});

import assert from "node:assert/strict";
import test from "node:test";
import { attribute, direct, restoreAttribution, tag, touch } from "../src/analytics/attribution.ts";

test("a direct return or checkout redirect keeps the last campaign and the original source", () => {
  const origin = "flowui.studio";
  const arrival = touch("?utm_source=search&utm_medium=cpc&utm_campaign=first", "", origin);
  const next = touch("?utm_source=partner&utm_campaign=second", "", origin);
  const data = attribute(attribute(null, arrival), next);
  assert.deepEqual(data, { first: arrival, last: next });
  for (const ref of ["", "https://flowui.studio/ai-video-workflow", "https://checkout.stripe.com/pay",
    "https://accounts.google.com", "https://flowui-studio.firebaseapp.com/__/auth/handler"]) {
    assert.deepEqual(attribute(data, touch("", ref, origin)), data);
  }
  assert.deepEqual(attribute(null, null), { first: direct, last: direct });
});

test("discard corrupt identifiers and unapproved attribution fields on reload", () => {
  const data = {client_id: crypto.randomUUID(), first: direct, last: direct};
  for (const raw of ["{", null, JSON.stringify({...data, client_id:"user@example.com"}),
    JSON.stringify({...data, first:{source:"person@example.org"}})]) {
    assert.equal(restoreAttribution(raw), null);
  }
  assert.deepEqual(restoreAttribution(JSON.stringify({...data,
    last: {...direct, campaign:"private title", email:"person@example.org"}})), data);
});

test("only campaign codes and referring hosts enter analytics", () => {
  assert.deepEqual(touch("?email=secret&fbclid=private", "https://docs.example/search?q=private", "flowui.studio"),
    { source: "docs.example", medium: "referral", campaign: "" });
  for (const input of ["name@example.com", "private project", "https://flowui.studio/#/project/x",
    "1234567890", "a".repeat(65)]) assert.equal(tag(input), "");
  assert.equal(touch("?utm_source=someone%40example.com", "", "flowui.studio"), null);
});

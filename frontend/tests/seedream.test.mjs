import assert from "node:assert/strict";
import test from "node:test";
import { DEMO_MODELS } from "../src/showcase/demoModels.ts";
import { creditsFor } from "../src/store/credits.ts";

test("the Seedream image picker quotes the resolution and references before discount", () => {
  const price = (id, quality, inputs, discount_pct = 0) => {
    const model = DEMO_MODELS.find((m) => m.kind === "image" && m.id === id);
    return creditsFor(model, { kind: "image", quality }, { discount_pct }, 0, inputs);
  };
  assert.equal(price("seedream-4.5", "high", 3), 5);
  assert.equal(price("seedream-5.0-lite", "auto", 3), 5);
  assert.equal(price("seedream-5.5", "low", 0), 3);
  assert.equal(price("seedream-5.5", "medium", 0), 5);
  assert.equal(price("seedream-5.5", "auto", 1), 6);
  assert.equal(price("seedream-5.5", "high", 2), 12);
  assert.equal(price("seedream-5.5", "high", 2, 18), 10);
});

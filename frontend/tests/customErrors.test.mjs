import assert from "node:assert/strict";
import test from "node:test";
import { customErrorMessage } from "../src/customErrors.ts";

test("OpenRouter face rejections identify the original input in both languages", () => {
  const raw = "OpenRouter 400: HTTP 400: The request failed because the input image 'content[1]' may contain real person. To use a face, generate it with bytedance-seed/seedream-5-5";
  for (const message of [raw, "OpenRouter: Input image content[12] may contain a real person."]) {
    for (const language of ["en", "zh"]) {
      const text = customErrorMessage(message, language);
      assert.match(text, /Seedream 5\.0 Lite/);
      assert.match(text, /Seedream 5\.5/);
      assert.match(text, language === "en" ? /unedited.*30 days/ : /未经修改.*30 天/);
      assert.ok(text.includes(message.match(/content\[\d+\]/)[0]));
      assert.doesNotMatch(text, /HTTP|\{input\}|bytedance-seed/);
    }
  }
  const unnamed = customErrorMessage("OpenRouter: input image may contain a real person", "en");
  assert.doesNotMatch(unnamed, /content\[|\{input\}|\(\)/);
});

test("unrelated failures keep their normal error handling", () => {
  for (const raw of [
    "OpenRouter 400: input image too large",
    "OpenRouter 400: input video may contain real person",
    "Other service: input image may contain real person",
    "OpenRouter 429: rate limit",
  ]) {
    assert.equal(customErrorMessage(raw, "en"), undefined);
  }
});

test("custom workflow guidance requires its structured reason and code", () => {
  const detail = { code: "workflow_blocked", context: { reason: "slot_kind" } };
  assert.match(customErrorMessage("blocked", "en", detail), /changed type/);
  assert.match(customErrorMessage("blocked", "zh", detail), /步骤类型/);
  assert.equal(customErrorMessage("blocked", "en", { ...detail, code: "not_found" }), undefined);
});

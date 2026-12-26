import assert from "node:assert/strict";
import test from "node:test";
import { currentStepKey, stepViews } from "../src/workflow/status.ts";

test("resume at the first unfinished step even when later steps have results", () => {
  const steps = ["script", "visuals", "storyboard", "videos"].map((key) => ({ key }));
  const output = (workflow_step) => ({ workflow_step, prompt: "", selected_output_id: "out" });
  const nodes = { script: output("script"), board: output("storyboard") };
  const resume = () => currentStepKey("Brief", stepViews({ steps }, nodes, {}));
  assert.equal(resume(), "visuals");
  nodes.image = output("visuals");
  assert.equal(resume(), "videos");
});

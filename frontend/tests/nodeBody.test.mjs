import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

// Render the real card against an isolated store, without Firebase or a listener.
let server, state, render, imageQuote;
before(async () => {
  globalThis.location = new URL("http://localhost/");
  globalThis.document = { documentElement: {} };
  globalThis.window = { addEventListener() {}, removeEventListener() {}, location };
  Object.defineProperty(globalThis, "localStorage", {
    value: { getItem: (key) => key === "flowui.language" ? "en" : null, setItem() {} },
    configurable: true,
  });
  server = await createServer({
    envDir: false, cacheDir: "node_modules/.vite-node-tests",
    server: { middlewareMode: true, watch: null, ws: false, hmr: false, preTransformRequests: false },
    optimizeDeps: { noDiscovery: true, include: [] },
  });
  const { NodeBody } = await server.ssrLoadModule("/src/node/NodeBody.tsx");
  const { useCanvas } = await server.ssrLoadModule("/src/store/canvas.ts");
  const billing = await server.ssrLoadModule("/src/store/billing.ts");
  const { DEMO_MODELS } = await server.ssrLoadModule("/src/showcase/demoModels.ts");
  Object.assign(billing.useBilling.getInitialState(), {
    models: DEMO_MODELS, billing: { rules: { discount_pct: 0 } },
  });
  imageQuote = billing.imageQuote;
  state = useCanvas.getInitialState();
  render = (nodeId) => renderToStaticMarkup(createElement(NodeBody, { nodeId }));
});
after(async () => server?.close());

test("a polled failure displays guidance with the provider input ID", () => {
  state.nodes.clip = {
    id: "clip", kind: "video", prompt: "",
    params: { kind: "video", model: "seedance-2.0", resolution: "480p", ratio: "9:16", duration_s: 4 },
  };
  const error = "OpenRouter 400: HTTP 400: input image 'content[2]' may contain real person.";
  state.jobs.clip = { status: "failed", error };
  const html = render("clip");
  assert.match(html, /role="alert".*content\[2\].*Seedream 5\.5.*30 days/);
  assert.doesNotMatch(html, /HTTP 400/);
  assert.equal(state.jobs.clip.error, error);
});

test("before autosave, the price cap and rendered card count new references once", () => {
  state.nodes.frame = { id: "frame", kind: "image", name: "Frame", selected_output_id: "out" };
  state.nodes.still = {
    id: "still", kind: "image", prompt: "Frame next to Frame",
    params: { kind: "image", model: "seedream-5.5", quality: "auto", size: "auto" },
  };
  state.unsavedPrompts.still = true;
  const html = render("still");
  assert.match(html, /class="cost">6 credits/);
  assert.match(html, /value="medium" selected="">1\.5K/);
  assert.equal(imageQuote("still", state).credits, 6);
  state.edges = [{ source_node_id: "frame", target_node_id: "still" }];
  state.nodes.still.prompt = "New scene";
  assert.equal(imageQuote("still", state).credits, 5);
});

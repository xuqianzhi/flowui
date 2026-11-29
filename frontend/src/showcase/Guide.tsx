// The demo's guide: one step at a time. The next action is worked
// out from the project itself (the first not done yet), so it keeps up
// whatever order the visitor clicks in. While that action's step isn't
// open, it points at the step in the workflow bar instead. English only, like
// the rest of what signed-out visitors see.
import { useReactFlow, type ReactFlowInstance } from "@xyflow/react";
import { useEffect, useRef, useState } from "react";
import { isActive } from "../api/types";
import { useCanvas } from "../store/canvas";
import { useView } from "../store/view";
import type { CanvasState } from "../store/types";

interface Action {
  step: string;
  button: "run" | "generate";
  /** On the step's button. */
  text: string;
  /** On the step in the workflow bar, while it isn't open. */
  openText: string;
}

const NEXT = "Continue to next step";

const INTRO = "Let's make a product ad.";
const INSTRUCTION = "The instruction AI follows.";
// Explanations, each shown once with a "Got it": on Scene descriptions'
// "How many" before its button, and on the Hook_Image node's prompt on the
// canvas (it mentions Product_Photo), before the keyframe
// images are generated.
const EXPLAIN = {
  count: "We're making 5 scenes, so we need 5 scene descriptions",
  links:
    "Auto linking: typing Product_Photo in the prompt automatically creates a link",
};
const LINKED_PROMPT = "Hook_Image";
type Explain = keyof typeof EXPLAIN;
const BUSY = { run: "AI writing…", generate: "AI generating…" };

const ACTIONS: Action[] = [
  { step: "plan", button: "run", text: "Step 1: generate an Ad plan", openText: "Work on the ad plan" },
  { step: "scene", button: "run", text: "Step 2: write the scene descriptions", openText: NEXT },
  { step: "person", button: "run", text: "Describe the character once, in words", openText: NEXT },
  {
    step: "keyframe",
    button: "run",
    text: "Write individual image prompts before generating to avoid token wasting",
    openText: NEXT,
  },
  { step: "keyframe", button: "generate", text: "Generate the keyframe images", openText: NEXT },
  { step: "video", button: "run", text: "Fill in video prompts", openText: NEXT },
  { step: "video", button: "generate", text: "Generate the videos", openText: NEXT },
];

const stepNodes = (s: CanvasState, step: string) =>
  Object.values(s.nodes).filter((n) => n.workflow_step === step);

/** The prompt card of the canvas node called `name`, as a CSS selector
    ("" if there's no such node). */
function promptSelector(s: CanvasState, name: string): string {
  const node = Object.values(s.nodes).find((n) => n.name === name);
  return node ? `.react-flow__node[data-id="${node.id}"] .gen-node__card` : "";
}

function done(s: CanvasState, action: Action): boolean {
  const nodes = stepNodes(s, action.step);
  if (!nodes.length) return false;
  return action.button === "run" || nodes.every((n) => n.selected_output_id);
}

function busy(s: CanvasState, action: Action): boolean {
  if (s.runs[action.step]?.status === "running") return true;
  return stepNodes(s, action.step).some((n) => isActive(s.jobs[n.id]));
}

// Sizes, in px: the ring's gap around its target, the bubble's gap from
// it and its width, the room it needs below, and its margin from the edges.
const RING_PAD = 6;
const BUBBLE_GAP = 14;
// (The bubble's CSS max-width plus EDGE: change them together.)
const BUBBLE_WIDTH = 300;
const ROOM_BELOW = 130;
const EDGE = 12;
const POLL_MS = 200;

/** What to point at and say: the instruction first (every step's run is
    given it), then the action's step if it isn't open, then its button
    (with an explanation first where there is one). `explain`: the bubble
    explains rather than asks for a click, so it has a "Got it". */
function pointAt(
  action: Action,
  o: {
    seenInstruction: boolean;
    seen: ReadonlySet<Explain>;
    /** The prompt that shows auto linking (see LINKED_PROMPT). */
    linked: string;
    first: boolean;
    open: boolean;
    working: boolean;
  },
): { target: string; text: string; explain?: Explain } {
  if (o.first && !o.seenInstruction) {
    return { target: '[data-guide="nav-instruction"]', text: INSTRUCTION };
  }
  if (!o.open) return { target: `[data-guide="step-${action.step}"]`, text: action.openText };
  if (!o.working && action.step === "scene" && !o.seen.has("count")) {
    return { target: '[data-guide="count"]', text: EXPLAIN.count, explain: "count" };
  }
  if (!o.working && action.step === "keyframe" && action.button === "generate") {
    if (!o.seen.has("links") && o.linked) {
      return { target: o.linked, text: EXPLAIN.links, explain: "links" };
    }
  }
  return {
    target: `[data-guide="${action.button}"]`,
    text: o.working ? BUSY[action.button] : action.text,
  };
}

export function Guide({
  signedIn,
  onSignUp,
  onRestart,
}: {
  signedIn: boolean;
  onSignUp: () => void;
  onRestart: () => void;
}) {
  const index = useCanvas((s) => ACTIONS.findIndex((a) => !done(s, a)));
  const action = index === -1 ? null : ACTIONS[index]!;
  const working = useCanvas((s) => (action ? busy(s, action) : false));
  const activeStep = useCanvas((s) => s.activeStep);
  const flow = useReactFlow();
  const [closed, setClosed] = useState(false);
  const [seenInstruction, setSeenInstruction] = useState(false);
  const [started, setStarted] = useState(false);
  const [seen, setSeen] = useState<ReadonlySet<Explain>>(new Set());
  const linked = useCanvas((s) => promptSelector(s, LINKED_PROMPT));

  const pointer = action
    ? pointAt(action, {
        seenInstruction,
        seen,
        linked,
        first: index === 0,
        open: activeStep === action.step,
        working,
      })
    : null;
  // Bring into view what the last action made, or the linked nodes while
  // auto linking is explained.
  const shown = index === -1 ? ACTIONS.at(-1)!.step : ACTIONS[index - 1]?.step;
  const explaining = pointer?.explain;
  useEffect(() => {
    const s = useCanvas.getState();
    // The linked node alone is framed, close enough to read its prompt.
    const nodes =
      explaining === "links"
        ? Object.values(s.nodes).filter((n) => n.name === LINKED_PROMPT)
        : shown
          ? stepNodes(s, shown)
          : [];
    if (!nodes.length) return;
    // The links need the whole canvas: close the left menu's panel.
    if (explaining === "links") useView.getState().setSidebarPanel(null);
    const timer = setTimeout(() => frameInView(flow, nodes.map((n) => n.id)), 300);
    return () => clearTimeout(timer);
  }, [shown, index, explaining, flow]);

  const rect = useTargetRect(pointer?.target ?? null, () => {
    if (document.querySelector('[data-guide="description"]')) setSeenInstruction(true);
  });

  if (!started && index === 0) {
    return (
      <div className="guide">
        <div className="guide__bubble guide__bubble--intro">
          {INTRO}
          <button type="button" className="button button--small" onClick={() => setStarted(true)}>
            Start
          </button>
        </div>
      </div>
    );
  }
  if (!action) {
    if (closed) return null;
    return (
      <div className="guide-done" role="dialog" aria-labelledby="guide-done-title">
        <h2 id="guide-done-title">Your 30-second ad is ready</h2>
        <p>
          One product photo, five steps, five videos. Change the product and the same steps make
          the next ad.
        </p>
        <div className="guide-done__actions">
          <button type="button" className="button" onClick={onRestart}>
            Start over
          </button>
          <button type="button" className="button" onClick={() => setClosed(true)}>
            Look around
          </button>
          <button type="button" className="button button--primary" onClick={onSignUp}>
            {signedIn ? "Go to dashboard" : "Sign up free"}
          </button>
        </div>
      </div>
    );
  }
  if (!rect || !pointer) return null;
  // Below the target, else above it, else (a big target) inside its bottom.
  const below = window.innerHeight - rect.bottom > ROOM_BELOW;
  const above = rect.top > ROOM_BELOW;
  const left = Math.min(Math.max(EDGE, rect.left), window.innerWidth - BUBBLE_WIDTH);
  const place = below
    ? { left, top: rect.bottom + BUBBLE_GAP }
    : above
      ? { left, bottom: window.innerHeight - rect.top + BUBBLE_GAP }
      : { left: left + BUBBLE_GAP, bottom: window.innerHeight - rect.bottom + BUBBLE_GAP };
  return (
    <div className="guide" aria-live="polite">
      <div
        className={`guide__ring${working ? " is-busy" : ""}`}
        style={{
          left: rect.left - RING_PAD,
          top: rect.top - RING_PAD,
          width: rect.width + 2 * RING_PAD,
          height: rect.height + 2 * RING_PAD,
        }}
      />
      <div
        className="guide__bubble"
        style={place}
      >
        {working && <span className="spinner" />} {pointer.text}
        {pointer.explain && (
          <button
            type="button"
            className="button button--small"
            onClick={() => setSeen((prev) => new Set(prev).add(pointer.explain!))}
          >
            Got it
          </button>
        )}
      </div>
    </div>
  );
}

/** Fit `ids` into the part of the canvas no panel covers (the left menu's
    panel and the step panel sit over it). */
function frameInView(flow: ReactFlowInstance, ids: string[]) {
  const canvas = document.querySelector(".react-flow")?.getBoundingClientRect();
  if (!canvas) return;
  const rightOf = (sel: string) => document.querySelector(sel)?.getBoundingClientRect().right;
  const left = Math.max(canvas.left, rightOf(".sidebar__rail") ?? 0, rightOf(".sidebar__panel") ?? 0);
  const right = Math.min(
    canvas.right,
    document.querySelector(".step-panel")?.getBoundingClientRect().left ?? canvas.right,
  );
  const width = right - left;
  const height = canvas.height;
  if (width < 100) return;
  const bounds = flow.getNodesBounds(ids);
  const zoom = Math.min((width * 0.85) / bounds.width, (height * 0.85) / bounds.height, 0.9);
  void flow.setViewport(
    {
      x: left - canvas.left + width / 2 - (bounds.x + bounds.width / 2) * zoom,
      y: height / 2 - (bounds.y + bounds.height / 2) * zoom,
      zoom,
    },
    { duration: 500 },
  );
}

/** Where `selector` is on screen (all its matches together), checked every
    POLL_MS as the page changes; `onTick` runs on each check too. */
function useTargetRect(selector: string | null, onTick: () => void): DOMRect | null {
  const [rect, setRect] = useState<DOMRect | null>(null);
  const tick = useRef(onTick);
  tick.current = onTick;
  useEffect(() => {
    const measure = () => {
      tick.current();
      const rects = selector
        ? [...document.querySelectorAll(selector)].map((el) => el.getBoundingClientRect())
        : [];
      const next = rects.length ? union(rects) : null;
      setRect((prev) => (sameRect(prev, next) ? prev : next));
    };
    measure();
    const timer = setInterval(measure, POLL_MS);
    return () => clearInterval(timer);
  }, [selector]);
  return rect;
}

function union(rects: DOMRect[]): DOMRect {
  const left = Math.min(...rects.map((r) => r.left));
  const top = Math.min(...rects.map((r) => r.top));
  const right = Math.max(...rects.map((r) => r.right));
  const bottom = Math.max(...rects.map((r) => r.bottom));
  return new DOMRect(left, top, right - left, bottom - top);
}

function sameRect(a: DOMRect | null, b: DOMRect | null): boolean {
  if (!a || !b) return a === b;
  return a.left === b.left && a.top === b.top && a.width === b.width && a.height === b.height;
}

// The demo's guide: a short tour with one stop per feature. It opens on the
// finished ad, with the collection's Workflows page dimmed behind; that page is
// the first stop, then the project in the basic view, whose pages it opens
// itself, and it ends on the canvas. The next action is worked out from the
// project itself (the first not done yet). The thing to click flashes, and a
// bubble right by it says what to do. The bubble is put into the page itself,
// so it scrolls with its target; the page makes room for it, except on a card,
// where it floats. If the visitor is on another page, what flashes is the step
// in the workflow bar. English only, like the rest of what signed-out visitors
// see.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { isActive } from "../api/types";
import { useCanvas } from "../store/canvas";
import { isEmpty } from "../workflow/status";
import { useView } from "../store/view";
import type { CanvasState } from "../store/types";
import acAd from "./ac-ad.mp4";
import acPoster from "./ac-ad-poster.jpg";

interface Action {
  step: string;
  button: "run" | "generate";
  /** On the step's button. */
  text: string;
  /** What to scroll to the top of the screen, in place of centring the button. */
  scrollTop?: string;
  /** The bubble points at this instead of the button. */
  about?: string;
  /** Ringed until the button is clicked, in place of what the bubble points
      at (so list the button too). */
  ring?: string;
  /** Typed into the step's instruction box as the stop opens. */
  fill?: string;
}

// The other steps' results arrive with these (see demoServer.ts).
const ACTIONS: Action[] = [
  {
    step: "plan",
    button: "run",
    text: "AI writing is based on your input and instruction",
    // The instruction is there to open, not required.
    ring: '[data-guide="run"], [data-guide="nav-instruction"]',
  },
  {
    step: "scene",
    button: "run",
    text: "Any number of outputs for each step, done in 1 click",
  },
  // Its prompts came with the scenes, so Generate is ready to click.
  {
    step: "person",
    button: "generate",
    text: "You can add special instruction for each step",
    about: ".run__box",
    // The whole form, so the button stands out as where it ends.
    ring: '.run, [data-guide="generate"]',
    fill: "Show each character from the front, the side and the back, standing in a relaxed pose on a plain white background.",
  },
  // On one node's own bottom row (see LINKED_PROMPT), not the step's button:
  // the others follow by themselves.
  {
    step: "keyframe",
    button: "generate",
    text: "You can pick model & update prompt with AI",
  },
  {
    step: "video",
    button: "run",
    text: "Get prompts and check first, avoid token waste",
  },
  {
    step: "video",
    button: "generate",
    text: "Now click",
    // The prompts are in: from the button that got them, down to the results.
    scrollTop: '[data-guide="run"]',
  },
];

const INTRO = "Let's make this AC ad using FlowUI";
const CUSTOMIZE = "Set up a reusable workflow";
/** The workflow's steps, on the collection's Workflows page. */
const WORKFLOW_STEPS = ".designer__steps";
const RETURN = "Continue here";
// Features pointed out with a "Got it": auto linking, on the Heat_Image node's
// card (its prompt names the character) before the images are generated, and
// downloading, once the videos are made.
const EXPLAIN = {
  links: "Previous assets are auto referenced by simply typing the names",
  download: "Download every video in order.",
};
const LINKED_PROMPT = "Heat_Image";
const DOWNLOAD = '[data-guide="download"]';
type Explain = keyof typeof EXPLAIN;
const BUSY = { run: "AI writing…", generate: "AI generating…" };
/** How long what was just made is shown before the next page opens. */
const PAUSE_MS = 1500;
const REST_MS = 1500;

const stepNodes = (s: CanvasState, step: string) =>
  Object.values(s.nodes).filter((n) => n.workflow_step === step);

/** The card of the node called `name`, as a CSS selector ("" if there's no
    such node). */
function promptSelector(s: CanvasState, name: string): string {
  const node = Object.values(s.nodes).find((n) => n.name === name);
  return node ? `.basic-card[data-node-id="${node.id}"]` : "";
}

function done(s: CanvasState, action: Action): boolean {
  const nodes = stepNodes(s, action.step);
  if (!nodes.length) return false;
  if (action.button === "run") return nodes.every((n) => !isEmpty(n));
  return nodes.every((n) => n.selected_output_id);
}

/** Whether the demo has been walked through. */
export function useDemoDone(): boolean {
  return useCanvas((s) => ACTIONS.every((a) => done(s, a)));
}

function busy(s: CanvasState, action: Action): boolean {
  if (s.runs[action.step]?.status === "running") return true;
  return stepNodes(s, action.step).some((n) => isActive(s.jobs[n.id]));
}

const POLL_MS = 200;
/** A bubble beside a card, as in styles.css. */
const BESIDE_PX = 166;
/** Where the tour's videos are, and its last stop. */
const LAST_STEP = "video";

/** What the bubble says, and what flashes. `got`: it points a feature out
    rather than asks for a click, so the bubble has a "Got it". */
function pointAt(
  action: Action | null,
  o: {
    seen: ReadonlySet<Explain>;
    /** The card that shows auto linking (see LINKED_PROMPT). */
    linked: string;
    /** It has its image. */
    linkedDone: boolean;
    activeStep: string | null;
    working: boolean;
  },
): { target: string; text: string; got?: Explain; skip?: boolean } | null {
  if (!action && o.seen.has("download")) return null;
  const step = action?.step ?? LAST_STEP;
  if (o.activeStep !== step) return { target: `[data-guide="step-${step}"]`, text: RETURN };
  if (!action) return { target: DOWNLOAD, text: EXPLAIN.download, got: "download" };
  if (step === "keyframe" && o.linked) {
    if (!o.working && !o.linkedDone && !o.seen.has("links")) {
      return { target: o.linked, text: EXPLAIN.links, got: "links" };
    }
    const made = o.working || o.linkedDone;
    return {
      target: `${o.linked} .gen-node__bar`,
      text: made ? BUSY.generate : action.text,
      // A "Continue", for going on without picking or generating here.
      skip: !made,
    };
  }
  if (action.about && !o.working) return { target: action.about, text: action.text };
  return {
    target: `[data-guide="${action.button}"]`,
    text: o.working ? BUSY[action.button] : action.text,
  };
}

export function Guide({
  designing,
  onDesigned,
  signedIn,
  onSignUp,
  onRestart,
}: {
  /** The collection's Workflows page is showing. */
  designing: boolean;
  onDesigned: () => void;
  signedIn: boolean;
  onSignUp: () => void;
  onRestart: () => void;
}) {
  const index = useCanvas((s) => ACTIONS.findIndex((a) => !done(s, a)));
  const action = index === -1 ? null : ACTIONS[index]!;
  const working = useCanvas((s) => (action ? busy(s, action) : false));
  const activeStep = useCanvas((s) => s.activeStep);
  const setView = useView((s) => s.setDemoView);
  const [closed, setClosed] = useState(false);
  const [started, setStarted] = useState(false);
  const [seen, setSeen] = useState<ReadonlySet<Explain>>(new Set());
  const linked = useCanvas((s) => promptSelector(s, LINKED_PROMPT));
  const linkedDone = useCanvas((s) =>
    Boolean(stepNodes(s, "keyframe").find((n) => n.name === LINKED_PROMPT)?.selected_output_id),
  );
  // Once that node's image is made, the step's others are made too.
  const rest = action?.step === "keyframe" && linkedDone && !working;
  useEffect(() => {
    if (!rest) return;
    const timer = setTimeout(
      () => void useCanvas.getState().generateStep("keyframe", "empty"),
      REST_MS,
    );
    return () => clearTimeout(timer);
  }, [rest]);
  // The action whose page the guide has opened: until it's this one, what was
  // just made is still being shown.
  const [opened, setOpened] = useState<number | null>(null);
  const moving = !designing && opened !== index;

  useEffect(() => {
    if (designing) return;
    const step = index === -1 ? LAST_STEP : ACTIONS[index]!.step;
    const timer = setTimeout(
      () => {
        useCanvas.getState().openStep(step);
        setOpened(index);
      },
      index === 0 ? 0 : PAUSE_MS,
    );
    return () => clearTimeout(timer);
  }, [designing, index]);

  const pointer =
    designing || moving ? null : pointAt(action, { seen, linked, linkedDone, activeStep, working });
  // Scroll the page to what to do next: what's pointed at, or, for the
  // workflow bar (outside the page), the top of the page.
  const target = pointer?.target ?? null;
  const explaining = pointer?.got;
  // Only once the button is what's pointed at (not the step in the bar).
  const scrollTop = target === `[data-guide="${action?.button}"]` ? action?.scrollTop : undefined;
  useEffect(() => {
    if (!target) return;
    const timer = setTimeout(() => {
      const outside = target.startsWith('[data-guide="step-');
      // The workflow bar scrolls sideways on a narrow screen. At once: two
      // smooth scrolls at a time would cut each other off.
      if (outside) {
        document.querySelector(target)?.scrollIntoView({ block: "nearest", inline: "nearest" });
      }
      // A card can be taller than the page: to the bubble on its prompt.
      const wanted = target.startsWith(".basic-card") ? ".guide-note .guide__bubble" : target;
      const element = document.querySelector(scrollTop ?? (outside ? ".basic__results" : wanted));
      element?.scrollIntoView({
        behavior: "smooth",
        block: scrollTop || outside ? "start" : "center",
      });
    }, 300);
    // Something redrawing the page can stop a smooth scroll short: if what to
    // read is still out of sight after one, go straight to it.
    const check = setTimeout(() => {
      const note = document.querySelector(".guide-note");
      const at = note?.getBoundingClientRect();
      if (at && (at.top < 0 || at.bottom > window.innerHeight)) {
        note!.scrollIntoView({ block: "center" });
      }
    }, 1200);
    return () => {
      clearTimeout(timer);
      clearTimeout(check);
    };
  }, [target, index, scrollTop]);

  // The stop's instruction, typed into the box once the step's page is open.
  const fill = !designing && !moving && activeStep === action?.step ? action?.fill : undefined;
  useEffect(() => {
    if (!fill) return;
    const timer = setTimeout(() => {
      const box = document.querySelector<HTMLTextAreaElement>(`#run-${action!.step}`);
      if (!box || box.value) return;
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(box, fill);
      box.dispatchEvent(new Event("input", { bubbles: true }));
    }, 200);
    return () => clearTimeout(timer);
  }, [fill, action]);

  // A card's prompt is folded: opened while it's what is explained.
  useEffect(() => {
    if (explaining !== "links" || !target) return;
    const card = document.querySelector<HTMLElement>(target);
    if (!card) return;
    card.dataset.explained = "";
    return () => {
      delete card.dataset.explained;
    };
  }, [explaining, target]);

  // The stop's own ring, while it's waiting on the visitor (not while they're
  // being sent back to its page).
  const atStop =
    !working && (target === action?.about || target === `[data-guide="${action?.button}"]`);
  const ringed = (atStop && action?.ring) || target;
  // Auto linking: one ring from the card's references down to its bottom.
  const parts = explaining === "links" ? `${target} .gen-node__card` : ringed;
  useHighlight(designing ? (started ? WORKFLOW_STEPS : null) : parts, working);

  if (!started) {
    return (
      // A click anywhere starts the tour (the video's own controls excepted).
      <div className="guide-dim guide-dim--start" onClick={() => setStarted(true)}>
        <div className="guide-intro">
          <AdVideo />
          <div className="guide__bubble guide__bubble--intro">
            {INTRO}
            {/* Its click reaches the overlay's. */}
            <button type="button" className="button button--small">
              Start
            </button>
          </div>
        </div>
      </div>
    );
  }
  if (designing) {
    return (
      <Bubble about={WORKFLOW_STEPS}>
        {CUSTOMIZE}
        <button type="button" className="button button--small" onClick={onDesigned}>
          Continue
        </button>
      </Bubble>
    );
  }
  if (!action && !moving && seen.has("download")) {
    if (closed) return null;
    return (
      <div className="guide-dim">
        <div className="guide-done" role="dialog" aria-labelledby="guide-done-title">
          <h2 id="guide-done-title">Your 30-second ad is ready</h2>
          <p>
            This is <b>Canvas</b> view: see the whole workflow at once. Switch views at the top.
          </p>
          <div className="guide-done__actions">
            <button type="button" className="button" onClick={onRestart}>
              Start over
            </button>
            <button type="button" className="button" onClick={() => setClosed(true)}>
              Look around
            </button>
            <button type="button" className="button button--primary" onClick={onSignUp}>
              {signedIn ? "Dashboard" : "Sign up free"}
            </button>
          </div>
        </div>
      </div>
    );
  }
  if (!pointer) return null;
  const { got, skip } = pointer;
  return (
    // A new one for each message, to be placed afresh.
    <Bubble key={pointer.text} about={pointer.target}>
      {working && <span className="spinner" />} {pointer.text}
      {got && (
        <button
          type="button"
          className="button button--small"
          onClick={() => {
            setSeen((prev) => new Set(prev).add(got));
            // The last stop: the whole workflow on the canvas.
            if (got === "download") setView("canvas");
          }}
        >
          Got it
        </button>
      )}
      {skip && (
        <button
          type="button"
          className="button button--small"
          onClick={() => void useCanvas.getState().generateStep("keyframe", "empty")}
        >
          Continue
        </button>
      )}
    </Bubble>
  );
}

/** The finished ad, playing with its sound. A browser only allows that after
    the visitor has clicked something on the site (they did, to get here);
    where it doesn't, it plays muted, and the controls turn the sound on. */
function AdVideo() {
  const video = useRef<HTMLVideoElement>(null);
  useEffect(() => {
    const el = video.current;
    if (!el) return;
    el.play().catch(() => {
      el.muted = true;
      void el.play().catch(() => {});
    });
  }, []);
  return (
    <video
      ref={video}
      className="guide-intro__video"
      onClick={(e) => e.stopPropagation()}
      src={acAd}
      poster={acPoster}
      loop
      playsInline
      preload="metadata"
      controls
    />
  );
}

/** Where the bubble about `about` goes into the page, and which way its arrow
    points. */
function placeFor(about: string): {
  anchor: string;
  where: InsertPosition;
  arrow: "up" | "down" | "right";
} {
  // The workflow bar has no room inside: just under it.
  if (about.startsWith('[data-guide="step-')) {
    return { anchor: ".wf-bar", where: "afterend", arrow: "up" };
  }
  // The page's last row of buttons: above the row.
  if (about === DOWNLOAD) return { anchor: ".basic__nav", where: "beforebegin", arrow: "down" };
  // The workflow's steps: on the left, under the list of workflows, which
  // stays put as the steps scroll.
  if (about === WORKFLOW_STEPS) {
    return { anchor: ".designer__list", where: "beforeend", arrow: "right" };
  }
  // A card: floating over the page on its left (see float), so nothing moves.
  if (about.startsWith(".basic-card")) {
    return { anchor: about.split(" ")[0]!, where: "beforeend", arrow: "right" };
  }
  return { anchor: about, where: "afterend", arrow: "up" };
}

function isPlaced(anchor: Element, where: InsertPosition, note: Element): boolean {
  if (where === "afterend") return anchor.nextElementSibling === note;
  if (where === "beforeend") return anchor.lastElementChild === note;
  return anchor.previousElementSibling === note;
}

/** Line the bubble and its arrow up with what they are about. */
function aim(note: HTMLElement, target: Element) {
  const bubble = note.firstElementChild;
  if (!(bubble instanceof HTMLElement)) return;
  const at = target.getBoundingClientRect();
  const room = note.getBoundingClientRect();
  const middle = at.left + at.width / 2 - room.left;
  const width = bubble.offsetWidth;
  const left = Math.max(0, Math.min(middle - width / 2, note.clientWidth - width - 12));
  bubble.style.marginLeft = `${left}px`;
  const tip = Math.max(16, Math.min(middle - left, width - 16));
  bubble.style.setProperty("--tip", `${tip}px`);
}

/** Place a card's bubble, floating: beside the card where the page's margin is
    wide enough. Otherwise: for the card as a whole (auto linking), just above
    its references, over the picture area (empty until generated); for its
    bottom row, just under the card. */
function float(note: HTMLElement, card: Element, target: Element) {
  const row = target === card ? card.querySelector(".gen-node__refs") : target;
  const page = card.closest(".basic");
  if (!row || !page) return;
  const box = card.getBoundingClientRect();
  const at = row.getBoundingClientRect();
  const margin = box.left - page.getBoundingClientRect().left;
  const beside = margin >= BESIDE_PX;
  const arrow = beside ? "right" : target === card ? "down" : "up";
  note.className = `guide-note guide-note--${arrow}`;
  const top = {
    // Beside the bottom row, it ends level with it.
    right: target === card ? at.top - box.top : at.bottom - box.top - note.offsetHeight,
    down: at.top - box.top - note.offsetHeight,
    up: box.height,
  }[arrow];
  note.style.top = `${top}px`;
  // Above or under: starting out in what margin there is.
  note.style.left = beside ? "" : `${Math.min(0, 6 - margin)}px`;
}

/** What the guide says, put into the page by what it is about. */
function Bubble({ about, children }: { about: string; children: ReactNode }) {
  const [note] = useState(() => document.createElement("div"));
  useEffect(() => {
    const { anchor, where, arrow } = placeFor(about);
    note.className = `guide-note guide-note--${arrow}`;
    const place = () => {
      const by = document.querySelector(anchor);
      if (!by) return note.remove();
      // Again if the page has been redrawn around it.
      if (!isPlaced(by, where, note)) by.insertAdjacentElement(where, note);
      const target = document.querySelector(about);
      if (!target) return;
      if (about.startsWith(".basic-card")) float(note, by, target);
      else if (arrow !== "right") aim(note, target);
    };
    place();
    const timer = setInterval(place, POLL_MS);
    // The bar scrolls sideways under a bubble that stays put.
    window.addEventListener("scroll", place, true);
    window.addEventListener("resize", place);
    return () => {
      clearInterval(timer);
      window.removeEventListener("scroll", place, true);
      window.removeEventListener("resize", place);
      note.remove();
    };
  }, [about, note]);

  return createPortal(
    <div className="guide__bubble" role="status">
      {children}
    </div>,
    note,
  );
}

/** Mark what `selector` matches, for the page to flash it (see styles.css);
    checked every POLL_MS as the page changes. */
function useHighlight(selector: string | null, busy: boolean) {
  useEffect(() => {
    let marked: HTMLElement[] = [];
    const clear = (el: HTMLElement) => delete el.dataset.guideOn;
    const mark = () => {
      const found = selector ? [...document.querySelectorAll<HTMLElement>(selector)] : [];
      // Left as it is where already marked: marking again restarts the flash.
      marked.filter((el) => !found.includes(el)).forEach(clear);
      for (const el of found) {
        const state = busy ? "busy" : "";
        if (el.dataset.guideOn !== state) el.dataset.guideOn = state;
      }
      marked = found;
    };
    mark();
    const timer = setInterval(mark, POLL_MS);
    return () => {
      clearInterval(timer);
      marked.forEach(clear);
    };
  }, [selector, busy]);
}

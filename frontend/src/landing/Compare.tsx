// Before and after, moving: a cursor copying and pasting between five tools,
// next to one topic running straight through a workflow.
import { STEP_NAMES } from "./media";
import { useInView, useReducedMotion, useTick } from "./motion";

// Where each tool sits in its panel, in percent: scattered on purpose.
const TOOLS = [
  { name: "Script tool", x: 24, y: 12 },
  { name: "Prompt notes", x: 72, y: 28 },
  { name: "Image tool", x: 28, y: 50 },
  { name: "Video tool", x: 74, y: 68 },
  { name: "Editor", x: 30, y: 86 },
];
const FINISHED = STEP_NAMES.length + 1;
/** Ticks per video on the after side; the last ones hold the result. */
const CYCLE = FINISHED + 3;

export function Compare() {
  const reduced = useReducedMotion();
  const [ref, inView] = useInView<HTMLDivElement>();
  const tick = useTick(750, inView && !reduced);

  const at = tick % TOOLS.length;
  const busy = TOOLS[at]!;
  const lit = reduced ? FINISHED : tick % CYCLE;
  const chip = (stage: number, extra = "") =>
    `landing__chip ${extra}${lit >= stage ? " is-lit" : ""}`;
  const arrow = (stage: number) => (
    <span className={`landing__arrow${lit === stage ? " is-flowing" : ""}`}>↓</span>
  );

  return (
    <div className="landing__compare" ref={ref}>
      <figure className="landing__panel" data-reveal>
        <div className="landing__mess" aria-hidden="true">
          {TOOLS.map((tool, i) => (
            <span
              key={tool.name}
              className={`landing__chip${!reduced && i === at ? " is-busy" : ""}`}
              style={{ left: `${tool.x}%`, top: `${tool.y}%` }}
            >
              {tool.name}
            </span>
          ))}
          {!reduced && (
            <span
              className="landing__cursor"
              style={{ left: `${busy.x}%`, top: `${busy.y}%` }}
            >
              <svg viewBox="0 0 12 18" width="14" height="21">
                <path d="M1 1v13l3.4-3 2.3 5.6 2.6-1.1L7 10h4.4z" />
              </svg>
              <small>{tick % 2 ? "paste" : "copy"}</small>
            </span>
          )}
        </div>
        <span className="landing__again" aria-hidden="true">
          {reduced
            ? "↻ again for every video"
            : `${tick + 2} copy-pastes, and ↻ again for every video`}
        </span>
        <figcaption>Today: five tools and endless copy-paste, for every video.</figcaption>
      </figure>
      <figure className="landing__panel landing__panel--after" data-reveal>
        <div className="landing__straight" aria-hidden="true">
          <span className={chip(0)}>Today's topic</span>
          {arrow(0)}
          <span className="landing__workflow">
            {STEP_NAMES.map((step, i) => (
              <span key={step} className={chip(i + 1, "landing__chip--step")}>
                {step}
              </span>
            ))}
          </span>
          {arrow(STEP_NAMES.length)}
          <span className={chip(FINISHED, "landing__chip--output")}>Finished video</span>
        </div>
        <span className="landing__once" aria-hidden="true">
          0 copy-pastes
        </span>
        <figcaption>With FlowUI: one workflow that does the steps for you, every time.</figcaption>
      </figure>
    </div>
  );
}

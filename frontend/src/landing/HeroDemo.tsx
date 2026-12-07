// The hero's assembly line, on repeat: topics go one by one through the same
// three steps, which stay put while their contents change, and each comes out
// as a video.
import { Clip } from "./Clip";
import { EXAMPLES, STEP_NAMES } from "./media";
import { MiniWorkflow } from "./MiniWorkflow";
import { useInView, useReducedMotion, useTick } from "./motion";

/** Ticks per topic: it goes in, fills each step, then comes out. */
const PER_TOPIC = STEP_NAMES.length + 2;
const MADE_ALL = PER_TOPIC * EXAMPLES.length;
/** Ticks the full shelf stays before starting over. */
const HOLD = 6;

const STEP_MS = 300;
/** Extra once a topic is picked, before it enters the workflow. */
const PICKED_MS = 500;
/** Extra once its video is out. */
const MADE_MS = 1000;

/** How long a tick stays. */
function tickMs(tick: number): number {
  const at = tick % (MADE_ALL + HOLD);
  const phase = at % PER_TOPIC;
  if (at >= MADE_ALL) return STEP_MS;
  if (phase === 0) return STEP_MS + PICKED_MS;
  return phase === PER_TOPIC - 1 ? STEP_MS + MADE_MS : STEP_MS;
}

export function HeroDemo() {
  const reduced = useReducedMotion();
  const [ref, inView] = useInView<HTMLElement>();
  const tick = useTick(tickMs, inView && !reduced);

  const at = reduced ? MADE_ALL : tick % (MADE_ALL + HOLD);
  const finished = Math.floor((at + 1) / PER_TOPIC);
  const made = Math.min(finished, EXAMPLES.length);
  // The topic in the workflow.
  const current = Math.min(Math.floor(at / PER_TOPIC), EXAMPLES.length - 1);
  // How far it has got (1 = its script).
  const phase = at < MADE_ALL ? at % PER_TOPIC : PER_TOPIC - 1;
  const example = EXAMPLES[current]!;

  const topicClass = (i: number) => {
    if (i === current && at < MADE_ALL) return "is-active";
    return i < made ? "is-done" : "";
  };
  const stepClass = (n: number) =>
    `line__step${phase === n ? " is-active" : ""}${phase >= n ? " is-filled" : ""}`;

  return (
    <figure
      ref={ref}
      className="line"
      aria-label="Example: three topics go through one workflow and come out as three videos"
    >
      <div className="line__column">
        <h3>Topics</h3>
        <ol className="line__topics">
          {EXAMPLES.map((item, i) => (
            <li key={item.name} className={topicClass(i)}>
              <b>{item.name}</b>
              <small>{item.topic}</small>
            </li>
          ))}
        </ol>
      </div>

      <div className="line__column line__column--workflow">
        <h3>Your workflow</h3>
        <MiniWorkflow
          scenes={example.scenes.slice(0, 3)}
          images={example.images}
          reached={phase}
          classes={{ step: stepClass, text: "line__text", pictures: "line__pictures" }}
        />
      </div>

      <div className="line__column">
        <h3>Finished videos</h3>
        <ol className="line__shelf">
          {EXAMPLES.map((item, i) => (
            <li key={item.name} className={i < made ? "is-in" : undefined}>
              {i < made ? (
                <Clip clip={item.video} playing={inView} />
              ) : (
                <span className="line__waiting">Next video</span>
              )}
            </li>
          ))}
        </ol>
      </div>

      <figcaption>
        <b>
          {made} {made === 1 ? "video" : "videos"}, 1 workflow
        </b>
      </figcaption>
    </figure>
  );
}

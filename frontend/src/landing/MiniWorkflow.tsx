// The landing page's small picture of a workflow: a script, then images, then
// clips, each step filled once the workflow has reached it.
import { STEP_NAMES } from "./media";

/** Pictures shown in the Images and Clips steps. */
const SLOTS = [0, 1, 2, 3];

export function MiniWorkflow({
  scenes,
  images,
  reached,
  classes,
}: {
  /** The script's lines. */
  scenes: string[];
  images: string[];
  /** How far it has got: 0 is empty, 3 has its clips. */
  reached: number;
  /** Each place's own looks; a step's is given its number, from 1. */
  classes: { step: (n: number) => string; text: string; pictures: string };
}) {
  return STEP_NAMES.map((name, i) => {
    const step = i + 1;
    const filled = reached >= step;
    return (
      <div key={name} className={classes.step(step)}>
        <b>{name}</b>
        {i === 0 ? (
          scenes.map((scene) => (
            <span key={scene} className={classes.text}>
              {filled && <i>{scene}</i>}
            </span>
          ))
        ) : (
          <span className={classes.pictures}>
            {SLOTS.map((slot) => (
              <span key={slot}>
                {filled && (
                  <>
                    <img src={images[slot]} loading="lazy" decoding="async" alt="" />
                    {name === "Clips" && <em>▶</em>}
                  </>
                )}
              </span>
            ))}
          </span>
        )}
      </div>
    );
  });
}

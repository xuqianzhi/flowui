// The three steps. On wide screens one picture stays beside them and changes
// as they scroll past; on narrow ones each step carries its own picture.
import { useEffect, useRef, useState } from "react";
import { Clip } from "./Clip";
import { BOTTLE, TOPIC } from "./media";
import { MiniWorkflow } from "./MiniWorkflow";
import { useInView } from "./motion";

const STEPS = [
  {
    title: "Build your format, once",
    line: "Set up the steps once: script, shots, images and clips, the way your videos are made.",
  },
  { title: "Type today's topic", line: "Give it the topic and it fills in every step for you." },
  { title: "Get your video", line: "Tweak anything you like, then download your finished video." },
];

export function Steps() {
  const [active, setActive] = useState(0);
  const list = useRef<HTMLOListElement>(null);

  // The illustrations sit several screens below the hero.
  useEffect(() => {
    const element = list.current;
    if (!element) return;
    const loader = new IntersectionObserver(([entry]) => {
      if (!entry?.isIntersecting) return;
      element.classList.add("is-visible");
      loader.disconnect();
    }, { rootMargin: "500px" });
    loader.observe(element);
    return () => loader.disconnect();
  }, []);

  // The step crossing the middle of the screen is the current one.
  useEffect(() => {
    const items = Array.from(list.current?.children ?? []);
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) setActive(items.indexOf(entry.target));
        }
      },
      { rootMargin: "-50% 0px -50% 0px" },
    );
    items.forEach((item) => observer.observe(item));
    return () => observer.disconnect();
  }, []);

  return (
    <div className="landing__walk">
      <ol className="landing__steps" ref={list}>
        {STEPS.map((step, i) => (
          <li key={step.title} className={i === active ? "is-active" : undefined}>
            <span className="landing__step-number">{i + 1}</span>
            <h3>{step.title}</h3>
            <p>{step.line}</p>
            <div className="landing__walk-inline">
              <Picture step={i} />
            </div>
          </li>
        ))}
      </ol>
      <div className="landing__walk-aside">
        <Picture step={active} />
      </div>
    </div>
  );
}

/** The workflow at one step: empty, filled in, or its finished video. */
function Picture({ step }: { step: number }) {
  const [ref, inView] = useInView<HTMLDivElement>();
  const filled = step > 0;
  return (
    <div ref={ref} className="walk" aria-hidden={step < 2}>
      {step < 2 ? (
        <>
          <p className={`walk__topic${filled ? " is-filled" : ""}`}>
            {filled ? TOPIC : "Today's topic"}
          </p>
          <MiniWorkflow
            scenes={BOTTLE.scenes.slice(0, 4)}
            images={BOTTLE.images}
            reached={filled ? 3 : 0}
            classes={{ step: () => "walk__node", text: "walk__line", pictures: "walk__grid" }}
          />
        </>
      ) : (
        <div className="walk__result">
          <Clip clip={BOTTLE.video} playing={inView} />
          <span className="walk__download">↓ Download</span>
        </div>
      )}
    </div>
  );
}

// What the landing page's animations share: whether to move at all, whether
// something is on screen, and a clock.
import { useEffect, useRef, useState, useSyncExternalStore } from "react";

let reducedQuery: MediaQueryList | undefined;
const reducedMotion = () =>
  (reducedQuery ??= window.matchMedia("(prefers-reduced-motion: reduce)"));

const watchReducedMotion = (changed: () => void) => {
  reducedMotion().addEventListener("change", changed);
  return () => reducedMotion().removeEventListener("change", changed);
};

/** The visitor asked their device for less motion. */
export function useReducedMotion(): boolean {
  return useSyncExternalStore(watchReducedMotion, () => reducedMotion().matches, () => false);
}

/** Animations run only while their element is on screen. */
export function useInView<T extends Element>() {
  const ref = useRef<T>(null);
  const [inView, setInView] = useState(false);
  useEffect(() => {
    const observer = new IntersectionObserver(([entry]) => setInView(entry!.isIntersecting), {
      threshold: 0.2,
    });
    if (ref.current) observer.observe(ref.current);
    return () => observer.disconnect();
  }, []);
  return [ref, inView] as const;
}

/** Counts up every `ms` while `running`. A function gives each tick its own
    length; keep it the same one between renders. */
export function useTick(ms: number | ((tick: number) => number), running: boolean): number {
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (!running) return;
    const timer = window.setTimeout(
      () => setTick((n) => n + 1),
      typeof ms === "number" ? ms : ms(tick),
    );
    return () => window.clearTimeout(timer);
  }, [ms, running, tick]);
  return tick;
}

/** Fades in each `[data-reveal]` inside the element as it is scrolled to. */
export function useReveal<T extends Element>() {
  const ref = useRef<T>(null);
  useEffect(() => {
    const observer = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        (entry.target as HTMLElement).dataset.shown = "true";
        observer.unobserve(entry.target);
      }
    });
    ref.current?.querySelectorAll("[data-reveal]").forEach((el) => observer.observe(el));
    return () => observer.disconnect();
  }, []);
  return ref;
}

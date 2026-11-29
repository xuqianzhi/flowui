// An example ad, on repeat. It plays silently while `playing`; for visitors
// who asked for less motion it waits for them to press play.
import { useEffect, useRef } from "react";
import type { Video } from "./media";
import { useReducedMotion } from "./motion";

export function Clip({ clip, playing }: { clip: Video; playing: boolean }) {
  const video = useRef<HTMLVideoElement>(null);
  const reduced = useReducedMotion();

  useEffect(() => {
    if (reduced) return;
    // A browser may refuse to autoplay; the poster stays.
    if (playing) video.current?.play().catch(() => {});
    else video.current?.pause();
  }, [playing, reduced]);

  return (
    <video
      ref={video}
      className="landing__video"
      src={clip.src}
      poster={clip.poster}
      aria-label={clip.label}
      muted
      playsInline
      preload="none"
      controls={reduced}
      loop
    />
  );
}

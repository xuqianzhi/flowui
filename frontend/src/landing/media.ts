// The landing page's examples: small copies of three product ads' keyframes
// and videos. The water bottle's video is its five scene clips one after
// another; the other two are one clip each.
import bottleVideo from "../assets/landing/ad.mp4";
import hero from "../assets/landing/hero.webp";
import hook from "../assets/landing/hook.webp";
import melt from "../assets/landing/melt.webp";
import mug1 from "../assets/landing/mug-1.webp";
import mug2 from "../assets/landing/mug-2.webp";
import mug3 from "../assets/landing/mug-3.webp";
import mug4 from "../assets/landing/mug-4.webp";
import mugPoster from "../assets/landing/mug-poster.webp";
import mugVideo from "../assets/landing/mug.mp4";
import bottlePoster from "../assets/landing/poster.webp";
import reveal from "../assets/landing/reveal.webp";
import sip from "../assets/landing/sip.webp";
import sneaker1 from "../assets/landing/sneaker-1.webp";
import sneaker2 from "../assets/landing/sneaker-2.webp";
import sneaker3 from "../assets/landing/sneaker-3.webp";
import sneaker4 from "../assets/landing/sneaker-4.webp";
import sneakerPoster from "../assets/landing/sneaker-poster.webp";
import sneakerVideo from "../assets/landing/sneaker.mp4";

/** The example workflow's steps, in order. */
export const STEP_NAMES = ["Script", "Images", "Clips"];

export const TOPIC = "A bottle that keeps drinks ice-cold";

export const SCENES = [
  { title: "The scorching heat", image: hook },
  { title: "The melting ice cream", image: melt },
  { title: "The cold reveal", image: reveal },
  { title: "The first sip", image: sip },
  { title: "The hero shot", image: hero },
];

export interface Video {
  src: string;
  poster: string;
  /** What it shows, for screen readers. */
  label: string;
}

export interface Example {
  name: string;
  topic: string;
  scenes: string[];
  images: string[];
  video: Video;
}

export const BOTTLE: Example = {
  name: "Water bottle",
  topic: TOPIC,
  scenes: SCENES.map((scene) => scene.title),
  images: SCENES.map((scene) => scene.image),
  video: { src: bottleVideo, poster: bottlePoster, label: "Example: a water bottle ad" },
};

export const EXAMPLES: Example[] = [
  BOTTLE,
  {
    name: "Sneakers",
    topic: "Sneakers for life on the move",
    scenes: ["The first step", "Hit the streets", "Built for movement"],
    images: [sneaker1, sneaker2, sneaker3, sneaker4],
    video: { src: sneakerVideo, poster: sneakerPoster, label: "Example: a sneaker ad" },
  },
  {
    name: "Coffee mug",
    topic: "A mug that heats itself",
    scenes: ["The morning ritual", "Stay warm", "Still perfect"],
    images: [mug1, mug2, mug3, mug4],
    video: { src: mugVideo, poster: mugPoster, label: "Example: a self-heating mug ad" },
  },
];

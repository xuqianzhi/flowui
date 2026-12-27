import { guides } from "./links";

export const guide = guides.find(page => location.pathname === "/" + page.slug);

export function protectPrivateRoutes() {
  const initial = document.querySelector<HTMLMetaElement>('meta[name="robots"]');
  if (initial) return; // Non-production builds already disallow indexing.
  const robots = document.createElement("meta");
  robots.name = "robots";
  robots.content = "noindex,nofollow";
  const sync = () => {
    if (new URLSearchParams(location.search).has("oobCode") || (location.hash && location.hash !== "#/home")) document.head.append(robots);
    else robots.remove();
  };
  sync();
  window.addEventListener("hashchange", sync);
}

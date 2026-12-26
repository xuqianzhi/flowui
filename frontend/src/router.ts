// Hash routes:
// - "#/" your collections (and invitations), "#/settings" settings;
// - "#/billing" your plan and credits ("#/billing/paid" back from paying);
// - "#/c/<id>" a collection's projects, "#/c/<id>/<section>" its assets,
//   instruction, workflows or sharing;
// - "#/project/<id>" a project's canvas;
// - "#/home" the landing page and "#/showcase" the guided demo (signed-out
//   visitors get the landing page at any other address too).
// Route changes run one at a time, so leaving a project always finishes
// saving before the next view loads.
import { useSyncExternalStore } from "react";
import { routeGuard } from "./routeGuard";
import { useCanvas } from "./store/canvas";

/** A collection's sections, one per item in its left menu. */
export type CollectionTab =
  | "projects"
  | "assets"
  | "instruction"
  | "workflows"
  | "share"
  | "settings";

export type Route =
  | { page: "home" }
  | { page: "settings" }
  | { page: "billing"; paid: boolean }
  | { page: "collection"; collectionId: string; tab: CollectionTab }
  | { page: "project"; projectId: string };

const TABS: CollectionTab[] = [
  "projects",
  "assets",
  "instruction",
  "workflows",
  "share",
  "settings",
];

export function parseRoute(hash: string): Route {
  const project = hash.match(/^#\/project\/([^/?#]+)$/);
  if (project) return { page: "project", projectId: decodeURIComponent(project[1]!) };
  const collection = hash.match(/^#\/c\/([^/?#]+)(?:\/([a-z]+))?$/);
  if (collection) {
    const tab = TABS.find((t) => t === collection[2]) ?? "projects";
    return { page: "collection", collectionId: decodeURIComponent(collection[1]!), tab };
  }
  if (hash === "#/settings") return { page: "settings" };
  if (hash === billingHref) return { page: "billing", paid: false };
  if (hash === `${billingHref}/paid`) return { page: "billing", paid: true };
  return { page: "home" };
}

export const homeHref = "#/";
export const settingsHref = "#/settings";
export const billingHref = "#/billing";
export const collectionHref = (id: string, tab: CollectionTab = "projects") =>
  `#/c/${encodeURIComponent(id)}${tab === "projects" ? "" : `/${tab}`}`;
export const projectHref = (id: string) => `#/project/${encodeURIComponent(id)}`;

const listeners = new Set<() => void>();

// Use the actual traversal index when available. Older browsers keep an
// index on each same-document entry as it first becomes visible.
let lastIndex = 0;
function page() {
  const nav = (window as Window & { navigation?: { currentEntry?: { index: number } } }).navigation;
  let index = nav?.currentEntry?.index;
  if (index === undefined || index < 0) {
    index = history.state?.flowIndex ?? lastIndex + 1;
    if (history.state?.flowIndex === undefined) {
      history.replaceState({ ...history.state, flowIndex: index }, "");
    }
  }
  lastIndex = index!;
  return { hash: location.hash, index: lastIndex };
}

const routes = routeGuard(page, (delta) => history.go(delta), () => {
  for (const notify of listeners) notify();
});
export const beforeRouteChange = routes.before;
const routeChanged = routes.changed;
const currentHash = () => routes.guardedHash() ?? location.hash;

function subscribe(onChange: () => void) {
  if (!listeners.size) {
    page();
    window.addEventListener("hashchange", routeChanged);
  }
  listeners.add(onChange);
  return () => {
    listeners.delete(onChange);
    if (!listeners.size) window.removeEventListener("hashchange", routeChanged);
  };
}

/** The landing page, for someone signed in to go back to it. */
export const landingHref = "#/home";
/** The showcase (see showcase/Showcase.tsx). */
export const showcaseHref = "#/showcase";

/** Whether the address is `href`; re-renders on hash changes. */
export function useAt(href: string): boolean {
  return useSyncExternalStore(subscribe, () => currentHash() === href);
}

/** The current route; re-renders on hash changes. */
export function useRoute(): Route {
  const hash = useSyncExternalStore(subscribe, currentHash);
  return parseRoute(hash);
}

let chain: Promise<void> = Promise.resolve();
let openedId: string | null = null;

/** Open or close the project for `route`, in order, once per change. */
export function syncProject(route: Route): Promise<void> {
  const wanted = route.page === "project" ? route.projectId : null;
  chain = chain.then(async () => {
    if (wanted === openedId) return;
    const store = useCanvas.getState();
    if (openedId) await store.closeProject();
    openedId = wanted;
    if (wanted) await store.openProject(wanted);
  });
  return chain;
}

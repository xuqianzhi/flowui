import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@xyflow/react/dist/style.css";
import "./theme.css";
import "./styles.css";
import { App } from "./App";
import { ConsentBanner } from "./ConsentBanner";
import { startAuth, useAuth } from "./auth";
import { reportWindowPlacement } from "./devWindow";
import { startAnalytics } from "./analytics";
import { guide, protectPrivateRoutes } from "./seo";
import { reportErrors } from "./reportErrors";

reportErrors();
protectPrivateRoutes();
startAuth();
startAnalytics();
reportWindowPlacement();

const root = createRoot(document.getElementById("root")!);
if (guide && import.meta.env.DEV) {
  const link = document.createElement("link");
  link.rel = "stylesheet";
  link.href = "/guides.css";
  document.head.append(link);
  void import("./seo/pages").then(({ pages, GuidePage }) => {
    const page = pages.find(p => p.slug === guide?.slug)!;
    root.render(<><GuidePage page={page} /><ConsentBanner /></>);
  });
} else {
  const snapshot = document.querySelector<HTMLElement>("#root > .landing");
  const render = () => {
    const offset = snapshot?.scrollTop ?? 0;
    root.render(<StrictMode><App /><ConsentBanner /></StrictMode>);
    if (offset) requestAnimationFrame(() => {
      const landing = document.querySelector("#root > .landing");
      if (landing) landing.scrollTop = offset;
    });
  };
  // Keep the public links usable until we know which screen to display.
  if (snapshot && useAuth.getState().state.status === "loading") {
    const stop = useAuth.subscribe(({ state }) => {
      if (state.status === "loading") return;
      stop();
      render();
    });
  } else render();
}

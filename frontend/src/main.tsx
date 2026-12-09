import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@xyflow/react/dist/style.css";
import "./theme.css";
import "./styles.css";
import { App } from "./App";
import { ConsentBanner } from "./ConsentBanner";
import { startAuth } from "./auth";
import { reportWindowPlacement } from "./devWindow";
import { captureSource, startPixel } from "./metaPixel";
import { reportErrors } from "./reportErrors";

reportErrors();
startAuth();
captureSource();
startPixel();
reportWindowPlacement();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
    <ConsentBanner />
  </StrictMode>,
);

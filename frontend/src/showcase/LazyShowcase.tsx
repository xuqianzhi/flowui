import { lazy } from "react";

// Loaded when first shown: visitors on the landing page never need it. Wrap
// it in <Suspense>.
export const Showcase = lazy(() => import("./Showcase").then((m) => ({ default: m.Showcase })));

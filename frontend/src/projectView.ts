// Which view a project is shown in.
import { inDemo } from "./api/client";
import { useCanvas } from "./store/canvas";
import { useView, type ProjectView } from "./store/view";

/** Whether the project can be shown in the basic view: its workflow has
    steps, and it isn't the guided demo (which tours the canvas). */
export function useHasBasicView(): boolean {
  return useCanvas((s) => (s.project?.workflow.steps.length ?? 0) > 0) && !inDemo();
}

/** The view actually shown: the one this viewer picked, where the project
    has a basic view; else the canvas. */
export function useShownView(): ProjectView {
  const hasBasic = useHasBasicView();
  const picked = useView((s) => s.projectView);
  return hasBasic ? picked : "canvas";
}

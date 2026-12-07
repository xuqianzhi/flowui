// Which view a project is shown in.
import { inDemo } from "./api/client";
import { useCanvas } from "./store/canvas";
import { useView, type ProjectView } from "./store/view";

/** Whether the project can be shown in the basic view: its workflow has
    steps. */
export function useHasBasicView(): boolean {
  return useCanvas((s) => (s.project?.workflow.steps.length ?? 0) > 0);
}

/** The view picked here, and how to pick another: this viewer's own, except
    in the guided demo, which keeps its own. */
export function usePickedView(): [ProjectView, (view: ProjectView) => void] {
  const demo = inDemo();
  const view = useView((s) => (demo ? s.demoView : s.projectView));
  const setView = useView((s) => (demo ? s.setDemoView : s.setProjectView));
  return [view, setView];
}

/** The view actually shown: the one picked, where the project has a basic
    view; else the canvas. */
export function useShownView(): ProjectView {
  const hasBasic = useHasBasicView();
  const [picked] = usePickedView();
  return hasBasic ? picked : "canvas";
}

/** Whether the basic view's workflow bar hides the result lists, and how to
    change it (the guided demo keeps its own). */
export function useStripCollapsed(): [boolean, (collapsed: boolean) => void] {
  const demo = inDemo();
  const collapsed = useView((s) => (demo ? s.demoStripCollapsed : s.stripCollapsed));
  const set = useView((s) => (demo ? s.setDemoStripCollapsed : s.setStripCollapsed));
  return [collapsed, set];
}

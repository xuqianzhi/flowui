import { track } from "../analytics";
// The guided demo, reached from the landing page: the real app on a published
// air-conditioner ad project (GET /api/demos), run against a pretend API in the
// browser (demoServer.ts), with a guide pointing at the next thing to click
// (Guide.tsx). It starts on the collection's Workflows page, then walks
// through the project in the basic view; once it's done, the
// canvas can be switched to. Nothing else reaches the real API or costs
// anything; what the demo doesn't do asks the visitor to sign up. English
// only, like the landing page.
import { ReactFlowProvider, useReactFlow } from "@xyflow/react";
import { useCallback, useEffect, useState } from "react";
import { setDemo } from "../api/client";
import type { Collection, ProjectGraph } from "../api/types";
import { BasicView } from "../basic/BasicView";
import { Canvas } from "../canvas/Canvas";
import { useUndoKeys, ViewSwitch } from "../canvas/ProjectBar";
import { Sidebar } from "../canvas/Sidebar";
import { HomeRail } from "../pages/HomePage";
import { Logo } from "../pages/Logo";
import { WorkflowDesigner } from "../pages/WorkflowDesigner";
import { Notice } from "../project/Notice";
import { useShownView } from "../projectView";
import { syncProject } from "../router";
import { useBilling } from "../store/billing";
import { useCanvas } from "../store/canvas";
import { useView } from "../store/view";
import { StepPanel } from "../workflow/StepPanel";
import { WorkflowBar } from "../workflow/WorkflowBar";
import { DEMO_MODELS } from "./demoModels";
import { createDemoServer, DEMO_COLLECTION, DEMO_PROJECT_ID } from "./demoServer";
import { Guide, useDemoDone } from "./Guide";

/** Which published demo is shown. */
const DEMO_SLUG = "ac-ad";

/** The demo's content (it needs no sign-in). */
async function fetchDemo(): Promise<ProjectGraph> {
  const response = await fetch(`/api/demos/${DEMO_SLUG}`);
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return (await response.json()) as ProjectGraph;
}

// The last demo's close; a new demo opens only after it (so a quick
// leave-and-return, or React's double mount in development, can't mix them).
let leaving: Promise<void> = Promise.resolve();

export function Showcase({
  signedIn = false,
  onExit,
  onSignUp,
}: {
  /** The sign-up buttons then lead to the dashboard, and say so. */
  signedIn?: boolean;
  onExit: () => void;
  onSignUp: () => void;
}) {
  useEffect(() => { track("demo_started"); }, []);
  // A fresh demo each time it starts (or starts over).
  const [run, setRun] = useState(0);
  const [askSignUp, setAskSignUp] = useState(false);
  const [fetchFailed, setFetchFailed] = useState(false);
  // The demo's content may load and its project still fail to open.
  const openFailed = useCanvas((s) => s.load.status === "error");
  const failed = fetchFailed || openFailed;
  const ready = useCanvas((s) => s.load.status === "ready" && s.project?.id === DEMO_PROJECT_ID);
  useEffect(() => { if (ready) track("demo_opened"); }, [ready]);
  useUndoKeys();
  const basic = useShownView() === "basic";
  const done = useDemoDone();
  // First the collection's Workflows page, then its project.
  const [designing, setDesigning] = useState(true);

  // Leaving closes the demo project while the demo still answers (its lock
  // and polling stop), and only then lets requests reach the API again.
  useEffect(() => {
    let cancelled = false;
    setFetchFailed(false);
    setDesigning(true);
    useView.getState().setDemoView("basic");
    useView.getState().setDemoStripCollapsed(true);
    // The model pickers, where nothing has loaded them.
    const models = useBilling.getState().models;
    if (!models.length) useBilling.setState({ models: DEMO_MODELS });
    // Fetched afresh each time: its media links last a day or two.
    // Any open project of the visitor's own closes first, to the real API.
    const closed = syncProject({ page: "home" });
    const started = Promise.all([fetchDemo(), leaving, closed])
      .then(([content]) => {
        if (cancelled) return;
        const server = createDemoServer(content);
        setDemo({ handle: server.handle, onBlocked: () => setAskSignUp(true) });
        return useCanvas.getState().openProject(DEMO_PROJECT_ID);
      })
      .catch(() => {
        if (!cancelled) setFetchFailed(true);
      });
    return () => {
      cancelled = true;
      useBilling.setState({ models });
      leaving = started
        .then(() => useCanvas.getState().closeProject())
        .finally(() => setDemo(null));
    };
  }, [run]);

  const restart = () => setRun((n) => n + 1);
  const closeSignUp = useCallback(() => setAskSignUp(false), []);
  const signUp = () => {
    setAskSignUp(false);
    onSignUp();
  };

  return (
    <ReactFlowProvider>
      <div className="app">
        <header className="showcase__bar">
          <button type="button" className="showcase__brand" onClick={onExit}>
            <Logo />
          </button>
          <span className="showcase__label">Demo: an air conditioner ad, start to finish</span>
          <div className="showcase__actions">
            {ready && !designing && (done || !basic) && <ViewSwitch />}
            <button type="button" className="button" onClick={restart}>
              Start over
            </button>
            <button type="button" className="button button--primary" onClick={signUp}>
              {signedIn ? "Dashboard" : "Start free"}
            </button>
          </div>
        </header>
        {ready && designing ? (
          <DemoCollection onElsewhere={() => setAskSignUp(true)} />
        ) : (
          // Laid out as a project's page is (App.tsx).
          <div className="app__body">
            {ready && (
              <>
                <Sidebar />
                <WorkflowBar />
              </>
            )}
            <main className="app__main">
              {failed && (
                <div className="app__notice app__notice--error">
                  <strong>The demo couldn't load.</strong>
                  <button type="button" className="button" onClick={restart}>
                    Try again
                  </button>
                </div>
              )}
              {!ready && !failed && <div className="app__notice">Loading the demo…</div>}
              {ready && (
                <>
                  {basic ? (
                    <BasicView />
                  ) : (
                    <>
                      <Canvas />
                      <StepPanel />
                      <FitCanvas />
                    </>
                  )}
                  <Notice />
                </>
              )}
            </main>
          </div>
        )}
        {ready && (
          <Guide
            designing={designing}
            onDesigned={() => setDesigning(false)}
            signedIn={signedIn}
            onSignUp={signUp}
            onRestart={restart}
          />
        )}
        {askSignUp && (
          <SignUpPrompt signedIn={signedIn} onSignUp={signUp} onClose={closeSignUp} />
        )}
      </div>
    </ReactFlowProvider>
  );
}

/** The demo collection's Workflows page. Its menu's links lead out of the
    demo, so they ask for a sign-up instead. */
function DemoCollection({ onElsewhere }: { onElsewhere: () => void }) {
  return (
    <div
      className="home__body"
      onClickCapture={(e) => {
        if (!(e.target as Element).closest("a")) return;
        e.preventDefault();
        onElsewhere();
      }}
    >
      <HomeRail
        route={{ page: "collection", collectionId: DEMO_COLLECTION.id, tab: "workflows" }}
        collection={DEMO_COLLECTION}
      />
      <WorkflowDesigner view={{ collection: DEMO_COLLECTION as Collection, reload: async () => {} }} />
    </div>
  );
}

/** The canvas, switched to: the whole board, no step panel over it. */
function FitCanvas() {
  const flow = useReactFlow();
  useEffect(() => {
    useCanvas.getState().openStep(null);
    const timer = setTimeout(() => void flow.fitView({ padding: 0.1, duration: 400 }), 300);
    return () => clearTimeout(timer);
  }, [flow]);
  return null;
}

function SignUpPrompt({
  signedIn,
  onSignUp,
  onClose,
}: {
  signedIn: boolean;
  onSignUp: () => void;
  onClose: () => void;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="showcase__backdrop" onClick={onClose}>
      <div
        className="showcase__dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="signup-title"
        onClick={(e) => e.stopPropagation()}
      >
        <h2 id="signup-title">Make your own</h2>
        <p>
          The demo only runs its own steps.{" "}
          {signedIn
            ? "Run this on your own product from your dashboard."
            : "Sign up to run this on your own product, with free credits and everything you make saved."}
        </p>
        <div className="showcase__dialog-actions">
          <button type="button" className="button" onClick={onClose}>
            Keep exploring
          </button>
          <button type="button" className="button button--primary" autoFocus onClick={onSignUp}>
            {signedIn ? "Dashboard" : "Sign up free"}
          </button>
        </div>
      </div>
    </div>
  );
}

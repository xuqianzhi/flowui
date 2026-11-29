// The guided demo, reached from the landing page: the real canvas on a published
// product-ad project (GET /api/demos), run against a pretend API in the
// browser (demoServer.ts), with a guide pointing at the next thing to click
// (Guide.tsx). Nothing else reaches the real API or costs anything; what the
// demo doesn't do asks the visitor to sign up. English only, like the landing
// page.
import { ReactFlowProvider } from "@xyflow/react";
import { useCallback, useEffect, useState } from "react";
import { setDemo } from "../api/client";
import type { ProjectGraph } from "../api/types";
import { Canvas } from "../canvas/Canvas";
import { useUndoKeys } from "../canvas/ProjectBar";
import { Sidebar } from "../canvas/Sidebar";
import { Wordmark } from "../pages/Wordmark";
import { Notice } from "../project/Notice";
import { syncProject } from "../router";
import { useCanvas } from "../store/canvas";
import { StepPanel } from "../workflow/StepPanel";
import { WorkflowBar } from "../workflow/WorkflowBar";
import { createDemoServer, DEMO_PROJECT_ID } from "./demoServer";
import { Guide } from "./Guide";

/** Which published demo is shown. */
const DEMO_SLUG = "product-ad";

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
  // A fresh demo each time it starts (or starts over).
  const [run, setRun] = useState(0);
  const [askSignUp, setAskSignUp] = useState(false);
  const [fetchFailed, setFetchFailed] = useState(false);
  // The demo's content may load and its project still fail to open.
  const openFailed = useCanvas((s) => s.load.status === "error");
  const failed = fetchFailed || openFailed;
  const ready = useCanvas((s) => s.load.status === "ready" && s.project?.id === DEMO_PROJECT_ID);
  useUndoKeys();

  // Leaving closes the demo project while the demo still answers (its lock
  // and polling stop), and only then lets requests reach the API again.
  useEffect(() => {
    let cancelled = false;
    setFetchFailed(false);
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
          <button type="button" className="showcase__brand has-wordmark" onClick={onExit}>
            <Wordmark />
          </button>
          <span className="showcase__label">Demo: a product ad from one photo</span>
          <div className="showcase__actions">
            <button type="button" className="button" onClick={restart}>
              Start over
            </button>
            <button type="button" className="button button--primary" onClick={signUp}>
              {signedIn ? "Go to dashboard" : "Start free trial"}
            </button>
          </div>
        </header>
        {/* Laid out as a project's page is (App.tsx). */}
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
                <Canvas />
                <StepPanel />
                <Notice />
              </>
            )}
          </main>
        </div>
        {ready && <Guide signedIn={signedIn} onSignUp={signUp} onRestart={restart} />}
        {askSignUp && (
          <SignUpPrompt signedIn={signedIn} onSignUp={signUp} onClose={closeSignUp} />
        )}
      </div>
    </ReactFlowProvider>
  );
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
            {signedIn ? "Go to dashboard" : "Sign up free"}
          </button>
        </div>
      </div>
    </div>
  );
}

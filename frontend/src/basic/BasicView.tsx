// The basic view of a project: one page per workflow step (the workflow bar
// above is its tabs). Step 0's page describes the video; every other page
// runs its step and shows its nodes as cards. It's the same project as the
// canvas -- the same store, nodes, links and actions -- laid out differently:
// every part of a page is a shared piece (StepForms, NodeParts), so a feature
// changed there changes in both views. Nodes outside the workflow show only on
// the canvas.
import { memo, useEffect, useRef } from "react";
import type { Node } from "../api/types";
import { useT } from "../i18n";
import { DeleteNodeButton } from "../node/DeleteNodeButton";
import { NodeParts } from "../node/NodeParts";
import { AboutVideo } from "../project/Instruction";
import { useCanvas } from "../store/canvas";
import {
  ABOUT_STEP,
  currentStepKey,
  stepNumber,
  type StepState,
  type StepView,
} from "../workflow/status";
import {
  DownloadAll,
  NodePicker,
  STEP_STATE_LABELS,
  StepDescription,
  StepForms,
  useAboutStep,
  useStepViews,
} from "../workflow/StepRun";

export function BasicView() {
  const views = useStepViews();
  const activeStep = useCanvas((s) => s.activeStep);
  const openStep = useCanvas((s) => s.openStep);
  const view = views.find((v) => v.step.key === activeStep);

  // A page is always open: the step the canvas had open, else the one the
  // project is at.
  const description = useCanvas((s) => s.project?.description ?? "");
  const about = activeStep === ABOUT_STEP;
  const fallback = currentStepKey(description, views);
  useEffect(() => {
    if (!view && !about) openStep(fallback);
  }, [view, about, fallback, openStep]);

  if (about) return <AboutPage views={views} />;
  if (!view) return null;
  return (
    <StepPage
      key={view.step.key}
      view={view}
      total={views.length}
      previous={views[view.index - 1]?.step}
    />
  );
}

/** Step 0's page: the same as the menu's Instruction panel. */
function AboutPage({ views }: { views: StepView[] }) {
  const t = useT();
  const openStep = useCanvas((s) => s.openStep);
  const about = useAboutStep();
  const next = views[0]?.step;
  return (
    <div className="basic">
      <div className="basic__page">
        <PageHeader
          eyebrow={t("step_of", { n: 0, total: views.length })}
          title={about.name}
          state={about.state}
        />
        <section className="basic__card">
          <AboutVideo className="basic__description" />
        </section>
        {next && (
          <footer className="basic__nav">
            <span className="basic__spacer" />
            <button
              className={`button${about.state === "done" ? " button--primary" : ""}`}
              onClick={() => openStep(next.key)}
            >
              {t("go_to_arrow", { step: next.name })}
            </button>
          </footer>
        )}
      </div>
    </div>
  );
}

function PageHeader({ eyebrow, title, state }: { eyebrow: string; title: string; state: StepState }) {
  const t = useT();
  return (
    <header className="basic__head">
      <div>
        <small>{eyebrow}</small>
        <h1>{title}</h1>
      </div>
      <span className={`state-pill state-pill--${state}`}>{t(STEP_STATE_LABELS[state])}</span>
    </header>
  );
}

function StepPage({
  view,
  total,
  previous,
}: {
  view: StepView;
  total: number;
  /** None before the first step: step 0 comes before it. */
  previous: StepView["step"] | undefined;
}) {
  const t = useT();
  const about = useAboutStep();
  const back = previous ?? about;
  const openStep = useCanvas((s) => s.openStep);
  const activeNodeId = useCanvas((s) => s.activeNodeId);
  const readOnly = useCanvas((s) => s.lock.status !== "editing");

  return (
    <div className="basic">
      <div className="basic__page">
        <PageHeader
          eyebrow={`${t("step_of", { n: view.index + 1, total })} · ${t(`kind_${view.step.kind}`)}`}
          title={view.step.name}
          state={view.state}
        />
        <StepDescription view={view} />

        <section className="basic__card" aria-label={view.step.name}>
          <fieldset className="readonly-fence" disabled={readOnly}>
            <StepForms view={view} />
          </fieldset>
          {view.nodes.length > 0 && <NodePicker view={view} current={activeNodeId} />}
        </section>

        {view.nodes.length > 0 && (
          <section className="basic__results" aria-label={t("basic_results")}>
            <h2>{t("basic_results")}</h2>
            <fieldset className="readonly-fence" disabled={readOnly}>
              <div className={`basic__grid basic__grid--${view.step.kind}`}>
                {view.nodes.map((node) => (
                  <NodeCard key={node.id} node={node} stepKey={view.step.key} />
                ))}
              </div>
            </fieldset>
          </section>
        )}

        <footer className="basic__nav">
          <button className="button" onClick={() => openStep(back.key)}>
            {t("basic_prev", { step: back.name })}
          </button>
          <span className="basic__spacer" />
          {view.state === "done" && <DownloadAll view={view} />}
          {view.next && (
            <button
              className={`button${view.state === "done" ? " button--primary" : ""}`}
              onClick={() => openStep(view.next!.key)}
            >
              {t("go_to_arrow", { step: view.next.name })}
            </button>
          )}
        </footer>
      </div>
    </div>
  );
}

/** One node of the step as one card: the node every view shows
    (node/NodeParts), with a video's number in front. The active card is
    marked. The parts are folded and restyled by CSS only (.basic-card), so
    they behave as on the canvas. */
const NodeCard = memo(function NodeCard({ node, stepKey }: { node: Node; stepKey: string }) {
  const active = useCanvas((s) => s.activeNodeId === node.id);
  const openStep = useCanvas((s) => s.openStep);
  const card = useRef<HTMLElement>(null);
  const number = useCanvas((s) => stepNumber(s.nodes, node));
  // Scrolled to when picked in the selector, and when the page opens on it;
  // not on a click in the card, which would move it under the pointer.
  const jump = useCanvas((s) => s.jump);
  useEffect(() => {
    if (useCanvas.getState().activeNodeId !== node.id) return;
    card.current?.scrollIntoView({ block: "start", behavior: "smooth" });
  }, [jump, node.id]);

  return (
    <article
      ref={card}
      className={`basic-card${active ? " is-active" : ""}`}
      data-node-id={node.id}
      // Working on a card makes it the step's current node (the canvas opens
      // on it too).
      onFocusCapture={() => !active && openStep(stepKey, node.id)}
      onPointerDownCapture={() => !active && openStep(stepKey, node.id)}
    >
      <NodeParts
        node={node}
        headerClass="basic-card__head"
        nameClass="basic-card__name"
        lead={node.kind === "video" && <span className="basic-card__number">{number}</span>}
        actions={<DeleteNodeButton nodeId={node.id} />}
        mediaClass={`basic-card__media${node.kind === "text" ? " basic-card__media--text" : ""}`}
        scrollable
      />
    </article>
  );
});

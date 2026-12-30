// Running a workflow step, the same in every view (the canvas's step panel
// and the basic view's step page): its two forms (with AI, or by hand), the
// run's prompt and count, generating its nodes, and downloading its results.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  MAX_RUN_ITEMS,
  isActive,
  nodeLabel,
  idMap,
  mentionedIds,
  type ErrorResponse,
  type WorkflowStep,
} from "../api/types";
import { ApiError, authedFetch } from "../api/client";
import { MentionBox } from "../canvas/MentionPrompt";
import { errorText, useT, type Key } from "../i18n";
import { TextModelSelect } from "../node/ModelSelect";
import { useCanvas } from "../store/canvas";
import { useNodesExceptTyping } from "../store/useNodes";
import { confirmReplace, confirmVideos } from "./confirm";
import { ManualForm } from "./ManualForm";
import {
  ABOUT_STEP,
  aboutState,
  carriedForward,
  isEmpty,
  stepViews,
  type StepState,
  type StepView,
} from "./status";

/** What a step's state pill says. */
export const STEP_STATE_LABELS: Record<StepState, Key> = {
  ready: "pill_ready",
  in_progress: "pill_in_progress",
  done: "pill_done",
};

export function useStepViews(): StepView[] {
  const project = useCanvas((s) => s.project);
  const nodes = useNodesExceptTyping();
  const runs = useCanvas((s) => s.runs);
  return useMemo(
    () => (project ? stepViews(project.workflow, nodes, runs) : []),
    [project, nodes, runs],
  );
}

/** Every result of the step (each node's chosen take) as one zip, named in
    the nodes' order: "<step>_01.png", "<step>_02.png", ... */
export function DownloadAll({ view }: { view: StepView }) {
  const t = useT();
  const projectId = useCanvas((s) => s.project?.id);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const download = async () => {
    if (!projectId || busy) return;
    setBusy(true);
    setError("");
    try {
      const response = await authedFetch(
        `/api/projects/${projectId}/workflow/steps/${encodeURIComponent(view.step.key)}/download`,
      );
      if (!response.ok) {
        throw new ApiError(response.status, (await response.json()) as ErrorResponse);
      }
      const disposition = response.headers.get("Content-Disposition") ?? "";
      const match = /filename\*=UTF-8''([^;]+)/.exec(disposition);
      const name = match ? decodeURIComponent(match[1]!) : `${view.step.key}.zip`;
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = name;
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (e) {
      setError(errorText(e));
    }
    setBusy(false);
  };

  return (
    <>
      {error && (
        <p className="step-panel__error step-panel__download-error" role="alert">
          {error}
        </p>
      )}
      <button
        className="button"
        data-guide="download"
        disabled={busy}
        onClick={() => void download()}
        title={t("download_all_title")}
      >
        {busy ? t("download_preparing") : t("download_all")}
      </button>
    </>
  );
}

/** What the workflow says this step is for (written on the Workflows page;
    read-only in a project). */
/** Step 0 as the views show it. */
export function useAboutStep() {
  const t = useT();
  const description = useCanvas((s) => s.project?.description ?? "");
  return {
    key: ABOUT_STEP,
    name: t("project_description_title"),
    state: aboutState(description),
  };
}

export function StepDescription({ view }: { view: StepView }) {
  const text = view.step.description.trim();
  return text ? <p className="step-desc">{text}</p> : null;
}

/** Two ways to complete a step: run it with AI, or give its results by
    hand. It opens the way it was last completed. */
export function StepForms({ view }: { view: StepView }) {
  const t = useT();
  const [mode, setMode] = useState<"ai" | "manual">(view.run?.manual ? "manual" : "ai");
  return (
    <>
      <div className="mode-switch" role="tablist" aria-label={t("mode_aria")}>
        {(["ai", "manual"] as const).map((m) => (
          <button
            key={m}
            role="tab"
            aria-selected={mode === m}
            className={mode === m ? "is-active" : ""}
            onClick={() => setMode(m)}
          >
            {m === "ai" ? t("mode_ai") : t("mode_manual")}
          </button>
        ))}
      </div>
      {mode === "ai" ? <RunForm view={view} /> : <ManualForm view={view} />}
    </>
  );
}

/** What the prompt box and the run's note say about the nodes it can use:
    which mentioned IDs can't be sent (no output yet), and what earlier steps
    send by themselves. Recomputed when the prompt or the graph changes, not on
    every job poll. */
function useRunMentions(prompt: string, { key: stepKey, kind }: WorkflowStep) {
  const nodes = useNodesExceptTyping();
  const workflow = useCanvas((s) => s.project?.workflow);
  // Mentioned nodes are sent with the prompt: ones with an output, and not
  // this step's own (a run replaces them).
  const usable = useMemo(
    () =>
      new Set(
        Object.values(nodes)
          .filter((n) => n.selected_output_id && n.workflow_step !== stepKey)
          .map((n) => n.id),
      ),
    [nodes, stepKey],
  );
  const mentioned = useMemo(() => mentionedIds(prompt, idMap(nodes, kind)), [prompt, nodes, kind]);
  const hasOutput = useCallback((id: string) => usable.has(id), [usable]);
  const unused = useMemo(
    () => mentioned.filter((id) => !usable.has(id)).map((id) => nodes[id]?.name ?? "?"),
    [mentioned, usable, nodes],
  );
  // What earlier steps settled on goes along by itself (not this run's own
  // mentions: those are references anyway).
  const carried = useMemo(() => {
    if (!workflow) return [];
    const skip = new Set(mentioned);
    return carriedForward(workflow, nodes, stepKey)
      .filter((n) => !skip.has(n.id))
      .map(nodeLabel);
  }, [workflow, nodes, stepKey, mentioned]);
  return { hasOutput, unused, carried };
}

/** Stands in for the step's name in the translated count label, so the name
    can be set in italics wherever the language puts it. */
const MARK = "\u0000";

function CountLabel({ text, step }: { text: string; step: string }) {
  const [before, after = ""] = text.split(MARK);
  return (
    <span>
      {before}
      <em>{step}</em>
      {after}
    </span>
  );
}

/** The step's prompt, how many nodes it has, and the buttons that run it:
    one fills the empty nodes, the other replaces them all. An image or video
    step goes in two parts: (1) the AI fills in each node's prompt (and each
    video's length), to check and edit; then (2) they're generated. */
function RunForm({ view }: { view: StepView }) {
  const t = useT();
  const runStep = useCanvas((s) => s.runStep);
  const saved = view.run?.prompt ?? "";
  const previous = useRef(saved);
  const [prompt, setPrompt] = useState(saved);
  useEffect(() => {
    const before = previous.current;
    previous.current = saved;
    setPrompt((draft) => draft === before ? saved : draft);
  }, [saved]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // The run happens on the server: it may still be going after a reload.
  const running = busy || view.run?.status === "running";
  const runError = error || (view.run?.status === "failed" ? (view.run.error ?? "") : "");
  const media = view.step.kind !== "text";
  const { hasOutput, unused, carried } = useRunMentions(prompt, view.step);
  const total = view.nodes.length;
  const empty = view.nodes.filter(isEmpty).length;
  const filled = total - empty;

  const run = async (mode: "all" | "empty") => {
    const count = mode === "all" ? Math.min(total, MAX_RUN_ITEMS) : empty;
    if (!count || running) return;
    if (mode === "all" && !confirmReplace(view.nodes)) return;
    setBusy(true);
    setError((await runStep(view.step.key, prompt.trim(), count, mode)) ?? "");
    setBusy(false);
  };

  return (
    <section className="run" aria-label={view.step.name}>
      <label className="step-panel__label" htmlFor={`run-${view.step.key}`}>
        {t("run_instruction")}
      </label>
      <MentionBox
        stepKind={view.step.kind}
        id={`run-${view.step.key}`}
        className="run__box"
        inputClassName="run__prompt"
        value={prompt}
        maxLength={4000}
        placeholder=""
        onChange={setPrompt}
        isLinked={hasOutput}
        onSubmit={() => void run(empty ? "empty" : "all")}
      />
      {unused.length > 0 && (
        <p className="step-panel__muted">{t("run_mention_unused", { ids: unused.join(", ") })}</p>
      )}
      <div className="step-panel__actions">
        <TextModelSelect />
        <CountStepper
          view={view}
          min={filled}
          disabled={running}
          onError={setError}
        />
        <div className={`run__buttons${filled ? " run__buttons--two" : ""}`}>
          <button
            // A media step's run only fills in: its part 1 (part 2 generates).
            className={`button${empty ? " button--primary" : ""}`}
            data-guide="run"
            disabled={!empty || running}
            onClick={() => void run("empty")}
          >
            {media && <span className="run__part">1</span>}
            {running && <span className="spinner" />}
            {runLabel(t, { running, media, n: empty })}
          </button>
          {filled > 0 && (
            <button className="button" disabled={running} onClick={() => void run("all")}>
              {media ? t("run_refill_all") : t("run_regenerate_all")}
            </button>
          )}
        </div>
      </div>
      {media && <GenerateStep view={view} filling={running} />}
      {carried.length > 0 && (
        <p className="step-panel__muted run__carried">
          {t("run_carried", { names: carried.join(", ") })}
        </p>
      )}
      {total === 0 && <p className="step-panel__muted">{t("run_count_missing")}</p>}
      {runError && !running && (
        <p className="step-panel__error" role="alert">
          {errorText(runError)}
        </p>
      )}
    </section>
  );
}

/** How many nodes the step has: a step up adds an empty one, a step down
    removes one. It can't go under `min`, the nodes with something in them
    (those are deleted one by one, on the node). A typed number applies on
    Enter or on leaving the field, so "12" never passes through 1. */
function CountStepper({
  view,
  min,
  disabled,
  onError,
}: {
  view: StepView;
  min: number;
  disabled: boolean;
  onError: (error: string) => void;
}) {
  const t = useT();
  const setStepCount = useCanvas((s) => s.setStepCount);
  const count = view.nodes.length;
  const [typed, setTyped] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const set = async (wanted: number) => {
    setTyped(null);
    const next = Math.max(min, Math.min(MAX_RUN_ITEMS, wanted));
    if (next === count || saving || disabled) return;
    setSaving(true);
    onError((await setStepCount(view.step.key, next)) ?? "");
    setSaving(false);
  };
  const commit = () => {
    if (typed === null) return;
    if (typed === "") setTyped(null);
    else void set(Number(typed));
  };

  return (
    <div className="run__count">
      <CountLabel text={t("run_count", { step: MARK })} step={view.step.name} />
      <span className="stepper">
        <button
          type="button"
          aria-label={t("count_less")}
          title={min > 0 && count <= min ? t("count_at_min") : t("count_less")}
          disabled={disabled || saving || count <= min}
          onClick={() => void set(count - 1)}
        >
          −
        </button>
        <input
          inputMode="numeric"
          aria-label={t("run_count", { step: view.step.name })}
          value={typed ?? count}
          disabled={disabled}
          onChange={(e) => setTyped(e.target.value.replace(/\D/g, "").slice(0, 2))}
          onBlur={commit}
          onKeyDown={(e) => {
            if (e.key === "Enter") commit();
            if (e.key === "Escape") setTyped(null);
          }}
        />
        <button
          type="button"
          aria-label={t("count_more")}
          title={t("count_more")}
          disabled={disabled || saving || count >= MAX_RUN_ITEMS}
          onClick={() => void set(count + 1)}
        >
          +
        </button>
      </span>
    </div>
  );
}

/** The fill button's text. */
function runLabel(
  t: ReturnType<typeof useT>,
  o: { running: boolean; media: boolean; n: number },
): string {
  if (o.running) return o.media ? t("run_filling") : t("generating");
  if (!o.n) return o.media ? t("run_fill_plain") : t("run_go_plain");
  return o.media ? t("run_fill", { n: o.n }) : t("run_go", { n: o.n });
}

/** Part 2 of a media step: generate the filled-in nodes. */
function GenerateStep({
  view,
  filling,
}: {
  view: StepView;
  filling: boolean;
}) {
  const t = useT();
  const generateStep = useCanvas((s) => s.generateStep);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const nodes = view.nodes;
  // One selector returning a number, so a poll of an unrelated job doesn't
  // re-render this.
  const generating = useCanvas((s) => nodes.filter((n) => isActive(s.jobs[n.id])).length);
  // Not sent yet, so they can still be canceled (a few seconds after Generate).
  const waiting = useCanvas(
    (s) => nodes.filter((n) => s.jobs[n.id]?.status === "queued").length,
  );
  const cancel = useCanvas((s) => s.cancel);
  const cancelWaiting = () => {
    const { jobs } = useCanvas.getState();
    for (const n of nodes) if (jobs[n.id]?.status === "queued") void cancel(n.id);
  };
  const unmade = nodes.filter((n) => !n.selected_output_id);
  // Without a result and not on the way to one.
  const todo = useCanvas((s) => unmade.filter((n) => !isActive(s.jobs[n.id])).length);
  const blank = nodes.filter((n) => !n.prompt.trim()).length;
  const blankTodo = unmade.filter((n) => !n.prompt.trim()).length;
  const idle = !filling && !busy;
  const canGenerate = idle && todo > 0 && blankTodo === 0;
  const canRedo = idle && generating < nodes.length && blank === 0;

  const go = async (mode: "all" | "empty") => {
    const n = mode === "all" ? nodes.length - generating : todo;
    if (!confirmVideos(view.step.kind, n)) return;
    setBusy(true);
    setError((await generateStep(view.step.key, mode)) ?? "");
    setBusy(false);
  };

  return (
    <>
      <div className="step-panel__actions">
        <div className={`run__buttons${view.made ? " run__buttons--two" : ""}`}>
          <button
            className={`button${canGenerate ? " button--primary" : ""}`}
            data-guide="generate"
            disabled={!canGenerate}
            onClick={() => void go("empty")}
          >
            <span className="run__part">2</span>
            {todo ? t("run_go", { n: todo }) : t("run_go_plain")}
          </button>
          {view.made > 0 && (
            <button className="button" disabled={!canRedo} onClick={() => void go("all")}>
              {t("run_regenerate_all")}
            </button>
          )}
        </div>
        {generating > 0 && (
          <span className="step-panel__muted">
            <span className="spinner" /> {t("gen_running", { n: generating })}
          </span>
        )}
        {waiting > 0 && (
          <button className="button" onClick={cancelWaiting}>
            {t("gen_cancel", { n: waiting })}
          </button>
        )}
      </div>
      {!filling && nodes.length > 0 && (
        <p className="step-panel__muted">
          {view.state === "ready"
            ? t("gen_fill_first")
            : blank
              ? t("gen_blank", { n: blank })
              : null}
        </p>
      )}
      {error && (
        <p className="step-panel__error" role="alert">
          {error}
        </p>
      )}
    </>
  );
}

/** The step's nodes by number: picking one moves the view to it. */
export function NodePicker({ view, current }: { view: StepView; current: string | null }) {
  const jumpToNode = useCanvas((s) => s.jumpToNode);
  const jobs = useCanvas((s) => s.jobs);
  return (
    <div className="items__list" role="listbox" aria-label={view.step.name}>
      {view.nodes.map((n, index) => {
        const busy = isActive(jobs[n.id]);
        const state = n.selected_output_id ? "done" : "draft";
        return (
          <button
            key={n.id}
            role="option"
            aria-selected={n.id === current}
            className={`item-chip item-chip--${state}${n.id === current ? " is-active" : ""}`}
            onClick={() => jumpToNode(view.step.key, n.id)}
          >
            {busy ? "… " : ""}
            {index + 1}
          </button>
        );
      })}
    </div>
  );
}

// The workflow: which step is open, and running a step.
import { api, unwrap } from "../../api/client";
import { t } from "../../i18n";
import { imageQuote, useBilling } from "../billing";
import type { ImageQuote } from "../../api/types";
import type { CanvasState, GetState, SetState } from "../types";
import { message, runsOf, stepReplaced, promptKeeper } from "../core";
import type { Core } from "../core";

export function workflowActions(
  set: SetState,
  get: GetState,
  core: Core,
): Pick<
  CanvasState,
  "openStep" | "jumpToNode" | "runStep" | "setStepCount" | "completeStep" | "generateStep"
> {
  const { flushTyping, watchRuns, replaceGraph, takeGraph } = core;
  return {
  openStep(key, nodeId = null) {
    set({ activeStep: key, activeNodeId: nodeId });
  },

  jumpToNode(key, nodeId) {
    set((s) => ({ activeStep: key, activeNodeId: nodeId, jump: s.jump + 1 }));
  },

  async runStep(key, prompt, count, mode) {
    const project = get().project;
    if (!project) return t("node_gone");
    await flushTyping();
    try {
      const graph = unwrap(
        await api.POST("/api/projects/{project_id}/workflow/steps/{step_key}/run", {
          params: { path: { project_id: project.id, step_key: key } },
          body: { prompt, count, mode, text_model: useBilling.getState().textModel },
        }),
      );
      if (get().project?.id !== project.id) return null;
      // The run finishes in the background: follow it until it's done.
      set({ runs: runsOf(graph) });
      await watchRuns(project.id);
      const run = get().runs[key];
      if (run?.status === "failed") return run.error ?? t("run_failed");
      if (mode === "all") stepReplaced(key);
      return null;
    } catch (error) {
      return message(error);
    }
  },

  async setStepCount(key, count) {
    const project = get().project;
    if (!project) return t("node_gone");
    // A prompt being typed is saved first: its node is no longer empty.
    await flushTyping();
    const keep = promptKeeper();
    try {
      const graph = unwrap(
        await api.PUT("/api/projects/{project_id}/workflow/steps/{step_key}/count", {
          params: { path: { project_id: project.id, step_key: key } },
          body: { count },
        }),
      );
      if (get().project?.id === project.id) replaceGraph(graph, keep);
      return null;
    } catch (error) {
      return message(error);
    }
  },

  async completeStep(key, entries) {
    const project = get().project;
    if (!project) return t("node_gone");
    await flushTyping();
    const keep = promptKeeper();
    try {
      const graph = unwrap(
        await api.POST("/api/projects/{project_id}/workflow/steps/{step_key}/complete", {
          params: { path: { project_id: project.id, step_key: key } },
          body: { entries },
        }),
      );
      stepReplaced(key);
      if (get().project?.id === project.id) replaceGraph(graph, keep);
      return null;
    } catch (error) {
      return message(error);
    }
  },

  async generateStep(key, mode) {
    const project = get().project;
    if (!project) return t("node_gone");
    const keep = promptKeeper();
    try {
      const targets = Object.values(get().nodes).filter((n) =>
        n.workflow_step === key && (mode === "all" || !n.selected_output_id),
      );
      const quotes: Record<string, ImageQuote> = {};
      for (const node of targets) {
        const quote = imageQuote(node.id, get());
        if (quote) quotes[node.id] = quote;
      }
      await Promise.all(targets.map((n) => get().preparePrompt(n.id)));
      const graph = unwrap(
        await api.POST("/api/projects/{project_id}/workflow/steps/{step_key}/generate", {
          params: { path: { project_id: project.id, step_key: key } },
          body: { mode, quotes: Object.keys(quotes).length ? quotes : undefined },
        }),
      );
      if (get().project?.id !== project.id) return null;
      takeGraph(graph, keep);
      return null;
    } catch (error) {
      return message(error);
    }
  },
  };
}

// Generating a node, cancelling, its takes, and "Edit prompt with AI".
import { t } from "../../i18n";
import { imageQuote, useBilling } from "../billing";
import { api, unwrap } from "../../api/client";
import type { CanvasState, GetState, SetState } from "../types";
import { message } from "../core";
import type { Core } from "../core";

export function generationActions(
  set: SetState,
  get: GetState,
  core: Core,
): Pick<CanvasState, "generate" | "cancel" | "selectTake" | "addTake" | "aiEdit" | "preparePrompt"> {
  const {
    clearNodeError,
    putNode,
    patchNode,
    flushTyping,
    stopPolling,
    poll,
    generateError,
  } = core;
  // Wait for writes to referenced takes before previewing or generating.
  const savingTake = new Map<string, Promise<string | null>>();

  function trackTake(id: string, save: Promise<string | null>) {
    savingTake.set(id, save);
    const clear = () => {
      if (savingTake.get(id) === save) savingTake.delete(id);
    };
    void save.then(clear, clear);
    return save;
  }

  async function preparePrompt(nodeId: string) {
    await flushTyping([nodeId]);
    const state = get();
    if (!state.nodes[nodeId]) throw new Error(t("node_gone"));
    if (state.unsavedPrompts[nodeId]) throw new Error(state.nodeErrors[nodeId] ?? t("unsaved_prompt"));
    const sources = state.edges.filter((e) => e.target_node_id === nodeId);
    await Promise.all(sources.map(async ({ source_node_id: id }) => {
      while (savingTake.has(id)) {
        const failure = await savingTake.get(id);
        if (failure) throw new Error(failure);
      }
    }));
  }
  return {
  preparePrompt,
  async generate(nodeId) {
    try {
      const quote = imageQuote(nodeId, get());
      await preparePrompt(nodeId);
      clearNodeError(nodeId);
      const job = unwrap(
        await api.POST("/api/nodes/{node_id}/generate", {
          params: { path: { node_id: nodeId } },
          body: quote ? { quote } : undefined,
        }),
      );
      set((s) => ({ jobs: { ...s.jobs, [nodeId]: job } }));
      poll(nodeId, job.id);
    } catch (error) {
      set((s) => ({ nodeErrors: { ...s.nodeErrors, [nodeId]: generateError(nodeId, error) } }));
    }
  },

  async cancel(nodeId) {
    const job = get().jobs[nodeId];
    if (!job) return;
    try {
      const canceled = unwrap(
        await api.POST("/api/jobs/{job_id}/cancel", { params: { path: { job_id: job.id } } }),
      );
      stopPolling(nodeId);
      set((s) => ({ jobs: { ...s.jobs, [nodeId]: canceled } }));
    } catch (error) {
      set((s) => ({ nodeErrors: { ...s.nodeErrors, [nodeId]: message(error) } }));
    }
  },
  selectTake(nodeId, outputId) {
    const saving = savingTake.get(nodeId);
    if (saving) {
      void saving.then(() => get().selectTake(nodeId, outputId));
      return;
    }
    const node = get().nodes[nodeId];
    if (!node || node.selected_output_id === outputId) return;
    putNode({ ...node, selected_output_id: outputId });
    trackTake(nodeId, patchNode(nodeId, { selected_output_id: outputId }).then((ok) => {
      if (ok) return null;
      const local = get().nodes[nodeId];
      if (local?.selected_output_id === outputId) {
        putNode({ ...local, selected_output_id: node.selected_output_id });
      }
      return get().nodeErrors[nodeId] ?? t("unsaved_prompt");
    }));
  },

  addTake(nodeId, text) {
    const save = async () => {
      try {
        const output = unwrap(
          await api.POST("/api/nodes/{node_id}/takes", {
            params: { path: { node_id: nodeId } },
            body: { text },
          }),
        );
        set((s) => {
          const node = s.nodes[nodeId];
          return {
            outputs: { ...s.outputs, [output.id]: output },
            nodes: node
              ? {
                  ...s.nodes,
                  [nodeId]: {
                    ...node,
                    selected_output_id: output.id,
                    // The server marks a workflow node's hand-made take as an edit.
                    edited: node.edited || node.workflow_step !== null,
                  },
                }
              : s.nodes,
          };
        });
        return null;
      } catch (error) {
        return message(error);
      }
    };
    return trackTake(nodeId, save());
  },

  async aiEdit(nodeId, instruction) {
    try {
      return unwrap(
        await api.POST("/api/nodes/{node_id}/ai-edit", {
          params: { path: { node_id: nodeId } },
          body: { instruction, text_model: useBilling.getState().textModel },
        }),
      );
    } catch (error) {
      throw new Error(message(error));
    }
  },
  };
}

// Keep one editable workflow while saving whole definitions in version order.
import { useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError, inDemo, unwrap } from "../api/client";
import type { CollectionWorkflow, WorkflowDefinition } from "../api/types";
import { errorText, t } from "../i18n";
import { beforeRouteChange } from "../router";
import { valid, workflowSaves, type Problem } from "./workflowSaves";

function saveProblem(error: unknown): Problem {
  if (error instanceof ApiError && error.code === "edit_conflict") {
    return { message: t("conflict", { email: error.body.error.context.by ?? "?" }), conflict: true };
  }
  const message = error instanceof ApiError && error.code === "workflow_locked"
    ? t("wf_wait_for_run")
    : t("save_error", { error: errorText(error) });
  return { message, conflict: false };
}

export function useWorkflowDraft(onSaved: (workflow: CollectionWorkflow) => void) {
  const [draft, setDraft] = useState<WorkflowDefinition | null>(null);
  const [problem, setProblem] = useState<Problem | null>(null);
  const saves = useMemo(() => workflowSaves(
    async (id, definition) => unwrap(
      await api.PUT("/api/workflows/{workflow_id}", {
        params: { path: { workflow_id: id } },
        body: { definition, base_version: definition.version },
      }),
    ),
    onSaved, setDraft, setProblem, saveProblem,
  ), [onSaved]);
  const { open, change, flush, setComposing, stop, dirty } = saves;

  const leave = useCallback(async () => {
    return (await flush()) || window.confirm(t("wf_discard"));
  }, [flush]);

  useEffect(() => {
    if (inDemo()) return stop;
    const unguard = beforeRouteChange(leave);
    const onHide = () => {
      if (document.hidden) void flush();
    };
    const beforeUnload = (event: BeforeUnloadEvent) => {
      if (!dirty()) return;
      void flush();
      event.preventDefault();
      event.returnValue = true;
    };
    document.addEventListener("visibilitychange", onHide);
    window.addEventListener("beforeunload", beforeUnload);
    return () => {
      unguard();
      stop();
      document.removeEventListener("visibilitychange", onHide);
      window.removeEventListener("beforeunload", beforeUnload);
    };
  }, [flush, leave, dirty, stop]);

  return { draft, open, change, flush, leave, setComposing, problem, invalid: draft && !valid(draft) };
}

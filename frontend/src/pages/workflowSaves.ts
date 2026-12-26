import type { CollectionWorkflow, WorkflowDefinition } from "../api/types";

export type Problem = { message: string; conflict: boolean };

export function valid(draft: WorkflowDefinition) {
  return !!draft.name.trim() && draft.steps.every((step) => step.name.trim());
}

// A conflict blocks replacing the original, but the draft can still become a new workflow.
export function canCopy(draft: WorkflowDefinition, problem: Problem | null) {
  return !!problem?.conflict && valid(draft);
}

export function workflowSaves(
  put: (id: string, definition: WorkflowDefinition) => Promise<CollectionWorkflow>,
  onSaved: (workflow: CollectionWorkflow) => void,
  showDraft: (draft: WorkflowDefinition | null) => void,
  showProblem: (problem: Problem | null) => void,
  describe: (error: unknown) => Problem,
) {
  let saved: CollectionWorkflow | null = null;
  let pending: WorkflowDefinition | null = null;
  let writing: Promise<boolean> | null = null;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let conflict = false;
  let composing = false;
  let leaving = false;

  function stop() {
    clearTimeout(timer);
    timer = undefined;
  }

  function open(workflow: CollectionWorkflow | null) {
    stop();
    saved = workflow;
    pending = null;
    composing = conflict = false;
    showProblem(null);
    showDraft(workflow?.definition ?? null);
  }

  async function save() {
    try {
      while (pending && saved) {
        const next = pending;
        if (composing || !valid(next) || conflict) return false;
        const current = saved;
        const result = await put(current.id, { ...next, version: current.definition.version });
        if (current !== saved) return false;
        saved = result;
        onSaved(result);
        showProblem(null);
        if (pending === next) {
          pending = null;
          showDraft(result.definition);
        } else if (timer !== undefined && !leaving) {
          // A newer edit still has its own debounce deadline.
          return false;
        }
      }
      return true;
    } catch (e) {
      stop();
      const problem = describe(e);
      conflict = problem.conflict;
      showProblem(problem);
      return false;
    }
  }

  function write(force: boolean) {
    stop();
    leaving ||= force;
    writing ??= save().finally(() => {
      writing = null;
      leaving = false;
    });
    return writing;
  }

  function schedule() {
    stop();
    if (pending && !composing && !conflict && valid(pending)) {
      timer = setTimeout(() => void write(false), 600);
    }
  }

  return {
    open, stop,
    dirty: () => pending !== null,
    flush: () => write(true),
    change(next: WorkflowDefinition) {
      pending = next;
      showDraft(next);
      if (!conflict) showProblem(null);
      schedule();
    },
    setComposing(active: boolean) {
      composing = active;
      schedule();
    },
  };
}

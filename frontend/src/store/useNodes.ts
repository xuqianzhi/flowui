// The canvas's nodes, for what looks across all of them and not at their
// prompts' wording: a keystroke in one prompt then redraws none of it.
import type { Node } from "../api/types";
import { useCanvas } from "./canvas";

/** The same but for the prompt's words (not whether there are any). */
function sameButTyping(a: Node, b: Node): boolean {
  if (a === b) return true;
  return (
    Boolean(a.prompt.trim()) === Boolean(b.prompt.trim()) &&
    Object.keys(b).every(
      (key) => key === "prompt" || key === "updated_at" || a[key as keyof Node] === b[key as keyof Node],
    )
  );
}

let seen: Record<string, Node> = {};
let kept: Record<string, Node> = {};

/** `nodes`, or the object returned before if only typing has changed since.
    Worked out once per change of the store, however many ask. */
function ignoringTyping(nodes: Record<string, Node>): Record<string, Node> {
  if (nodes === seen) return kept;
  seen = nodes;
  const ids = Object.keys(nodes);
  const same =
    ids.length === Object.keys(kept).length &&
    ids.every((id) => kept[id] && sameButTyping(kept[id], nodes[id]!));
  if (!same) kept = nodes;
  return kept;
}

/** Every node; its `prompt` may be behind, so read that from the node's own
    entry in the store. */
export function useNodesExceptTyping(): Record<string, Node> {
  return useCanvas((s) => ignoringTyping(s.nodes));
}

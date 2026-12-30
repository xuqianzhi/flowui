// A node's inputs, as the canvas shows them: in the order its prompt first
// mentions their IDs, which is the order they are sent to the model.
import { idMap, mentionedIds, type Edge, type MediaKind, type Node, type Output } from "../api/types";
import type { CanvasState } from "../store/types";

export interface InputRef {
  nodeId: string;
  kind: MediaKind;
  label: string;
}

/** While a prompt saves, its mentions change before the server returns the new edges. */
export function imageInputCount(
  nodeId: string,
  { nodes, edges, unsavedPrompts }: Pick<CanvasState, "nodes" | "edges" | "unsavedPrompts">,
): number {
  const node = nodes[nodeId];
  if (node?.kind !== "image") return 0;
  const typing = unsavedPrompts[nodeId];
  const sources = typing ? mentionedIds(node.prompt, idMap(nodes, node.kind)) : [];
  for (const edge of edges) {
    if (edge.target_node_id === nodeId && (!typing || edge.workflow)) sources.push(edge.source_node_id);
  }
  return new Set(sources.filter((id) => {
    const source = nodes[id];
    return source?.kind === "image" && id !== nodeId &&
      (!node.workflow_step || node.workflow_step !== source.workflow_step || source.selected_output_id);
  })).size;
}

/** "nodeId|kind|ID" per main input: a flat string array, cheap to compare. */
export function inputKeys(
  nodeId: string,
  edges: Edge[],
  nodes: Record<string, Node>,
  outputs: Record<string, Output>,
): string[] {
  const target = nodes[nodeId];
  const order = target ? mentionedIds(target.prompt, idMap(nodes, target.kind)) : [];
  const rank = (id: string) => (order.includes(id) ? order.indexOf(id) : order.length);
  return edges
    .filter((e) => e.target_node_id === nodeId)
    .map((e) => e.source_node_id)
    .filter((id) => target?.kind !== "video" || nodes[id]?.kind !== "text" || order.includes(id))
    .sort((a, b) => rank(a) - rank(b))
    .map((sourceId) => {
      const source = nodes[sourceId];
      const output = source?.selected_output_id ? outputs[source.selected_output_id] : undefined;
      return `${sourceId}|${output?.kind ?? source?.kind ?? "image"}|${source?.name ?? "?"}`;
    });
}

/** How many seconds of video its inputs are (billed with what it makes). */
export function inputVideoSeconds(
  nodeId: string,
  edges: Edge[],
  nodes: Record<string, Node>,
  outputs: Record<string, Output>,
): number {
  let seconds = 0;
  for (const edge of edges) {
    if (edge.target_node_id !== nodeId || edge.workflow) continue;
    const output = outputs[nodes[edge.source_node_id]?.selected_output_id ?? ""];
    if (output?.kind === "video") seconds += output.asset?.duration_s ?? 0;
  }
  return seconds;
}

export function labelInputs(keys: string[]): InputRef[] {
  return keys.map((key) => {
    const [nodeId, kind, label] = key.split("|") as [string, MediaKind, string];
    return { nodeId, kind, label };
  });
}

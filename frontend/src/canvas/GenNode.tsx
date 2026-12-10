// A node on the canvas: the canvas's own frame (its handles, a header to drag
// it by, its step badge or kind, and delete) around the node every view shows
// (node/NodeParts).
import {
  Handle,
  Position,
  useUpdateNodeInternals,
  type NodeProps,
} from "@xyflow/react";
import { memo, useEffect } from "react";
import { DeleteNodeButton } from "../node/DeleteNodeButton";
import { NodeParts } from "../node/NodeParts";
import { useNodeGenerating } from "../node/NodePreview";
import { useCanvas, type GenFlowNode } from "../store/canvas";
import { KindTabs } from "./KindTabs";
import { OutputHandle } from "./OutputHandle";
import { useT } from "../i18n";
import { stepNumber } from "../workflow/status";

function GenNodeView({ data, selected }: NodeProps<GenFlowNode>) {
  const { nodeId } = data;
  const node = useCanvas((s) => s.nodes[nodeId]);
  const busy = useNodeGenerating(nodeId);
  const setShape = useCanvas((s) => s.setShape);
  // Handles appear and disappear when the shape changes: let React Flow
  // re-measure them, so connections attach in the right places.
  const updateNodeInternals = useUpdateNodeInternals();
  const steps = useCanvas((s) => s.project?.workflow.steps);
  const step = node?.workflow_step ? steps?.find((w) => w.key === node.workflow_step) : undefined;
  const number = useCanvas((s) => (node?.workflow_step ? stepNumber(s.nodes, node) : 0));
  const t = useT();
  const openStep = useCanvas((s) => s.openStep);
  const kind = node?.kind;
  useEffect(() => updateNodeInternals(nodeId), [kind, nodeId, updateNodeInternals]);

  if (!node) return null;
  // An uploaded file's node takes no inputs and keeps its kind.
  const uploaded = node.source === "upload";

  return (
    <div
      className={`gen-node${selected ? " gen-node--selected" : ""}`}
    >
      {!uploaded && (
        <Handle
          type="target"
          position={Position.Left}
          className="gen-node__handle"
          title={t("drop_input")}
        />
      )}
      <OutputHandle hasId={Boolean(node.name)} title={t(uploaded ? "drag_file" : "drag_output")} />
      {/* The header drags the node, as the rest of it does; only the ID box
          and the buttons don't. The output's box is a fixed square, itself
          invisible; links come into the prompt card, which is wider. */}
      <NodeParts
        node={node}
        headerClass="gen-node__header"
        headerTitle={t("drag_to_move")}
        nameClass="gen-node__name"
        scrollable={selected}
        actions={
          <>
            {step ? (
              // A workflow node: its step sets its kind. Click to open the
              // step; dragging it moves the node (a drag isn't a click).
              <button
                className="wf-badge"
                onClick={() => openStep(step.key, nodeId)}
                title={t("open_step", { step: step.name })}
              >
                {step.name} · {number}
              </button>
            ) : (
              !uploaded && (
                <KindTabs
                  shape={node.kind}
                  disabled={busy}
                  onPick={(next) => setShape(nodeId, next)}
                />
              )
            )}
            <DeleteNodeButton nodeId={nodeId} />
          </>
        }
      />
    </div>
  );
}

export const GenNode = memo(GenNodeView);

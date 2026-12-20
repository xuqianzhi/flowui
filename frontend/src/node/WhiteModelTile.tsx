// A video node's white model reference: which of the project's videos it copies
// the camera and motion of. It has the first place in the node's row of inputs:
// a cube until one is picked, then its thumbnail. Clicking either opens the list.
import { useMemo } from "react";
import type { VideoParams } from "../api/types";
import { useT } from "../i18n";
import { modelOf, useBilling, useRules } from "../store/billing";
import { useCanvas } from "../store/canvas";
import { madeFrom } from "../store/core";
import { useNodesExceptTyping } from "../store/useNodes";
import { RefChip } from "./RefChip";
import { withWhiteModel } from "./whiteModel";

export function WhiteModelTile({ nodeId, params }: { nodeId: string; params: VideoParams }) {
  const t = useT();
  const enabled = useCanvas((s) => s.project?.white_model_reference ?? false);
  const chosen = useCanvas((s) => s.nodes[nodeId]?.white_model_id ?? null);
  const nodes = useNodesExceptTyping();
  const edges = useCanvas((s) => s.edges);
  const setWhiteModel = useCanvas((s) => s.setWhiteModel);
  const showNotice = useCanvas((s) => s.showNotice);
  const models = useBilling((s) => s.models);
  const rules = useRules();
  // Videos of this project not made from this node (that would be a loop).
  const videos = useMemo(() => {
    const made = madeFrom(edges, nodeId);
    return Object.values(nodes).filter(
      (n) => n.kind === "video" && (n.id === chosen || (enabled && !made.has(n.id))),
    );
  }, [nodes, edges, nodeId, chosen, enabled]);

  const pick = (picked: string | null) => {
    const { outputs } = useCanvas.getState();
    const output = picked ? nodes[picked]?.selected_output_id : null;
    const next = picked
      ? withWhiteModel(params, output ? outputs[output]?.asset : null, models, rules)
      : params;
    setWhiteModel(nodeId, picked, next);
    const now = modelOf(models, "video", next.model, rules);
    if (now && now.id !== modelOf(models, "video", params.model, rules)?.id) {
      showNotice(t("white_model_switched", { model: now.label }), "info");
    }
  };

  // Invisible over the whole tile, so the list is the browser's own.
  const list = (
    <select
      className="white-model__list nodrag"
      aria-label={t("white_model")}
      value={chosen ?? ""}
      onChange={(e) => pick(e.target.value || null)}
    >
      <option value="">{t("white_model_none")}</option>
      {chosen && !videos.some((n) => n.id === chosen) && (
        <option value={chosen}>{t("white_model_gone")}</option>
      )}
      {videos.map((n) => (
        <option key={n.id} value={n.id}>
          {(n.name ?? (n.prompt.trim().slice(0, 30) || t("untitled_node"))) +
            (n.selected_output_id ? "" : t("no_output_suffix"))}
        </option>
      ))}
    </select>
  );

  if (!chosen) {
    return (
      <div className="ref-chip ref-chip--empty white-model" title={t("white_model")}>
        <Cube className="white-model__empty" />
        {list}
      </div>
    );
  }
  const label = nodes[chosen] ? (nodes[chosen].name ?? "?") : t("white_model_gone");
  return (
    <RefChip
      nodeId={chosen}
      label={label}
      title={`${t("white_model")}: ${label}`}
      className="white-model white-model--filled"
    >
      <Cube className="white-model__mark" />
      {list}
    </RefChip>
  );
}

/** The white model's sign: a 3D box. */
function Cube({ className }: { className: string }) {
  return (
    <svg className={className} viewBox="0 0 16 16" aria-hidden="true">
      <path d="M8 2 13.5 5v6L8 14 2.5 11V5zM2.5 5 8 8l5.5-3M8 8v6" />
    </svg>
  );
}

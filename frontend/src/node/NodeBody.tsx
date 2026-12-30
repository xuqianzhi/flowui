// A generated node's prompt card (part of node/NodeParts, so the same in every
// view): what went wrong, the inputs it uses, its prompt, its settings, and
// its actions (Edit with AI, Generate or Cancel).
import type { ModelInfo, NodeParams, PlanRules } from "../api/types";
import { inDemo } from "../api/client";
import { useState } from "react";
import { useShallow } from "zustand/react/shallow";
import { AiEditBox, AiEditButton } from "../canvas/AiEdit";
import { imageInputCount, inputKeys, labelInputs } from "../canvas/inputs";
import { MentionPrompt, useUnlinkedMentions } from "../canvas/MentionPrompt";
import { errorText, useT } from "../i18n";
import {
  allowsModel,
  allowsResolution,
  modelOf,
  useBilling,
  useRules,
} from "../store/billing";
import { useCanvas } from "../store/canvas";
import { useNodeGenerating, useStepRunning } from "./NodePreview";
import { NodeSettings } from "./NodeSettings";
import { RefChip } from "./RefChip";
import { WhiteModelTile } from "./WhiteModelTile";
import { VideoPromptPreview } from "./VideoPromptPreview";

/** What the payer's plan lacks of these settings ("": nothing). */
function planLacks(
  rules: PlanRules | null,
  model: ModelInfo | undefined,
  params: NodeParams,
): string {
  if (model && !allowsModel(rules, model.id)) return model.label;
  if (params.kind === "video" && !allowsResolution(rules, params.resolution)) {
    return params.resolution;
  }
  return "";
}

export function NodeBody({ nodeId }: { nodeId: string }) {
  const t = useT();
  const node = useCanvas((s) => s.nodes[nodeId]);
  const failed = useCanvas((s) => {
    const job = s.jobs[nodeId];
    return job?.status === "failed" ? job.error : undefined;
  });
  const error = useCanvas((s) => s.nodeErrors[nodeId]) ?? failed;
  // Inputs, in the order their outputs are sent to the model.
  const inputKeyList = useCanvas(
    useShallow((s) => inputKeys(nodeId, s.edges, s.nodes, s.outputs)),
  );
  const pendingImages = useCanvas((s) =>
    s.unsavedPrompts[nodeId] ? imageInputCount(nodeId, s) : undefined,
  );
  const unlinked = useUnlinkedMentions(nodeId);
  const busy = useNodeGenerating(nodeId);
  const stepRunning = useStepRunning(nodeId);
  // Only a job still waiting can be canceled: after that the model has it.
  const sent = useCanvas((s) => s.jobs[nodeId]?.status === "running");
  const whiteGone = useCanvas((s) => {
    const id = s.nodes[nodeId]?.white_model_id;
    return Boolean(id) && s.nodes[id!]?.kind !== "video";
  });
  // Where the collection turns it on, and on any node that has one.
  const showsWhiteModel = useCanvas((s) => {
    const shown = s.nodes[nodeId];
    if (shown?.params.kind !== "video") return false;
    return Boolean(s.project?.white_model_reference || shown.white_model_id);
  });
  const generate = useCanvas((s) => s.generate);
  const cancel = useCanvas((s) => s.cancel);
  // "Edit prompt with AI" open under the card.
  const [aiEditing, setAiEditing] = useState(false);
  const models = useBilling((s) => s.models);
  const rules = useRules();
  const ownerPays = useBilling((s) => s.ownerPays);
  if (!node) return null;
  const inputs = labelInputs(inputKeyList);
  // What the chosen model can't take, said before Generate is pressed.
  const params = node.params;
  const model = modelOf(models, params.kind, params.model, rules);
  const images = inputs.filter((i) => i.kind === "image").length;
  const videos = inputs.filter((i) => i.kind === "video").length;
  let limit = "";
  const locked = planLacks(rules, model, params);
  if (locked) {
    limit = t(ownerPays ? "limit_plan_owner" : "limit_plan", { what: locked });
  } else if (model && params.kind !== "text") {
    const name = model.label;
    if (whiteGone) {
      limit = t("limit_white_model_gone");
    } else if (node.white_model_id && !model.white_model) {
      limit = t("limit_white_model", { model: name });
    } else if (images > model.max_images) {
      limit = t("limit_images", { model: name, n: model.max_images });
    } else if (videos > model.max_videos && params.kind === "video") {
      limit = model.max_videos
        ? t("limit_videos", { model: name, n: model.max_videos })
        : t("limit_videos_none", { model: name });
    } else if (params.kind === "video" && !(params.resolution in model.credits_by_second)) {
      const list = Object.keys(model.credits_by_second).join(", ");
      limit = t("limit_resolutions", { model: name, list });
    } else if (params.kind === "video" && model.ratios && !model.ratios.includes(params.ratio)) {
      limit = t("limit_ratios", { model: name, list: model.ratios.join(", ") });
    } else if (params.kind === "video" && model.durations) {
      // Veo: fixed lengths, and only the longest with image inputs.
      const longest = Math.max(...model.durations);
      if (!model.durations.includes(params.duration_s)) {
        limit = t("limit_lengths", { model: name, lengths: model.durations.join(", ") });
      } else if (images > 0 && params.duration_s !== longest) {
        limit = t("limit_length_inputs", { model: name, n: longest });
      }
    }
  }
  const ready = Boolean(node.prompt.trim());
  const names = (list: string[]) => ({ ids: list.map((id) => `“${id}”`).join(t("list_sep")) });

  return (
    <>
      <div className="gen-node__card">
        {error && <NodeAlert word={t("node_failed")} text={errorText(error)} />}
        {!error && limit && <NodeAlert warn word={t("node_warning")} text={limit} />}
        {!error && !limit && unlinked.loop.length > 0 && (
          <NodeAlert warn word={t("node_warning")} text={t("loop_warning", names(unlinked.loop))} />
        )}
        {!error && !limit && !unlinked.loop.length && unlinked.pending.length > 0 && (
          <NodeAlert
            warn
            word={t("node_warning")}
            text={t("pending_mention", names(unlinked.pending))}
          />
        )}
        {(inputs.length > 0 || showsWhiteModel) && (
          <div className="gen-node__refs" aria-label={t("inputs_aria")}>
            {showsWhiteModel && params.kind === "video" && (
              <WhiteModelTile nodeId={nodeId} params={params} />
            )}
            {/* The white model has its own place, mentioned in the prompt or not. */}
            {inputs
              .filter((input) => input.nodeId !== node.white_model_id)
              .map((input) => (
                <RefChip key={input.nodeId} nodeId={input.nodeId} label={input.label} />
              ))}
          </div>
        )}
        <MentionPrompt
          nodeId={nodeId}
          placeholder={t("ph_describe", { kind: t(`kind_${node.kind}`) })}
          ariaLabel={t("prompt_aria")}
          onGenerate={() => !busy && !stepRunning && void generate(nodeId)}
        />
        <div className="gen-node__bar nodrag">
          <NodeSettings nodeId={nodeId} params={node.params} inputImages={pendingImages ?? images} />
          <span className="gen-node__actions">
            {node.kind === "video" && ready && !inDemo() && (
              <VideoPromptPreview key={nodeId} nodeId={nodeId} />
            )}
            <AiEditButton
              open={aiEditing}
              disabled={busy || stepRunning}
              onClick={() => setAiEditing((open) => !open)}
            />
            {busy ? (
              <button
                className="round-button round-button--stop"
                onClick={() => void cancel(nodeId)}
                disabled={sent}
                title={t(sent ? "cancel_sent" : "cancel")}
                aria-label={t("cancel")}
              >
                <svg viewBox="0 0 16 16" aria-hidden="true">
                  <rect x="4.5" y="4.5" width="7" height="7" rx="1.2" />
                </svg>
              </button>
            ) : (
              <button
                className="round-button"
                onClick={() => void generate(nodeId)}
                disabled={!ready || stepRunning}
                title={ready ? t("generate_title") : t("write_prompt_first")}
                aria-label={t("generate")}
              >
                <svg viewBox="0 0 16 16" aria-hidden="true">
                  <path d="M8 12.5v-9M4.5 7 8 3.5 11.5 7" />
                </svg>
              </button>
            )}
          </span>
        </div>
      </div>
      {aiEditing && <AiEditBox nodeId={nodeId} onClose={() => setAiEditing(false)} />}
    </>
  );
}

/** An error (or warning): a small "! Failed" badge on the prompt card's
    top-right corner; hovering (or focusing) it shows the whole message. */
function NodeAlert({ word, text, warn = false }: { word: string; text: string; warn?: boolean }) {
  return (
    <div
      className={`node-alert nodrag nowheel${warn ? " node-alert--warn" : ""}`}
      role={warn ? "status" : "alert"}
      tabIndex={0}
      aria-label={`${word}: ${text}`}
    >
      <span className="node-alert__badge">
        <span className="node-alert__mark" aria-hidden="true">
          !
        </span>
        {word}
      </span>
      <div className="node-alert__detail">{text}</div>
    </div>
  );
}

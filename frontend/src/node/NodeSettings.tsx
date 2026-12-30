// Generation settings (model; size and quality; ratio, length, resolution
// and sound), compact: a node's, in the bottom row of its prompt card, and a
// collection's defaults for new nodes.
import type { ImageParams, NodeParams, VideoParams } from "../api/types";
import { DurationSelect, ParamSelect } from "../canvas/ParamSelect";
import { useT } from "../i18n";
import {
  allowsResolution,
  fitVideo,
  modelOf,
  useBilling,
  useRules,
} from "../store/billing";
import { useCanvas } from "../store/canvas";
import { Cost, ModelSelect } from "./ModelSelect";
import { inputVideoSeconds } from "../canvas/inputs";

const IMAGE_SIZES: ImageParams["size"][] = ["auto", "1024x1024", "1536x1024", "1024x1536"];
const IMAGE_QUALITIES: ImageParams["quality"][] = ["auto", "low", "medium", "high"];
const VIDEO_RATIOS: VideoParams["ratio"][] = ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9"];
const VIDEO_RESOLUTIONS: VideoParams["resolution"][] = ["480p", "720p", "1080p"];

export function NodeSettings({
  nodeId,
  params,
  inputImages,
}: {
  nodeId: string;
  params: NodeParams;
  inputImages: number;
}) {
  const t = useT();
  const setParams = useCanvas((s) => s.setParams);
  const withWhiteModel = useCanvas((s) => Boolean(s.nodes[nodeId]?.white_model_id));
  const videoInputS = useCanvas((s) => inputVideoSeconds(nodeId, s.edges, s.nodes, s.outputs));
  return (
    <>
      {params.kind === "text" && <span className="gen-node__hint">{t("text_output")}</span>}
      <ParamFields
        params={params}
        onChange={(next) => setParams(nodeId, next)}
        withWhiteModel={withWhiteModel}
        videoInputS={videoInputS}
        inputImages={inputImages}
      />
    </>
  );
}

export function ParamFields({
  params,
  onChange,
  cost = true,
  withWhiteModel = false,
  videoInputS,
  inputImages,
}: {
  params: NodeParams;
  onChange: (params: NodeParams) => void;
  /** Show what one generation would cost. */
  cost?: boolean;
  /** The node has a white model. */
  withWhiteModel?: boolean;
  videoInputS?: number;
  inputImages?: number;
}) {
  const t = useT();
  const models = useBilling((s) => s.models);
  const rules = useRules();
  const ownerPays = useBilling((s) => s.ownerPays);
  const model = modelOf(models, params.kind, params.model, rules);
  const picker = (
    <>
      <ModelSelect
        kind={params.kind}
        value={params.model}
        withWhiteModel={withWhiteModel}
        onChange={(id) => {
          const next = { ...params, model: id };
          // A video model's own limits come with it.
          onChange(
            next.kind === "video"
              ? fitVideo(next, modelOf(models, "video", id, rules), rules)
              : next,
          );
        }}
      />
      {cost && (
        <Cost
          kind={params.kind}
          value={params.model}
          params={params}
          videoInputS={videoInputS}
          inputImages={inputImages}
        />
      )}
    </>
  );
  if (params.kind === "text") return picker;
  if (params.kind === "image") {
    const ratios = model?.aspect_ratio_by_size;
    const resolutions = model?.resolution_by_quality;
    const qualities = !model || Object.keys(model.credits_by_quality).length > 0;
    return (
      <>
        {picker}
        <ParamSelect
          label={t(ratios ? "ratio" : "size")}
          value={params.size}
          options={IMAGE_SIZES}
          format={(v) => {
            if (v === "auto") return t(ratios ? "ratio_auto" : "size_auto");
            return ratios?.[v] ?? v;
          }}
          onChange={(size) => onChange({ ...params, size })}
        />
        {resolutions ? (
          <ParamSelect
            label={t("resolution")}
            value={params.quality === "auto" ? "medium" : params.quality}
            options={IMAGE_QUALITIES.filter((q) => q !== "auto")}
            format={(q) => resolutions[q] ?? q}
            onChange={(quality) => onChange({ ...params, quality })}
          />
        ) : qualities && (
          <ParamSelect
            label={t("quality")}
            value={params.quality}
            options={IMAGE_QUALITIES}
            format={(v) => (v === "auto" ? t("quality_auto") : t(`quality_${v}`))}
            onChange={(quality) => onChange({ ...params, quality })}
          />
        )}
      </>
    );
  }
  // A setting the model can't make stays listed while chosen, so it shows
  // what's wrong (the server says so too).
  const offered = <V extends string>(all: V[], allowed: string[] | null, chosen: V) =>
    all.filter((v) => v === chosen || !allowed || allowed.includes(v));
  return (
    <>
      {picker}
      <ParamSelect
        label={t("ratio")}
        value={params.ratio}
        options={offered(VIDEO_RATIOS, model?.ratios ?? null, params.ratio)}
        onChange={(ratio) => onChange({ ...params, ratio })}
      />
      <DurationSelect
        label={t("duration")}
        allowed={model?.durations}
        value={params.duration_s}
        onChange={(duration_s) => onChange({ ...params, duration_s })}
      />
      <ParamSelect
        label={t("resolution")}
        value={params.resolution}
        options={offered(
          VIDEO_RESOLUTIONS,
          model ? Object.keys(model.credits_by_second) : null,
          params.resolution,
        )}
        format={(r) => {
          if (allowsResolution(rules, r)) return r;
          return t(ownerPays ? "model_not_in_plan" : "model_locked", { model: r });
        }}
        disabled={(r) => !allowsResolution(rules, r)}
        onChange={(resolution) => onChange({ ...params, resolution })}
      />
      <label className="toggle" title={t("audio_title")}>
        <input
          type="checkbox"
          checked={params.generate_audio}
          onChange={(e) => onChange({ ...params, generate_audio: e.target.checked })}
        />
        {t("audio")}
      </label>
    </>
  );
}

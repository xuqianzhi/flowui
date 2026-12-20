// White model references (白膜参考): a video node copies another video's
// camera, motion and timing, but not its looks. Which models can is the
// server's to say (ModelInfo.white_model); picking one moves the node to such
// a model.
import type { Asset, ModelInfo, PlanRules, VideoParams } from "../api/types";
import { allowsModel, fitVideo, modelOf } from "../store/billing";

const RATIOS: VideoParams["ratio"][] = ["21:9", "16:9", "4:3", "1:1", "3:4", "9:16"];

function nearestRatio(width: number, height: number): VideoParams["ratio"] {
  const off = (ratio: string) => {
    const [w, h] = ratio.split(":").map(Number) as [number, number];
    return Math.abs(Math.log((width / height) * (h / w)));
  };
  return RATIOS.reduce((best, ratio) => (off(ratio) < off(best) ? ratio : best));
}

/** A node's settings once it has a white model (`asset`: its video, if made):
    a model that takes one, and the video's own length and shape. */
export function withWhiteModel(
  params: VideoParams,
  asset: Asset | null | undefined,
  models: ModelInfo[],
  rules: PlanRules | null,
): VideoParams {
  const able = models.filter((m) => m.kind === "video" && m.white_model);
  const now = modelOf(models, "video", params.model, rules);
  const model = now?.white_model
    ? now
    : (able.find((m) => allowsModel(rules, m.id)) ?? able[0]);
  if (!model) return params;
  const next = { ...params, model: model.id };
  if (asset?.duration_s) {
    next.duration_s = Math.min(15, Math.max(4, Math.round(asset.duration_s)));
  }
  if (asset?.width && asset.height) next.ratio = nearestRatio(asset.width, asset.height);
  return fitVideo(next, model, rules);
}

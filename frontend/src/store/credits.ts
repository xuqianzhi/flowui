import type { ModelInfo, NodeParams, PlanRules } from "../api/types";

/** Credits one use of `model` costs with these settings, after the plan's
    discount, rounded up. */
export function creditsFor(
  model: ModelInfo,
  params: NodeParams | undefined,
  rules: PlanRules | null,
  /** Seconds of video going in: they are billed too. */
  videoInputS = 0,
  inputImages = 0,
): number {
  let listed = model.credits;
  if (params?.kind === "video") {
    const rate = model.credits_by_second[params.resolution] ?? 0;
    listed = Math.ceil(rate * (params.duration_s + model.video_input_rate * videoInputS));
  } else if (params?.kind === "image") {
    const quality = params.quality === "auto" ? "medium" : params.quality;
    listed = model.credits_by_quality[quality] ?? model.credits;
    listed += inputImages * (model.credits_per_input_image ?? 0);
  }
  return Math.ceil((listed * (100 - (rules?.discount_pct ?? 0))) / 100);
}

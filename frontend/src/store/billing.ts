// The models on offer, what the payer's plan allows, and your credits and free
// daily use. All come from the server; the guided demo has none.
import { useEffect } from "react";
import { create } from "zustand";
import { api, billingHooks, inDemo, unwrap } from "../api/client";
import { imageInputCount } from "../canvas/inputs";
import type { CanvasState } from "./types";
import { creditsFor } from "./credits";
import type {
  BillingStatus,
  CheckoutItem,
  ImageQuote,
  MediaKind,
  ModelInfo,
  PlanRules,
  VideoParams,
  ErrorResponse,
} from "../api/types";

const TEXT_MODEL_KEY = "flowui.text-model";

function remembered(): string {
  try {
    return localStorage.getItem(TEXT_MODEL_KEY) ?? "";
  } catch {
    return "";
  }
}

interface BillingStore {
  models: ModelInfo[];
  billing: BillingStatus | null;
  /** The model that writes step results and AI edits ("": the default). */
  textModel: string;
  setTextModel(id: string): void;
  /** In a collection someone else owns: they pay for what's generated. */
  ownerPays: boolean;
  /** There: what their plan allows (null: your own, in ``billing.rules``). */
  ownerRules: PlanRules | null;
  /** Why the last request was refused, for lack of credits or by the plan
      (null: none). */
  short: ErrorResponse["error"] | null;
  dismissShort(): void;
  load(): Promise<void>;
  refresh(): Promise<void>;
}

export const useBilling = create<BillingStore>()((set) => ({
  models: [],
  billing: null,
  textModel: remembered(),
  ownerPays: false,
  ownerRules: null,
  short: null,
  dismissShort: () => set({ short: null }),
  setTextModel(id) {
    try {
      localStorage.setItem(TEXT_MODEL_KEY, id);
    } catch {
      // only a convenience
    }
    set({ textModel: id });
  },
  async load() {
    if (inDemo()) return;
    try {
      const result = await api.GET("/api/models/v2");
      const models = result.response.status === 404
        ? unwrap(await api.GET("/api/models")).map((model) => ({
            ...model, requires_quote: false, credits_per_input_image: 0,
            resolution_by_quality: null, aspect_ratio_by_size: null,
          }))
        : unwrap(result);
      // A remembered text model that's no longer offered: back to the default.
      const known = models.some((m) => m.kind === "text" && m.id === useBilling.getState().textModel);
      set(known ? { models } : { models, textModel: "" });
    } catch {
      // The pickers stay hidden; generating uses each node's default.
    }
    await useBilling.getState().refresh();
  },
  async refresh() {
    if (inDemo()) return;
    try {
      set({ billing: unwrap(await api.GET("/api/billing")) });
    } catch {
      // Shown again at the next refresh.
    }
  },
}));

billingHooks.spent = () => void useBilling.getState().refresh();
billingHooks.outOfCredits = (short) => useBilling.setState({ short });

let payerAsked = 0;

/** What the plan of whoever pays here allows (null: nothing to go by, as
    before it loads and in the guided demo, which limits nothing). */
export function useRules(): PlanRules | null {
  const rules = useBilling((s) => s.ownerRules ?? s.billing?.rules ?? null);
  return inDemo() ? null : rules;
}

/** Freeze the displayed ceiling before saving prompts can change the links. */
export function imageQuote(nodeId: string, state: CanvasState): ImageQuote | undefined {
  const params = state.nodes[nodeId]?.params;
  if (params?.kind !== "image") return;
  const { models, billing, ownerRules } = useBilling.getState();
  const rules = ownerRules ?? billing?.rules ?? null;
  const model = modelOf(models, params.kind, params.model, rules);
  if (!model?.requires_quote) return;
  return {
    model: model.id,
    credits: creditsFor(model, params, rules, 0, imageInputCount(nodeId, state)),
  };
}

export function allowsModel(rules: PlanRules | null, id: string): boolean {
  return !rules?.models || rules.models.includes(id);
}

export function allowsResolution(rules: PlanRules | null, resolution: string): boolean {
  return !rules?.resolutions || rules.resolutions.includes(resolution);
}

/** While shown, go by whoever pays in `collectionId` (null: none). */
export function usePayer(collectionId: string | null): void {
  useEffect(() => {
    void loadPayer(collectionId);
    return () => void loadPayer(null);
  }, [collectionId]);
}

/** Learn whether you pay for what's made in `collectionId` (null: none), and
    if not, what the owner's plan allows. */
async function loadPayer(collectionId: string | null): Promise<void> {
  // A slower answer for a place since left is dropped.
  const mine = ++payerAsked;
  useBilling.setState({ ownerPays: false, ownerRules: null });
  if (!collectionId || inDemo()) return;
  try {
    const collection = unwrap(
      await api.GET("/api/collections/{collection_id}", {
        params: { path: { collection_id: collectionId } },
      }),
    );
    if (mine !== payerAsked || collection.your_role === "owner") return;
    useBilling.setState({ ownerPays: true });
    const ownerRules = unwrap(
      await api.GET("/api/collections/{collection_id}/plan", {
        params: { path: { collection_id: collectionId } },
      }),
    );
    if (mine === payerAsked) useBilling.setState({ ownerRules });
  } catch {
    // Shown as your own: the server still charges whoever pays.
  }
}

/** Any subscription that hasn't ended, one whose payment is failing included:
    it changes in Stripe's portal, and a second one is refused. */
export function hasPlan(billing: BillingStatus | null): boolean {
  return !!billing?.status && !["canceled", "incomplete_expired"].includes(billing.status);
}

/** Open Stripe's checkout for a plan or top-up, or its billing portal. */
export async function toStripe(item: CheckoutItem | "portal"): Promise<void> {
  const link =
    item === "portal"
      ? unwrap(await api.POST("/api/billing/portal"))
      : unwrap(await api.POST("/api/billing/checkout", { body: { item } }));
  location.assign(link.url);
}

/** The model a node (or the text picker) means: "" is the default, or if the
    plan lacks that, the first it allows (as the server picks it). */
export function modelOf(
  models: ModelInfo[],
  kind: MediaKind,
  id: string,
  rules: PlanRules | null,
) {
  const named = models.find((m) => m.kind === kind && m.id === id);
  if (named) return named;
  const usual = models.find((m) => m.kind === kind && m.default);
  if (usual && allowsModel(rules, usual.id)) return usual;
  return models.find((m) => m.kind === kind && allowsModel(rules, m.id)) ?? usual;
}

/** A video's settings, moved to ones its model can make (and the plan
    allows). */
export function fitVideo(
  params: VideoParams,
  model: ModelInfo | undefined,
  rules: PlanRules | null,
): VideoParams {
  if (!model) return params;
  const made = Object.keys(model.credits_by_second) as VideoParams["resolution"][];
  const allowed = made.filter((r) => allowsResolution(rules, r));
  const resolutions = allowed.length ? allowed : made;
  const ratios = model.ratios as VideoParams["ratio"][] | null;
  const durations = model.durations;
  return {
    ...params,
    resolution: resolutions.includes(params.resolution) ? params.resolution : resolutions[0]!,
    ratio: !ratios || ratios.includes(params.ratio) ? params.ratio : ratios[0]!,
    duration_s:
      !durations || durations.includes(params.duration_s) ? params.duration_s : durations[0]!,
  };
}

/** Free uses of `kind` left today (0 for video, or without a plan). */
export function freeLeft(billing: BillingStatus, kind: MediaKind): number {
  if (kind === "text") return Math.max(0, billing.free_text_limit - billing.free_text_used);
  if (kind === "image") return Math.max(0, billing.free_images_limit - billing.free_images_used);
  return 0;
}

// The models on offer, and your credits and free daily use. Both come from the
// server; the guided demo has neither.
import { create } from "zustand";
import { api, billingHooks, inDemo, unwrap } from "../api/client";
import type {
  BillingStatus,
  CheckoutItem,
  MediaKind,
  ModelInfo,
  NodeParams, VideoParams, ErrorResponse } from "../api/types";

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
  /** Why the last request was refused for lack of credits (null: none). */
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
      const models = unwrap(await api.GET("/api/models"));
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

/** Learn whether you pay for what's made in `collectionId` (null: none). */
export async function loadPayer(collectionId: string | null): Promise<void> {
  useBilling.setState({ ownerPays: false });
  if (!collectionId || inDemo()) return;
  try {
    const collection = unwrap(
      await api.GET("/api/collections/{collection_id}", {
        params: { path: { collection_id: collectionId } },
      }),
    );
    useBilling.setState({ ownerPays: collection.your_role !== "owner" });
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

/** The model a node (or the text picker) means: "" is the default. */
export function modelOf(models: ModelInfo[], kind: MediaKind, id: string) {
  return (
    models.find((m) => m.kind === kind && m.id === id) ??
    models.find((m) => m.kind === kind && m.default)
  );
}

/** A video's settings, moved to ones its model can make. */
export function fitVideo(params: VideoParams, model: ModelInfo | undefined): VideoParams {
  if (!model) return params;
  const resolutions = Object.keys(model.credits_by_second) as VideoParams["resolution"][];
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

/** Credits one use of `model` costs with these settings (a video input adds
    its own length on the server). */
export function creditsFor(model: ModelInfo, params?: NodeParams): number {
  if (params?.kind === "video") {
    return Math.ceil((model.credits_by_second[params.resolution] ?? 0) * params.duration_s);
  }
  if (params?.kind === "image" && Object.keys(model.credits_by_quality).length) {
    const quality = params.quality === "auto" ? "medium" : params.quality;
    return model.credits_by_quality[quality] ?? 0;
  }
  return model.credits;
}

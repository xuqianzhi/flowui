// Which model a node or step uses, and what that costs.
import type { MediaKind, NodeParams } from "../api/types";
import { ParamSelect } from "../canvas/ParamSelect";
import { useT } from "../i18n";
import { billingHref } from "../router";
import {
  allowsModel,
  freeLeft,
  modelOf,
  useBilling,
  useRules,
} from "../store/billing";
import { creditsFor } from "../store/credits";

export function ModelSelect({
  kind,
  value,
  onChange,
  withWhiteModel = false,
}: {
  kind: MediaKind;
  /** The chosen model's ID ("": the default). */
  value: string;
  /** The node has a white model: only models that take one. */
  withWhiteModel?: boolean;
  onChange: (id: string) => void;
}) {
  const t = useT();
  const models = useBilling((s) => s.models);
  const rules = useRules();
  const ownerPays = useBilling((s) => s.ownerPays);
  const chosen = modelOf(models, kind, value, rules);
  // The chosen one stays listed even if it can't (the card warns about it).
  const options = models.filter(
    (m) => m.kind === kind && (m.id === chosen?.id || !withWhiteModel || m.white_model),
  );
  if (!chosen) return null;
  const locked = options.some((m) => !allowsModel(rules, m.id));
  return (
    <>
      <ParamSelect
        className="model-select"
        label={t("model")}
        value={chosen.id}
        options={options.map((m) => m.id)}
        format={(id) => {
          const name = options.find((m) => m.id === id)?.label ?? id;
          if (allowsModel(rules, id)) return name;
          // Only whoever pays can upgrade.
          return t(ownerPays ? "model_not_in_plan" : "model_locked", { model: name });
        }}
        disabled={(id) => !allowsModel(rules, id)}
        onChange={onChange}
      />
      {/* Upgrading yourself wouldn't change an owner's plan. */}
      {locked && !ownerPays && (
        <a className="upgrade-link nodrag" href={billingHref}>
          {t("upgrade")}
        </a>
      )}
    </>
  );
}

/** "12 credits", or "Free · 3 left today"; nothing until the balance loads. */
export function Cost({
  kind,
  value,
  params,
  videoInputS,
  inputImages,
}: {
  kind: MediaKind;
  value: string;
  params?: NodeParams;
  /** Seconds of video the node takes in. */
  videoInputS?: number;
  inputImages?: number;
}) {
  const t = useT();
  const models = useBilling((s) => s.models);
  const billing = useBilling((s) => s.billing);
  const ownerPays = useBilling((s) => s.ownerPays);
  const rules = useRules();
  const model = modelOf(models, kind, value, rules);
  if (!billing || !model) return null;
  // No price for what the model can't make (the card warns about it).
  if (params?.kind === "video" && !(params.resolution in model.credits_by_second)) {
    return null;
  }
  // Your own free uses don't apply where someone else pays.
  const left = model.free && !ownerPays ? freeLeft(billing, kind) : 0;
  return (
    <span className="cost" title={ownerPays ? t("cost_owner") : undefined}>
      {left > 0
        ? t("cost_free", { n: left })
        : t.n("cost_credits", creditsFor(model, params, rules, videoInputS, inputImages))}
    </span>
  );
}

/** The text model for step runs and AI edits, with its price. */
export function TextModelSelect() {
  const textModel = useBilling((s) => s.textModel);
  const setTextModel = useBilling((s) => s.setTextModel);
  return (
    <span className="text-model">
      <ModelSelect kind="text" value={textModel} onChange={setTextModel} />
      <Cost kind="text" value={textModel} />
    </span>
  );
}

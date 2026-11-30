// Which model a node or step uses, and what that costs.
import type { MediaKind, NodeParams } from "../api/types";
import { ParamSelect } from "../canvas/ParamSelect";
import { useT } from "../i18n";
import { creditsFor, freeLeft, modelOf, useBilling } from "../store/billing";

export function ModelSelect({
  kind,
  value,
  onChange,
}: {
  kind: MediaKind;
  /** The chosen model's ID ("": the default). */
  value: string;
  onChange: (id: string) => void;
}) {
  const t = useT();
  const models = useBilling((s) => s.models);
  const options = models.filter((m) => m.kind === kind);
  const chosen = modelOf(models, kind, value);
  if (!chosen) return null;
  return (
    <ParamSelect
      className="model-select"
      label={t("model")}
      value={chosen.id}
      options={options.map((m) => m.id)}
      format={(id) => options.find((m) => m.id === id)?.label ?? id}
      onChange={onChange}
    />
  );
}

/** "12 credits", or "Free · 3 left today"; nothing until the balance loads. */
export function Cost({
  kind,
  value,
  params,
}: {
  kind: MediaKind;
  value: string;
  params?: NodeParams;
}) {
  const t = useT();
  const models = useBilling((s) => s.models);
  const billing = useBilling((s) => s.billing);
  const ownerPays = useBilling((s) => s.ownerPays);
  const model = modelOf(models, kind, value);
  if (!billing || !model) return null;
  // No price for what the model can't make (the card warns about it).
  if (params?.kind === "video" && !(params.resolution in model.credits_by_second)) {
    return null;
  }
  // Your own free uses don't apply where someone else pays.
  const left = model.free && !ownerPays ? freeLeft(billing, kind) : 0;
  return (
    <span className="cost" title={ownerPays ? t("cost_owner") : undefined}>
      {left > 0 ? t("cost_free", { n: left }) : t.n("cost_credits", creditsFor(model, params))}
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

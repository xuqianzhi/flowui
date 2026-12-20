// A collection's Settings page: its name, and choices every project in it
// shares. Saved at once (with the collection's version: saving over someone else's newer change
// is refused, and the page reloads to show theirs).
import { useEffect, useState } from "react";
import { api, unwrap } from "../api/client";
import type { CollectionUpdate, NodeParams } from "../api/types";
import { errorText, useT } from "../i18n";
import { ParamFields } from "../node/NodeSettings";
import { usePayer } from "../store/billing";
import type { CollectionView } from "./HomePage";

const KINDS = ["text", "image", "video"] as const;

export function CollectionSettings({ view }: { view: CollectionView }) {
  const t = useT();
  const { collection } = view;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const defaults = collection.node_defaults;
  // The model pickers go by the plan of whoever pays here.
  usePayer(collection.id);

  const save = async (changes: Omit<CollectionUpdate, "version">) => {
    setBusy(true);
    setError("");
    let saved = true;
    try {
      unwrap(
        await api.PATCH("/api/collections/{collection_id}", {
          params: { path: { collection_id: collection.id } },
          body: { version: collection.version, ...changes },
        }),
      );
    } catch (e) {
      setError(t("save_error", { error: errorText(e) }));
      saved = false;
    }
    await view.reload();
    setBusy(false);
    return saved;
  };

  // What a new node of each kind starts with.
  const current: Record<(typeof KINDS)[number], NodeParams> = {
    text: { kind: "text", ...defaults.text },
    image: { kind: "image", ...defaults.image },
    video: {
      kind: "video",
      ...defaults.video,
      ratio: collection.default_video_ratio,
      seed: null,
    },
  };

  const change = (params: NodeParams) => {
    if (params.kind === "video") {
      const { kind: _, seed: __, ratio, ...video } = params;
      void save({ default_video_ratio: ratio, node_defaults: { ...defaults, video } });
    } else {
      const { kind, ...rest } = params;
      void save({ node_defaults: { ...defaults, [kind]: rest } });
    }
  };

  // The name is saved when leaving the field (Enter leaves it); blank or
  // unchanged is put back.
  const [name, setName] = useState(collection.name);
  useEffect(() => setName(collection.name), [collection.name]);
  const saveName = () => {
    const next = name.trim();
    if (!next || next === collection.name) setName(collection.name);
    // Not saved: back to the name it has.
    else void save({ name: next }).then((saved) => saved || setName(collection.name));
  };

  return (
    <main className="home__page" aria-label={t("cs_title")}>
      <div className="home__inner">
        <h1 className="home__title">{t("cs_title")}</h1>
        <section className="settings__row">
          <label className="settings__label" htmlFor="collection-name">
            {t("collection_name")}
          </label>
          <input
            id="collection-name"
            maxLength={200}
            value={name}
            disabled={busy}
            onChange={(e) => setName(e.target.value)}
            onBlur={saveName}
            onKeyDown={(e) => {
              if (e.key === "Enter") e.currentTarget.blur();
              if (e.key === "Escape") setName(collection.name);
            }}
          />
        </section>
        <p className="home__help">{t("cs_help")}</p>
        <p className="home__help">{t("cs_defaults_help")}</p>
        {KINDS.map((kind) => (
          <section className="settings__row" key={kind}>
            <h2 className="settings__label">{t(`cs_defaults_${kind}`)}</h2>
            <fieldset className="readonly-fence cs-defaults" disabled={busy}>
              <ParamFields params={current[kind]} onChange={change} cost={false} />
            </fieldset>
          </section>
        ))}
        <section className="settings__row">
          <div>
            <h2 className="settings__label">{t("white_model")}</h2>
            <p className="home__help">{t("cs_white_model_help")}</p>
          </div>
          <label className="toggle">
            <input
              type="checkbox"
              checked={collection.white_model_reference}
              disabled={busy}
              onChange={(e) => void save({ white_model_reference: e.target.checked })}
            />
            {t("cs_white_model")}
          </label>
        </section>
        {error && (
          <p className="home__error" role="alert">
            {error}
          </p>
        )}
      </div>
    </main>
  );
}

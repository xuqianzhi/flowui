// A collection's Settings page: choices every project in it shares. Saved at
// once (with the collection's version: saving over someone else's newer change
// is refused, and the page reloads to show theirs).
import { useState } from "react";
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
    try {
      unwrap(
        await api.PATCH("/api/collections/{collection_id}", {
          params: { path: { collection_id: collection.id } },
          body: { version: collection.version, ...changes },
        }),
      );
    } catch (e) {
      setError(t("save_error", { error: errorText(e) }));
    }
    await view.reload();
    setBusy(false);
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

  return (
    <main className="home__page" aria-label={t("cs_title")}>
      <div className="home__inner">
        <h1 className="home__title">{t("cs_title")}</h1>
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
        {error && (
          <p className="home__error" role="alert">
            {error}
          </p>
        )}
      </div>
    </main>
  );
}

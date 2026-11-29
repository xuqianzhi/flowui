// A collection's Settings page: choices every project in it shares. Saved at
// once (with the collection's version: saving over someone else's newer change
// is refused, and the page reloads to show theirs).
import { useState } from "react";
import { api, unwrap } from "../api/client";
import type { VideoParams } from "../api/types";
import { ParamSelect } from "../canvas/ParamSelect";
import { errorText, useT } from "../i18n";
import { VIDEO_RATIOS } from "../node/NodeSettings";
import type { CollectionView } from "./HomePage";

export function CollectionSettings({ view }: { view: CollectionView }) {
  const t = useT();
  const { collection } = view;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const saveRatio = async (default_video_ratio: VideoParams["ratio"]) => {
    setBusy(true);
    setError("");
    try {
      unwrap(
        await api.PATCH("/api/collections/{collection_id}", {
          params: { path: { collection_id: collection.id } },
          body: { version: collection.version, default_video_ratio },
        }),
      );
    } catch (e) {
      setError(t("save_error", { error: errorText(e) }));
    }
    await view.reload();
    setBusy(false);
  };

  return (
    <main className="home__page" aria-label={t("cs_title")}>
      <div className="home__inner">
        <h1 className="home__title">{t("cs_title")}</h1>
        <p className="home__help">{t("cs_help")}</p>
        <section className="settings__row">
          <div>
            <h2 className="settings__label">{t("cs_video_ratio")}</h2>
            <p className="home__help">{t("cs_video_ratio_help")}</p>
          </div>
          <fieldset className="readonly-fence" disabled={busy}>
            <ParamSelect
              label={t("cs_video_ratio")}
              value={collection.default_video_ratio}
              options={VIDEO_RATIOS}
              onChange={(ratio) => void saveRatio(ratio)}
            />
          </fieldset>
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

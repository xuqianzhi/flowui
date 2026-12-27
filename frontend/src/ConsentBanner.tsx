import { useState, useSyncExternalStore } from "react";
import { setConsent } from "./analytics";
import {
  choices, dismiss, isAsking, measurementId, onConsentChange, pixelId, storageFailed, trackingEnabled,
} from "./analytics/consent";
import { useT } from "./i18n";
import "./consent.css";

function Preferences() {
  const t = useT();
  const [ads, setAds] = useState(choices().ads);
  const [analytics, setAnalytics] = useState(choices().analytics);
  const failed = useSyncExternalStore(onConsentChange, storageFailed);
  return (
    <aside className="consent" role="dialog" aria-label={t("cookies_title")}>
      <strong>{t("cookies_title")}</strong>
      {!trackingEnabled || failed ? (
        <>
          <p role="status">{t(failed ? "cookies_storage" : "cookies_off")}</p>
          <div className="consent__buttons">
            <button className="consent__decline" onClick={dismiss}>{t("close")}</button>
          </div>
        </>
      ) : (
        <>
          <p>{t("cookies_help")} <a href="/privacy">{t("legal_privacy")}</a></p>
          {measurementId && <label>
            <input type="checkbox" checked={analytics} onChange={e => setAnalytics(e.target.checked)} />
            {t("cookies_analytics")}
          </label>}
          {pixelId && <label>
            <input type="checkbox" checked={ads} onChange={e => setAds(e.target.checked)} />
            {t("cookies_ads")}
          </label>}
          <div className="consent__buttons">
            <button className="consent__decline" onClick={() => setConsent(false, false)}>{t("cookies_decline")}</button>
            <button className="consent__decline" onClick={() => setConsent(ads, analytics)}>{t("cookies_save")}</button>
            <button className="consent__accept" onClick={() => setConsent(true, true)}>{t("cookies_accept")}</button>
          </div>
        </>
      )}
    </aside>
  );
}

export function ConsentBanner() {
  const asking = useSyncExternalStore(onConsentChange, isAsking);
  return asking ? <Preferences /> : null;
}

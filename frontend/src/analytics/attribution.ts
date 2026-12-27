export interface Touch {
  source: string;
  medium: string;
  campaign: string;
}

export function tag(value: string | null): string {
  // Campaign codes only. Drop free text, email addresses, and URL parameters.
  return typeof value === "string" && /^[a-zA-Z0-9_.-]{1,64}$/.test(value) && !/^\d{7,}$/.test(value) ? value : "";
}

export function touch(search: string, referrer: string, own: string): Touch | null {
  const query = new URLSearchParams(search);
  const source = tag(query.get("utm_source"));
  if (source) return {
    source, medium: tag(query.get("utm_medium")), campaign: tag(query.get("utm_campaign")),
  };
  try {
    const ref = new URL(referrer);
    if (ref.protocol !== "https:" || ref.hostname === own ||
        /(^|\.)(flowui\.studio|stripe\.com|firebaseapp\.com|accounts\.google\.com)$/.test(ref.hostname)) return null;
    const host = tag(ref.hostname);
    return host ? { source: host, medium: "referral", campaign: "" } : null;
  } catch {
    return null;
  }
}

export const direct: Touch = { source: "direct", medium: "", campaign: "" };

export function restoreAttribution(raw: string | null) {
  try {
    const saved = JSON.parse(raw ?? "null");
    const parse = (entry: Touch): Touch => ({
      source: tag(entry.source), medium: tag(entry.medium), campaign: tag(entry.campaign),
    });
    if (typeof saved?.client_id !== "string" ||
        !/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(saved.client_id)) return null;
    const first = parse(saved.first), last = parse(saved.last);
    if (first.source && last.source) return { client_id: saved.client_id, first, last };
  } catch { /* Ignore a corrupt or outdated browser value. */ }
  return null;
}

export function attribute(previous: { first: Touch; last: Touch } | null, incoming: Touch | null) {
  return { first: previous?.first ?? incoming ?? direct, last: incoming ?? previous?.last ?? direct };
}

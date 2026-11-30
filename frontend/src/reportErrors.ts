// Tells the server about crashes in this browser (it writes them to its log):
// the error, where it was thrown and which page; never prompts or content.

const MOST_PER_LOAD = 5;
const seen = new Set<string>();

/** The page, without the IDs in its address. */
const page = () => (location.pathname + location.hash).replace(/[a-z]{3}_[A-Za-z0-9]+/g, "…");

function report(error: unknown, fallback: string) {
  const message = (error instanceof Error ? `${error.name}: ${error.message}` : fallback).slice(
    0,
    500,
  );
  if (seen.size >= MOST_PER_LOAD || seen.has(message)) return;
  seen.add(message);
  const stack = (error instanceof Error ? (error.stack ?? "") : "").slice(0, 2000);
  // Plain fetch: this must work signed out, in the demo, and while the app is broken.
  void fetch("/api/client-errors", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message, stack, page: page().slice(0, 200) }),
    keepalive: true,
  }).catch(() => {});
}

export function reportErrors(): void {
  window.addEventListener("error", (e) => report(e.error, e.message || "script error"));
  window.addEventListener("unhandledrejection", (e) => report(e.reason, String(e.reason)));
}

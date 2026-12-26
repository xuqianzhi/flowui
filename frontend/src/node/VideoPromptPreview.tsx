import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api, unwrap } from "../api/client";
import { useT } from "../i18n";
import { useCanvas } from "../store/canvas";
import { message } from "../store/core";

export function VideoPromptPreview({ nodeId }: { nodeId: string }) {
  const t = useT();
  const saving = useCanvas((s) => s.pendingSaves > 0);
  const [open, setOpen] = useState(false);
  const title = t("video_prompt_preview");
  return (
    <>
      <button
        className="round-button round-button--ghost preview-eye tip"
        aria-label={title}
        aria-haspopup="dialog"
        data-tip={saving ? t("saving") : title}
        disabled={saving}
        onClick={() => setOpen(true)}
      >
        <svg viewBox="0 0 16 16" aria-hidden="true">
          <path d="M1 8Q8-2 15 8Q8 18 1 8Z" />
          <circle cx="8" cy="8" r="2.25" />
        </svg>
      </button>
      {open && createPortal(
        <PromptDialog nodeId={nodeId} title={title} onClose={() => setOpen(false)} />,
        document.body,
      )}
    </>
  );
}

function PromptDialog({ nodeId, title, onClose }: {
  nodeId: string;
  title: string;
  onClose: () => void;
}) {
  const t = useT();
  const dialog = useRef<HTMLDialogElement>(null);
  const revision = useCanvas((s) => {
    const node = s.nodes[nodeId];
    const ids = s.edges.filter((e) => e.target_node_id === nodeId)
      .map((e) => [e.source_node_id, s.nodes[e.source_node_id]?.selected_output_id]);
    return JSON.stringify([node?.prompt, node?.params, node?.white_model_id, ids]);
  });
  const [prompt, setPrompt] = useState<string>();
  const [error, setError] = useState("");
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setPrompt(undefined);
    setError("");
    async function load() {
      await useCanvas.getState().preparePrompt(nodeId);
      if (signal.aborted) return;
      const result = await api.GET("/api/nodes/{node_id}/video-prompt", {
        params: { path: { node_id: nodeId } }, signal,
      });
      if (!signal.aborted) setPrompt(unwrap(result));
    }
    void load().catch((err) => {
      if (!signal.aborted) setError(message(err));
    });
    return () => controller.abort();
  }, [nodeId, revision]);
  return (
    <dialog ref={dialog} className="video-prompt-preview nodrag nowheel" aria-label={title}
      onClose={onClose} onKeyDown={(e) => e.stopPropagation()}>
      <header>
        <strong>{title}</strong>
        <button className="button" onClick={() => dialog.current?.close()}>{t("close")}</button>
      </header>
      {error ? <p role="alert">{error}</p> : <div aria-live="polite">{prompt ?? t("loading")}</div>}
    </dialog>
  );
}

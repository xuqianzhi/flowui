// Deleting a node, from its header (on the canvas or the basic view's card) or
// its row in the menu: the same as Backspace on the canvas. It can be undone.
import { useT } from "../i18n";
import { useCanvas } from "../store/canvas";
import { useNodeGenerating, useStepRunning } from "./NodePreview";

export function DeleteNodeButton({ nodeId }: { nodeId: string }) {
  const t = useT();
  const deleteElements = useCanvas((s) => s.deleteElements);
  const generating = useNodeGenerating(nodeId);
  const stepRunning = useStepRunning(nodeId);
  const waiting = generating || stepRunning;
  return (
    <button
      className="icon-button nodrag"
      disabled={waiting}
      onClick={(e) => {
        e.stopPropagation(); // not a click on what it sits in
        void deleteElements([nodeId], []);
      }}
      title={t("delete_node")}
      aria-label={t("delete_node")}
    >
      <svg viewBox="0 0 16 16" aria-hidden="true">
        <path d="M3 4.5h10M6.5 4.5V3h3v1.5M4.5 4.5l.6 8.5h5.8l.6-8.5" />
      </svg>
    </button>
  );
}

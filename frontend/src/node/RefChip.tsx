// One referenced node, in a prompt card's row of inputs: a thumbnail of its
// selected take, with its ID.
import type { ReactNode } from "react";
import { useT } from "../i18n";
import { useCanvas } from "../store/canvas";
import { MediaThumb } from "./MediaThumb";
import { useChosenOutput } from "./NodePreview";

export function RefChip({
  nodeId,
  label,
  title,
  className = "",
  children,
}: {
  nodeId: string;
  label: string;
  /** The tooltip, if not its ID and prompt. */
  title?: string;
  className?: string;
  children?: ReactNode;
}) {
  const t = useT();
  const output = useChosenOutput(nodeId);
  const prompt = useCanvas((s) => s.nodes[nodeId]?.prompt.trim());
  const url = output?.asset?.url;
  const described = `${label}: ${prompt || t("untitled_node")}${output ? "" : t("no_output_suffix")}`;
  return (
    <div
      className={`ref-chip${output ? "" : " ref-chip--empty"} ${className}`}
      title={title ?? described}
    >
      {url && output && output.kind !== "text" && <MediaThumb kind={output.kind} url={url} />}
      {output?.kind === "text" && <span className="ref-chip__text">T</span>}
      {!url && output?.kind !== "text" && <span className="ref-chip__blank" />}
      <span className="ref-chip__label">{label}</span>
      {children}
    </div>
  );
}

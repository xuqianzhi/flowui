// A node, the same in every view: a header (its ID, whether it was edited,
// its versions or that it's an upload), what it has made (or that it has
// nothing yet), then its prompt card (or its file's details). Which parts
// show, and when, is decided here only; a view adds its own frame around
// them: class names, and what only it has (`lead`, `actions`).
import type { ReactNode } from "react";
import { NodeNameInput } from "../canvas/NodeName";
import { useT } from "../i18n";
import type { Node } from "../api/types";
import { NodeBody } from "./NodeBody";
import { aspect, NodePreview, useChosenOutput } from "./NodePreview";
import { TakeSwitcher } from "./Takes";
import { UploadBadge, UploadInfo, uploadRatio } from "./UploadInfo";

export function NodeParts({
  node,
  headerClass,
  headerTitle,
  nameClass,
  lead,
  actions,
  mediaClass = "",
  scrollable,
}: {
  node: Node;
  headerClass: string;
  headerTitle?: string;
  nameClass: string;
  /** At the start of the header. */
  lead?: ReactNode;
  /** At the end of the header. */
  actions?: ReactNode;
  /** How wide the view's output box is, and its looks (see .gen-node__media). */
  mediaClass?: string;
  /** The wheel scrolls a long text (see NodePreview). */
  scrollable: boolean;
}) {
  const t = useT();
  const output = useChosenOutput(node.id);
  const uploaded = node.source === "upload";
  const ratio = uploaded ? uploadRatio(output) : aspect(node.params);
  return (
    <>
      <div className={headerClass} title={headerTitle}>
        {lead}
        <NodeNameInput nodeId={node.id} className={nameClass} />
        {node.edited && (
          <span className="node-edited" title={t("edited_title")}>
            {t("edited_mark")}
          </span>
        )}
        <span className="gen-node__spacer" />
        {uploaded ? <UploadBadge node={node} /> : <TakeSwitcher node={node} />}
        {actions}
      </div>
      <div className={`gen-node__media ${mediaClass}`}>
        <NodePreview
          nodeId={node.id}
          output={output}
          kind={node.kind}
          ratio={ratio}
          scrollable={scrollable}
        />
      </div>
      {uploaded ? <UploadInfo node={node} output={output} /> : <NodeBody nodeId={node.id} />}
    </>
  );
}
